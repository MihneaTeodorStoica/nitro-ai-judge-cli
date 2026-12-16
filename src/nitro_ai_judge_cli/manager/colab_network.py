"""Loopback bridge installed in the fallback Jupyter server, not in user kernels."""

from __future__ import annotations

import asyncio
import os
import socket
from functools import partial

_GATEWAY_PORT = 51124


async def _copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while chunk := await reader.read(65536):
        writer.write(chunk)
        await writer.drain()


async def relay(reader, writer, upstream_reader, upstream_writer) -> None:
    """Relay opaque TLS traffic until either side disconnects. Own the upstream."""
    tasks = (
        asyncio.create_task(_copy(reader, upstream_writer)),
        asyncio.create_task(_copy(upstream_reader, writer)),
    )
    try:
        finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in finished:
            task.result()
    finally:
        upstream_writer.close()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _bridge(address, key, reader, writer) -> None:
    try:
        upstream = await asyncio.open_connection(*address)
        upstream[1].write(key)
        await relay(reader, writer, *upstream)
    except OSError:
        pass  # The manager or the local client disconnected.
    finally:
        writer.close()


class _TerminalResolver:
    def __init__(self, address: tuple[str, int]):
        self.address = address

    async def resolve(self, host, port, family=socket.AF_UNSPEC):
        if port != 443:
            raise OSError("Colab terminals require TLS on port 443")
        return [(socket.AF_INET, self.address)]


async def _start(serverapp) -> None:
    from jupyterlab_colab import terminal

    gateway = (os.environ.pop("NAIJ_COLAB_GATEWAY_IP"), _GATEWAY_PORT)
    key = bytes.fromhex(os.environ.pop("NAIJ_COLAB_GATEWAY_KEY"))
    server = await asyncio.start_server(partial(_bridge, gateway, key), "127.0.0.1", 0)
    serverapp._naij_colab_proxy = server
    address = server.sockets[0].getsockname()
    proxy = f"http://{address[0]}:{address[1]}"
    bypass = "localhost,127.0.0.1,::1,[::1],submission-proxy,jupyter-server"
    os.environ.update(HTTPS_PROXY=proxy, https_proxy=proxy, NO_PROXY=bypass, no_proxy=bypass)

    # Tornado ignores HTTPS_PROXY. Override only the extension's terminal client;
    # TCPClient still uses the original hostname for SNI and certificate checks.
    terminal.websocket_connect = partial(terminal.websocket_connect, resolver=_TerminalResolver(address))


def install(serverapp) -> None:
    serverapp.io_loop.add_callback(_start, serverapp)
