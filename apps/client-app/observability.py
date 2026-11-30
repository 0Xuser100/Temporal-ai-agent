"""Emit one structured event per HTTP request with bounded route cardinality."""
import json
import logging
from time import perf_counter
from uuid import uuid4


logger = logging.getLogger("uvicorn.error")


class RequestTelemetry:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        started = perf_counter()
        request_id = uuid4().hex
        status = 500
        failed = False

        async def send_with_id(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except BaseException:
            failed = True
            raise
        finally:
            logger.info(json.dumps({
                "event": "http_request",
                "request_id": request_id,
                "method": scope["method"],
                "route": getattr(scope.get("route"), "path", "unmatched"),
                "status": status,
                "failed": failed or status >= 500,
                "duration_ms": round(1000 * (perf_counter() - started), 2),
            }))
