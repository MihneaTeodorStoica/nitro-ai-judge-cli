from __future__ import annotations

import asyncio
import os
import socket
import ssl
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import proxy_bypass_environment

from nitro_ai_judge_cli.manager import colab_gateway, colab_network


_RUNTIME = "8080-m-s-abcdef-b.us-west1.prod.r.colab.dev"
_CONTROL = "colab.research.google.com"


def _hello(host: str | None) -> bytes:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    output = ssl.MemoryBIO()
    client = context.wrap_bio(ssl.MemoryBIO(), output, server_hostname=host)
    try:
        client.do_handshake()
    except ssl.SSLWantReadError:
        return output.read()
    raise AssertionError("Expected a TLS ClientHello")


async def _request(reader, writer, authority: str, version="1.1") -> bytes:
    writer.write(f"CONNECT {authority} HTTP/{version}\r\nHost: {authority}\r\n\r\n".encode())
    return await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2)


class ColabGatewayTests(unittest.IsolatedAsyncioTestCase):
    key = bytes(range(32))

    async def open(self, address):
        reader, writer = await asyncio.open_connection(*address)
        writer.write(self.key)
        return reader, writer

    async def test_only_authenticated_fallback_can_use_gateway(self) -> None:
        async with colab_gateway.gateway(self.key, "127.0.0.1", 0) as address:
            reader, writer = await asyncio.open_connection(*address)
            writer.write(bytes(32))
            self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
            writer.close()
            reader, writer = await self.open(address)
            self.addCleanup(writer.close)
            self.assertIn(b" 200 ", await _request(reader, writer, _CONTROL + ":443"))
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")

    async def test_denies_non_colab_authorities_and_other_runtime_services(self) -> None:
        async with colab_gateway.gateway(self.key, "127.0.0.1", 0) as address:
            for authority in (
                "127.0.0.1:443", "[::1]:443", "metadata.google.internal:443", "example.org:443",
                "accounts.google.com:443", "drive.googleapis.com:443", "files.googleusercontent.com:443",
                "colab.research.google.com:80", "colab.research.google.com.evil.org:443",
                "oauth2.googleapis.com@localhost:443", "oauth2.googleapis.com.:443",
                "8080-m-s-runtime.us-west1.prod.r.colab.dev.example.org:443",
                "8080-m-s-runtime..prod.r.colab.dev:443", "9000-m-s-runtime.us-west1.prod.colab.dev:443",
            ):
                with self.subTest(authority=authority):
                    reader, writer = await self.open(address)
                    try:
                        self.assertIn(b" 403 ", await _request(reader, writer, authority))
                    finally:
                        writer.close()

    async def test_requires_matching_sni_before_dialing_even_for_allowed_hosts(self) -> None:
        with patch.object(colab_gateway, "_connect", side_effect=OSError) as dial:
            async with colab_gateway.gateway(self.key, "127.0.0.1", 0) as address:
                for target, payload in (
                    (_CONTROL, _hello("oauth2.googleapis.com")), (_CONTROL, _hello(None)),
                    (_CONTROL, b"GET / HTTP/1.1\r\n\r\n"), (_RUNTIME, _hello("example.org")),
                    (None, _hello("example.org")), (None, _hello(_CONTROL)),
                ):
                    with self.subTest(target=target):
                        reader, writer = await self.open(address)
                        try:
                            if target:
                                self.assertIn(b" 200 ", await _request(reader, writer, target + ":443"))
                            writer.write(payload)
                            self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
                        finally:
                            writer.close()
            dial.assert_not_awaited()

    async def test_private_dns_answers_never_reach_the_connector(self) -> None:
        loop = asyncio.get_running_loop()
        with patch.object(loop, "getaddrinfo") as resolve, patch.object(asyncio, "open_connection") as dial:
            for ip in ("0.0.0.0", "127.0.0.1", "10.1.0.1", "169.254.169.254", "100.64.0.1", "224.0.0.1"):
                with self.subTest(ip=ip):
                    resolve.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]
                    with self.assertRaises(OSError):
                        await colab_gateway._connect(_CONTROL)
            dial.assert_not_awaited()
            resolve.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.1.1", 443))]
            await colab_gateway._connect(_CONTROL)
            self.assertEqual(dial.await_args.args, ("142.250.1.1", 443))

    async def test_notebook_clients_use_only_loopback_and_preserve_tls_records(self) -> None:
        async def echo(reader, writer):
            try:
                while chunk := await reader.read(65536):
                    writer.write(chunk)
                    await writer.drain()
            finally:
                writer.close()

        async def terminal_client(host, port, *, resolver):
            (family, address), = await resolver.resolve(host, port)
            return await asyncio.open_connection(*address, family=family)

        server = await asyncio.start_server(echo, "127.0.0.1", 0)
        reached = []

        async def connect(host):
            reached.append(host)
            return await asyncio.open_connection(*server.sockets[0].getsockname())

        terminal = SimpleNamespace(websocket_connect=terminal_client)
        app = SimpleNamespace()
        async with colab_gateway.gateway(self.key, "127.0.0.1", 0) as address:
            await self.exercise_clients(address, terminal, app, server, connect, reached)

    async def exercise_clients(self, address, terminal, app, server, connect, reached):
        with (
            patch.dict(sys.modules, jupyterlab_colab=SimpleNamespace(terminal=terminal)),
            patch.dict(os.environ, NO_PROXY="*", no_proxy="*", NAIJ_COLAB_GATEWAY_IP=address[0],
                       NAIJ_COLAB_GATEWAY_KEY=self.key.hex()),
            patch.object(colab_network, "_GATEWAY_PORT", address[1]),
            patch.object(colab_gateway, "_connect", connect),
        ):
            await colab_network._start(app)
            async with server, app._naij_colab_proxy:
                proxy = urlsplit(os.environ["HTTPS_PROXY"])
                self.assertEqual((proxy.scheme, proxy.hostname), ("http", "127.0.0.1"))
                self.assertEqual(os.environ["https_proxy"], proxy.geturl())
                self.assertTrue(proxy_bypass_environment("submission-proxy:9000"))
                self.assertTrue(proxy_bypass_environment("127.0.0.1:8888"))
                self.assertFalse(proxy_bypass_environment(_CONTROL))
                hosts = [_CONTROL, "oauth2.googleapis.com", "colaboratory.googleapis.com",
                         "8080-m-s-abcdef-c.us-central1-1.prod.colab.dev", _RUNTIME]
                for host in hosts:
                    with self.subTest(host=host):
                        if host == _RUNTIME:
                            reader, writer = await terminal.websocket_connect(host, 443)
                        else:
                            reader, writer = await asyncio.open_connection(proxy.hostname, proxy.port)
                            response = await _request(reader, writer, host + ":443", "1.0")
                            self.assertIn(b" 200 ", response)
                        try:
                            # Split the handshake across two TLS records, including inside the SNI.
                            data = _hello(host)
                            n = data.index(host.encode()) + 3
                            records = b"".join(data[:3] + len(part).to_bytes(2, "big") + part
                                               for part in (data[5:n], data[n:]))
                            writer.write(records)
                            self.assertEqual(await asyncio.wait_for(reader.readexactly(len(records)), 2), records)
                        finally:
                            writer.close()
                self.assertEqual(reached, hosts)
