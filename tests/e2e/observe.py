"""Verify traces and queue alerts from running backends; write their actual responses."""
import json
import os
import secrets
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from review import call, wait_report

OUT = Path("evidence")
OUT.mkdir(exist_ok=True)


def get(url):
    with urlopen(url, timeout=8) as resp:
        return json.load(resp)


def record(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2), encoding="utf-8")


def until(check, seconds=180):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            result = check()
        except (HTTPError, URLError):
            result = None
        if result:
            return result
        time.sleep(2)
    raise TimeoutError(f"Timed out: {check}")


def submit():
    trace_id = secrets.token_hex(16)
    request = Request("http://localhost:8000/contract-review/start",
                      headers={"Authorization": "Bearer " + os.environ["SMOKE_OP"],
                               "Content-Type": "application/json",
                               "traceparent": f"00-{trace_id}-{secrets.token_hex(8)}-01"},
                      data=json.dumps({"s3_paths": ["s3://temporal-dev/alpha/one/contract.pdf",
                                                     "s3://temporal-dev/alpha/two/contract.pdf"]}).encode())
    with urlopen(request, timeout=15) as response:
        review = json.load(response)["workflow_id"]
    return trace_id, review


def finish(review):
    wait_report(review, lambda r: r.get("status") == "awaiting-review")
    call(review + "/approve", "REVIEW", {})
    wait_report(review, lambda r: r.get("status") == "completed")


def fetch_trace(trace_id, retry):
    data = get("http://localhost:16686/api/traces/" + trace_id)
    if not data.get("data"):
        return None
    spans = data["data"][0]["spans"]
    names = " ".join(span["operationName"] for span in spans)
    expected = ["POST /contract-review/start", "ContractReviewWorkflow", "extract_pdf", "llm.chat"]
    if not all(name in names for name in expected):
        return None
    llm = [{tag["key"]: tag["value"] for tag in span["tags"]} for span in spans
           if span["operationName"] == "llm.chat"]
    if retry and not (any(tag.get("temporal.activity.attempt", 0) >= 2 for tag in llm)
                      and any(tag.get("error") or tag.get("otel.status_code") == "ERROR" for tag in llm)):
        return None
    return data


def alerts():
    return get("http://localhost:9090/api/v1/alerts")["data"]["alerts"]


def firing():
    return [a for a in alerts() if a["labels"].get("alertname") == "ReviewQueueWait" and a["state"] == "firing"]


def recovered():
    samples = get("http://localhost:9090/api/v1/query?query=review_queue_oldest_wait_seconds")["data"]["result"]
    return samples if samples and float(samples[0]["value"][1]) <= 8 and not firing() else None


def compose(*args):
    subprocess.run(["docker", "compose", *args], check=True)


trace_id, review = submit()
finish(review)
record("success-trace.json", until(lambda: fetch_trace(trace_id, False)))
(OUT / "success-id.txt").write_text(trace_id)
compose("stop", "worker")
trace_id, review = submit()
record("alert-firing.json", until(firing))
compose("exec", "-T", "fixture-llm", "touch", "/tmp/fail-next-model-call")
compose("start", "worker")
finish(review)
record("retry-trace.json", until(lambda: fetch_trace(trace_id, True)))
(OUT / "retry-id.txt").write_text(trace_id)
record("alert-recovered.json", until(recovered))
record("llm-calls.json", get("http://localhost:9090/api/v1/query?query=review_llm_calls_total"))
