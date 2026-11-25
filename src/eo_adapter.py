"""Compatibility layer for the pinned third-party EO websocket client.
The upstream release initializes self.url and uid incorrectly and still passes
the removed websockets 'extra_headers' keyword. Avoid altering auth secrets.
"""
import asyncio
import ssl

import websockets
from ExpertOptionsToolsV2.expertoption.asyncronous import ExpertOptionAsync, WebSocketClient
from ExpertOptionsToolsV2.tracing import Logger


def create_readonly_client(token: str, url: str) -> ExpertOptionAsync:
    # Bypass broken upstream __init__: it references self.url and uid before
    # they are defined. Initialize the same fields explicitly.
    obj = ExpertOptionAsync.__new__(ExpertOptionAsync)
    obj.logger = Logger()
    obj.token = token
    obj.url = url
    obj.demo = True
    obj.uid = None
    obj.profile = None
    obj.assets_data = []
    obj.active_subscriptions = set()
    obj.candle_cache = {}
    ws = WebSocketClient(token, obj.logger, url)

    async def safe_connect():
        if ws.connected and ws.ws is not None:
            return
        # TLS certificate verification is mandatory; unlike upstream, do NOT
        # disable SSL verification. websockets 16 requires additional_headers.
        headers = {
            "Origin": "https://app.expertoption.com",
            "User-Agent": "Mozilla/5.0 (compatible; EOAnalyzer/2.0)",
        }
        ws.ws = await websockets.connect(
            url,
            ssl=ssl.create_default_context(),
            origin="https://app.expertoption.com",
            additional_headers={"User-Agent": headers["User-Agent"]},
            open_timeout=15,
            ping_interval=20,
            max_size=8_388_608,
        )
        ws.connected = True
        ws.receive_task = asyncio.create_task(ws._receive_loop())
        ws.ping_task = asyncio.create_task(ws._send_ping())

    ws.connect = safe_connect
    obj.client = ws
    return obj
