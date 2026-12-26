"""TLS setup must stay strict and must not block the event loop."""
import ssl
import threading
from unittest.mock import patch

from bridge.config import AppConfig, BridgeConfig, GoeConfig, OcppConfig
from bridge.ocpp_bridge import _connect_websocket, _ssl_context


def config(url):
    return AppConfig(GoeConfig("localhost"), OcppConfig(url, "test"), BridgeConfig())


async def test_certificates_are_loaded_outside_the_event_loop():
    threads = []
    original = ssl.create_default_context
    def create():
        threads.append(threading.get_ident())
        return original()
    with patch("bridge.ocpp_bridge.ssl.create_default_context", create):
        context = await _ssl_context(config("wss://localhost/test"))
    assert len(threads) == 1 and threads[0] != threading.get_ident()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert _connect_websocket(config("wss://localhost/test"), context).connection_kwargs["ssl"] is context


async def test_plain_test_endpoint_uses_no_tls():
    assert await _ssl_context(config("ws://localhost/test")) is None
