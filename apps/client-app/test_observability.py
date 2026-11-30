import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from observability import RequestTelemetry


class TelemetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_event_correlates_with_header_and_uses_route_template(self):
        async def handler(scope, receive, send):
            scope["route"] = SimpleNamespace(path="/review/{id}")
            await send({"type": "http.response.start", "status": 503})
        send = AsyncMock()
        with self.assertLogs("uvicorn.error", "INFO") as logs:
            await RequestTelemetry(handler)({"type": "http", "method": "GET",
                                            "path": "/review/private-id"}, None, send)
        event = json.loads(logs.records[0].getMessage())
        self.assertEqual(event["request_id"].encode(), dict(send.await_args.args[0]["headers"])[b"x-request-id"])
        self.assertEqual(event["route"], "/review/{id}")
        self.assertTrue(event["failed"])
        self.assertEqual(event["status"], 503)
        self.assertGreaterEqual(event["duration_ms"], 0)
        self.assertNotIn("private-id", logs.output[0])

    async def test_exception_is_recorded_and_propagates(self):
        with self.assertLogs("uvicorn.error", "INFO") as logs:
            with self.assertRaises(RuntimeError):
                await RequestTelemetry(AsyncMock(side_effect=RuntimeError()))(
                    {"type": "http", "method": "POST"}, None, AsyncMock())
        self.assertTrue(json.loads(logs.records[0].getMessage())["failed"])
