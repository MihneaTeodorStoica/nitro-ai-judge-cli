"""Manager-side TLS pass-through for the fallback image's Colab clients."""

from __future__ import annotations

import asyncio
import ipaddress
import hmac
import re
import socket
from contextlib import asynccontextmanager

from .colab_network import relay

# google-colab-cli's tunnel and public APIs, plus OAuth exchange and refresh.
_CONTROL = {"colab.research.google.com", "colaboratory.googleapis.com", "oauth2.googleapis.com"}
# Only the Jupyter service on assigned runtimes, not arbitrary proxied ports.
# Google documents the new suffix at googlecolab/colabtools#6189. Older
# assignments use <service>.<region>-<shard>.prod.colab.dev.
_RUNTIME = re.compile(
    r"8080-[a-z0-9][a-z0-9-]{0,56}[a-z0-9]\."
    r"[a-z][a-z0-9-]{0,61}[0-9]\.prod\.(?:r\.)?colab\.dev"
)
_CONNECT = re.compile(rb"CONNECT ([A-Za-z0-9.-]+):443 HTTP/1\.[01]")


def _vector(data: memoryview, width: int) -> tuple[memoryview, memoryview]:
    """Split off one length-prefixed TLS vector (RFC 8446 section 3.4)."""
    end = width + int.from_bytes(data[:width], "big")
    if end > len(data):
        raise ValueError("Truncated TLS vector")
    return data[width:end], data[end:]


def _server_name(hello: bytearray) -> str:
    # Skip handshake header, version, random, session ID, ciphers and compression.
    data = memoryview(hello)[4 + 2 + 32:]
    for width in (1, 2, 1):
        _, data = _vector(data, width)
    extensions, extra = _vector(data, 2)
    if extra:
        raise ValueError("Trailing ClientHello data")
    name = None
    while extensions:
        kind = extensions[:2]
        value, extensions = _vector(extensions[2:], 2)
        if kind in (b"\xfe\x0d", b"\xff\xce"):
            raise ValueError("Encrypted server names are not routable")
        if kind == b"\x00\x00":
            names, extra = _vector(value, 2)
            if name is not None or extra or names[:1] != b"\x00":
                raise ValueError("Expected a single TLS hostname")
            host, extra = _vector(names[1:], 2)
            if extra:
                raise ValueError("Ambiguous TLS hostname")
            name = bytes(host).decode("ascii").lower()
    if not name:
        raise ValueError("Missing TLS hostname")
    return name


async def _destination(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    header = await reader.readexactly(5)
    target = None
    if header[0] != 22:  # CONNECT from requests or websocket-client, not raw Tornado TLS.
        request = header + await reader.readuntil(b"\r\n\r\n")
        match = _CONNECT.fullmatch(request.partition(b"\r\n")[0])
        target = match[1].decode("ascii").lower() if match else ""
        if target not in _CONTROL and not _RUNTIME.fullmatch(target):
            writer.write(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            raise ValueError("Forbidden CONNECT target")
        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await writer.drain()
        header = await reader.readexactly(5)

    # Keep the original framing for Google, including fragmented ClientHellos.
    records = []
    hello = bytearray()
    while True:
        size = int.from_bytes(header[3:], "big")
        if (header[:3] not in (b"\x16\x03\x01", b"\x16\x03\x03") or not 0 < size <= 16384
                or len(hello) + size > 65536 or len(records) >= 32):
            raise ValueError("Invalid TLS handshake record")
        fragment = await reader.readexactly(size)
        records.extend((header, fragment))
        hello.extend(fragment)
        if len(hello) >= 4 and len(hello) >= 4 + int.from_bytes(hello[1:4], "big"):
            break
        header = await reader.readexactly(5)
    if hello[0] != 1 or len(hello) != 4 + int.from_bytes(hello[1:4], "big"):
        raise ValueError("Expected one ClientHello")
    host = _server_name(hello)
    if (host != target if target else not _RUNTIME.fullmatch(host)):
        raise ValueError("Forbidden TLS hostname")
    return host, records


async def _connect(host: str):
    # Resolve only in the manager. Pin the validated address, never resolve the
    # name again during connect or let a resolver search domain change the name.
    addresses = await asyncio.get_running_loop().getaddrinfo(
        host + ".", 443, family=socket.AF_INET, type=socket.SOCK_STREAM
    )
    ip = ipaddress.IPv4Address(addresses[0][4][0])
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        raise OSError("Non-public Colab address")
    return await asyncio.open_connection(str(ip), 443, family=socket.AF_INET, flags=socket.AI_NUMERICHOST)


async def _serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, key: bytes) -> None:
    try:
        if not hmac.compare_digest(await asyncio.wait_for(reader.readexactly(len(key)), 5), key):
            return
        host, records = await asyncio.wait_for(_destination(reader, writer), 10)
        upstream, output = await asyncio.wait_for(_connect(host), 10)
        output.writelines(records)
        await relay(reader, writer, upstream, output)
    except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        pass  # Never log handshake data or proxy headers from a notebook.
    finally:
        writer.close()


@asynccontextmanager
async def gateway(key: bytes, host: str, port: int):
    clients = set()

    def accept(reader, writer):
        if len(clients) >= 128:
            writer.close()
            return
        task = asyncio.create_task(_serve(reader, writer, key))
        clients.add(task)
        task.add_done_callback(clients.discard)

    server = await asyncio.start_server(accept, host, port, limit=16384)
    try:
        yield server.sockets[0].getsockname()
    finally:
        server.close()
        for task in clients:
            task.cancel()
        await asyncio.gather(*clients, return_exceptions=True)
        await server.wait_closed()
