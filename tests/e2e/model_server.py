"""A deterministic OpenAI-compatible fixture that checks extracted PDF evidence."""
import json
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def respond(prompt):
    markers = ["CLAUSE491", "CLAUSE682"]
    present = [marker for marker in markers if marker in prompt]
    if "Contract text:" in prompt and len(present) == 1:
        return {"summary": present[0], "key_risks": "Review payment deadline"}
    if "individually analyzed" in prompt and present == markers:
        return {"overall_risk_level": "Medium", "top_cross_contract_risks": " and ".join(markers),
                "recommended_actions": "Confirm payment dates"}
    if "REVIEWER FEEDBACK" in prompt and "Clarify renewal timing" in prompt and present == markers:
        return {"overall_risk_level": "Medium", "top_cross_contract_risks": " and ".join(markers),
                "recommended_actions": "Clarify renewal timing"}
    raise ValueError("Unexpected prompt or missing fixture evidence")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        try:
            Path("/tmp/fail-next-model-call").unlink()
        except FileNotFoundError:
            pass
        else:
            self.send_error(422, "Injected one-shot fixture error")
            return
        try:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            content = respond(request["messages"][0]["content"])
        except (ValueError, KeyError, IndexError):
            self.send_error(422, "Fixture evidence mismatch")
            return
        reply = json.dumps({"id": "fixture", "object": "chat.completion", "created": 0,
                            "model": "fixture-model", "choices": [{"index": 0,
                            "finish_reason": "stop", "message": {"role": "assistant",
                            "content": json.dumps(content)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8001), Handler).serve_forever()
