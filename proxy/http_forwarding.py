from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from traffic import RoundRobin


IO_TIMEOUT = 5
BUFFER_SIZE = 64 * 1024
HTTP_VERSIONS = (b"HTTP/1.0", b"HTTP/1.1")
TOKEN = re.compile(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
DNS_LABEL = re.compile(rb"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
INVALID_TARGET = re.compile(rb"[\x00-\x20\x7f]")
INVALID_VALUE = re.compile(rb"[\x00-\x08\x0a-\x1f\x7f]")
IO_ERRORS = (OSError, EOFError, asyncio.TimeoutError, asyncio.LimitOverrunError)
MESSAGE_ERRORS = (ValueError,) + IO_ERRORS
CONNECTION_HEADERS = {
    b"connection",
    b"keep-alive",
    b"proxy-connection",
    b"te",
    b"trailer",
    b"upgrade",
}


class UnsupportedRequest(ValueError):
    pass


class ExpectationFailed(ValueError):
    pass


def normalize_hostname(host):
    hostname = host.lower().removesuffix(b".")
    if len(hostname) > 253 or not all(DNS_LABEL.fullmatch(label) for label in hostname.split(b".")):
        raise ValueError("invalid hostname")
    return hostname


@dataclass(frozen=True)
class Route:
    host: bytes
    path: bytes
    method: bytes | None
    pool: RoundRobin

    def matches(self, host, path, method):
        return (
            self.host == host
            and (self.method is None or self.method == method)
            and (self.path == b"/" or path == self.path or path.startswith(self.path + b"/"))
        )


@dataclass
class MessageHead:
    start_line: bytes
    headers: list[tuple[bytes, bytes]]

    def values(self, name):
        return [value for field, value in self.headers if field.lower() == name]

    def body_length(self):
        lengths = self.values(b"content-length")
        if not lengths:
            return None
        if len(lengths) != 1 or not lengths[0].isdigit():
            raise ValueError("invalid Content-Length")
        return int(lengths[0])

    def encode_for_relay(self, replacements=()):
        excluded = CONNECTION_HEADERS | {
            token.strip().lower()
            for value in self.values(b"connection")
            for token in value.split(b",")
        }
        # A connection option must not remove the fields used for framing or routing.
        if excluded.intersection({b"content-length", b"host"}):
            raise ValueError("invalid Connection option")
        excluded.update(name.lower() for name, _ in replacements)
        lines = [self.start_line]
        lines.extend(
            name + b": " + value for name, value in self.headers if name.lower() not in excluded
        )
        lines.extend(name + b": " + value for name, value in replacements)
        lines.extend([b"Connection: close", b"", b""])
        return b"\r\n".join(lines)


async def read_head(reader):
    data = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), IO_TIMEOUT)
    start_line, *lines = data[:-4].split(b"\r\n")
    headers = []
    for line in lines:
        name, separator, value = line.partition(b":")
        if not separator or not TOKEN.fullmatch(name) or INVALID_VALUE.search(value):
            raise ValueError("invalid HTTP header")
        headers.append((name, value.strip(b" \t")))
    return MessageHead(start_line, headers)


def request_details(head):
    method, target, version = head.start_line.split(b" ")
    if not TOKEN.fullmatch(method) or version not in HTTP_VERSIONS:
        raise ValueError("invalid HTTP request line")
    if method == b"CONNECT" or head.values(b"transfer-encoding"):
        raise UnsupportedRequest
    if head.values(b"expect"):
        raise ExpectationFailed
    if not target.startswith(b"/") or INVALID_TARGET.search(target) or b"#" in target:
        raise ValueError("invalid request target")
    hosts = head.values(b"host")
    if len(hosts) > 1 or (version == b"HTTP/1.1" and (not hosts or not hosts[0])):
        raise ValueError("invalid Host header")
    host = None
    if hosts:
        hostname, separator, port = hosts[0].partition(b":")
        if separator and (not port.isdigit() or not 1 <= int(port) <= 65535):
            raise ValueError("invalid Host port")
        host = normalize_hostname(hostname)
    return host, target.partition(b"?")[0], method, head.body_length() or 0


def response_length(head, method):
    version, status_code, reason = head.start_line.split(b" ", 2)
    if version not in HTTP_VERSIONS or not re.fullmatch(rb"[2-5][0-9]{2}", status_code):
        raise ValueError("invalid or unsupported HTTP status")
    if INVALID_VALUE.search(reason):
        raise ValueError("invalid HTTP reason phrase")
    if head.values(b"transfer-encoding"):
        raise ValueError("unsupported upstream Transfer-Encoding")
    length = head.body_length()
    return 0 if method == b"HEAD" or status_code in (b"204", b"304") else length


async def write_bytes(writer, data):
    writer.write(data)
    await asyncio.wait_for(writer.drain(), IO_TIMEOUT)


async def relay_body(reader, writer, remaining):
    # A missing response length means the upstream closes to delimit the body.
    while remaining != 0:
        size = BUFFER_SIZE if remaining is None else min(remaining, BUFFER_SIZE)
        chunk = await asyncio.wait_for(reader.read(size), IO_TIMEOUT)
        if not chunk:
            if remaining is not None:
                raise EOFError("HTTP body ended before Content-Length")
            return
        await write_bytes(writer, chunk)
        if remaining is not None:
            remaining -= len(chunk)


async def send_error(writer, status, extra_headers=()):
    body = status + b"\n"
    head = MessageHead(
        b"HTTP/1.1 " + status,
        [
            (b"Content-Type", b"text/plain"),
            (b"Content-Length", str(len(body)).encode("ascii")),
            *extra_headers,
        ],
    )
    await write_bytes(writer, head.encode_for_relay() + body)


async def forward_request(reader, writer, routes, rate_limiter):
    try:
        request = await read_head(reader)
        host, path, method, length = request_details(request)
        route = next((route for route in routes if route.matches(host, path, method)), None)
        if route is None:
            await send_error(writer, b"404 Not Found")
            return

        client_ip = writer.get_extra_info("peername")[0]
        if rate_limiter is not None:
            retry_after = rate_limiter.admit(client_ip)
            if retry_after is not None:
                await send_error(
                    writer,
                    b"429 Too Many Requests",
                    extra_headers=((b"Retry-After", str(retry_after).encode("ascii")),),
                )
                return

        upstream_host, upstream_port = route.pool.pick()
        request_bytes = request.encode_for_relay(
            (
                (b"Host", f"{upstream_host}:{upstream_port}".encode("ascii")),
                (b"X-Forwarded-For", client_ip.encode("ascii")),
            )
        )
    except UnsupportedRequest:
        await send_error(writer, b"501 Not Implemented")
        return
    except ExpectationFailed:
        await send_error(writer, b"417 Expectation Failed")
        return
    except MESSAGE_ERRORS:
        await send_error(writer, b"400 Bad Request")
        return

    try:
        upstream_reader, upstream_writer = await asyncio.wait_for(
            asyncio.open_connection(upstream_host, upstream_port), IO_TIMEOUT
        )
    except (OSError, asyncio.TimeoutError):
        await send_error(writer, b"502 Bad Gateway")
        return

    try:
        try:
            await write_bytes(upstream_writer, request_bytes)
            try:
                await relay_body(reader, upstream_writer, length)
            except EOFError:
                await send_error(writer, b"400 Bad Request")
                return
            response = await read_head(upstream_reader)
            length = response_length(response, method)
            response_bytes = response.encode_for_relay()
        except MESSAGE_ERRORS:
            await send_error(writer, b"502 Bad Gateway")
            return

        await write_bytes(writer, response_bytes)
        await relay_body(upstream_reader, writer, length)
    finally:
        upstream_writer.close()


async def handle_http(reader, writer, routes, rate_limiter):
    try:
        await forward_request(reader, writer, routes, rate_limiter)
    except IO_ERRORS:
        # If a response has begun, close the connection on a transfer error.
        pass
    finally:
        writer.close()
