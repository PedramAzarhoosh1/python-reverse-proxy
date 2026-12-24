import argparse
import asyncio
import json
import signal
from contextlib import AsyncExitStack
from pathlib import Path


def load_listeners(config_path):
    with config_path.open(encoding="utf-8") as config_file:
        config = json.load(config_file)

    listeners = config.get("listeners") if isinstance(config, dict) else None
    if not isinstance(listeners, dict):
        raise ValueError("configuration must contain a listeners object")

    addresses = {}
    for protocol in ("http", "ssh"):
        listener = listeners.get(protocol)
        if not isinstance(listener, dict):
            raise ValueError(f"listeners.{protocol} must be an object")

        host = listener.get("host")
        port = listener.get("port")
        if not isinstance(host, str) or not host.strip():
            raise ValueError(f"listeners.{protocol}.host must be a non-empty string")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError(f"listeners.{protocol}.port must be an integer from 1 to 65535")

        addresses[protocol] = (host, port)

    return addresses


async def handle_http(reader, writer):
    try:
        await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
        body = b"Proxy HTTP listener is ready\n"
        headers = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        )
        writer.write(headers.encode("ascii") + body)
        await writer.drain()
    except (TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError):
        # A readiness request must have complete headers and stay within the read limit.
        pass
    finally:
        writer.close()


async def handle_ssh(_reader, writer):
    # Step 2 binds the port. The TCP relay will replace this handler.
    writer.close()


async def serve(addresses):
    shutdown = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, shutdown.set)

    async with AsyncExitStack() as stack:
        handlers = {"http": handle_http, "ssh": handle_ssh}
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
        asyncio.run(serve(load_listeners(args.config)))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Proxy startup failed: {error}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
