import asyncio


async def copy_stream(reader, writer):
    while chunk := await reader.read(64 * 1024):
        writer.write(chunk)
        await writer.drain()

    # A peer can finish sending and still be waiting for data in return.
    writer.write_eof()


async def relay_tcp(client_reader, client_writer, upstream):
    try:
        upstream_reader, upstream_writer = await asyncio.wait_for(
            asyncio.open_connection(*upstream), timeout=5
        )
        transfers = (
            asyncio.create_task(copy_stream(client_reader, upstream_writer)),
            asyncio.create_task(copy_stream(upstream_reader, client_writer)),
        )
        try:
            await asyncio.gather(*transfers)
        finally:
            upstream_writer.close()
            for transfer in transfers:
                transfer.cancel()
            await asyncio.gather(*transfers, return_exceptions=True)
    except (OSError, asyncio.TimeoutError):
        # A failed connection or reset ends this relay without affecting other clients.
        pass
    finally:
        client_writer.close()
