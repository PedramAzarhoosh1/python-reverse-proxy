import argparse
import asyncio
import json
import signal
from contextlib import AsyncExitStack
from functools import partial
from pathlib import Path

from http_forwarding import INVALID_TARGET, TOKEN, Route, handle_http, normalize_hostname


def parse_address(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")

    host = value.get("host")
    port = value.get("port")
    if not isinstance(host, str) or not host.strip():
        raise ValueError(f"{name}.host must be a non-empty string")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError(f"{name}.port must be an integer from 1 to 65535")
    return host, port


def load_routes(values):
    if not isinstance(values, list) or not values:
        raise ValueError("http_routes must be a non-empty list")

    routes = []
    seen = set()
    for index, value in enumerate(values):
        name = f"http_routes[{index}]"
        if not isinstance(value, dict):
            raise ValueError(f"{name} must be an object")

        host = value.get("host")
        path = value.get("path")
        method = value.get("method")
        if not isinstance(host, str) or not host.isascii():
            raise ValueError(f"{name}.host must be a hostname")
        if (
            not isinstance(path, str)
            or not path.isascii()
            or not path.startswith("/")
            or INVALID_TARGET.search(path.encode("ascii"))
            or "?" in path
            or "#" in path
        ):
            raise ValueError(f"{name}.path must be an ASCII path prefix")
        if method is not None and (
            not isinstance(method, str)
            or not method.isascii()
            or not TOKEN.fullmatch(method.encode("ascii"))
        ):
            raise ValueError(f"{name}.method must be an HTTP method")

        upstream = parse_address(value.get("upstream"), f"{name}.upstream")
        normalize_hostname(upstream[0].encode("ascii"))
        route = Route(
            normalize_hostname(host.encode("ascii")),
            path.rstrip("/").encode("ascii") or b"/",
            method.encode("ascii") if method is not None else None,
            upstream,
        )
        key = (route.host, route.path, route.method)
        if key in seen:
            raise ValueError(f"{name} duplicates an earlier route")
        seen.add(key)
        routes.append(route)

    return sorted(routes, key=lambda route: (len(route.path), route.method is not None), reverse=True)


def load_config(config_path):
    with config_path.open(encoding="utf-8") as config_file:
        config = json.load(config_file)

    listeners = config.get("listeners") if isinstance(config, dict) else None
    if not isinstance(listeners, dict):
        raise ValueError("configuration must contain a listeners object")

    addresses = {
        protocol: parse_address(listeners.get(protocol), f"listeners.{protocol}")
        for protocol in ("http", "ssh")
    }
    return addresses, load_routes(config.get("http_routes"))


async def handle_ssh(_reader, writer):
    # Step 2 binds the port. The TCP relay will replace this handler.
    writer.close()


async def serve(addresses, routes):
    shutdown = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, shutdown.set)

    async with AsyncExitStack() as stack:
        handlers = {"http": partial(handle_http, routes=routes), "ssh": handle_ssh}
        servers = []
        for protocol, handler in handlers.items():
            host, port = addresses[protocol]
            server = await asyncio.start_server(handler, host, port, start_serving=False)
            servers.append(await stack.enter_async_context(server))

        for server in servers:
            await server.start_serving()
        for protocol, (host, port) in addresses.items():
            print(f"{protocol.upper()} listener ready on {host}:{port}")
        await shutdown.wait()


def main():
    parser = argparse.ArgumentParser(description="Phase 1 reverse proxy")
    parser.add_argument("config", type=Path, help="path to the JSON configuration file")
    args = parser.parse_args()

    try:
        asyncio.run(serve(*load_config(args.config)))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Proxy startup failed: {error}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
