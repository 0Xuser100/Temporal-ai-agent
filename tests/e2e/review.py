"""Drive review through the public HTTP API, including a worker restart."""
import json
import os
import subprocess
import time
from urllib.request import Request, urlopen


def call(path, role, body=None):
    headers = {"Authorization": "Bearer " + os.environ["SMOKE_" + role],
               "Content-Type": "application/json"}
    req = Request("http://localhost:8000/contract-review/" + path, headers=headers,
                  data=None if body is None else json.dumps(body).encode())
    with urlopen(req, timeout=30) as resp:
        return json.load(resp)


def wait_report(review, predicate):
    deadline = time.monotonic() + 360
    while time.monotonic() < deadline:
        reply = call(review + "/report", "READ")
        if reply["execution_report"] not in ("RUNNING", "COMPLETED"):
            raise RuntimeError("Review ended: " + str(reply["execution_report"]))
        report = reply.get("workflow_report") or {}
        if predicate(report):
            return report
        time.sleep(1)
    raise TimeoutError("Review did not reach the expected state")


def verify_live_model():
    source = "s3://temporal-dev/alpha/one/contract.pdf"
    review = call("start", "OP", {"s3_paths": [source]})["workflow_id"]
    ready = wait_report(review, lambda r: r.get("status") == "awaiting-review")
    assert ready["sources"] == [source]
    fields = ("overall_risk_level", "top_cross_contract_risks", "recommended_actions")
    assert all(ready["report"].get(field) for field in fields), "Missing report fields"
    call(review + "/assign", "OP", {"name": "CPU smoke reviewer"})
    call(review + "/approve", "REVIEW", {})
    final = wait_report(review, lambda r: r.get("status") == "completed")
    assert final["approved_by"] == "CPU smoke reviewer"
    print("Real CPU model generated the contract report; approval completed.")


def verify_recovery():
    sources = ["s3://temporal-dev/alpha/one/contract.pdf", "s3://temporal-dev/alpha/two/contract.pdf"]
    review = call("start", "OP", {"s3_paths": sources, "max_revisions": 1})["workflow_id"]
    ready = wait_report(review, lambda r: r.get("status") == "awaiting-review")
    assert sorted(ready["sources"]) == sorted(sources)
    assert ready["report"]["top_cross_contract_risks"] == "CLAUSE491 and CLAUSE682"
    call(review + "/assign", "OP", {"name": "Fixture reviewer"})
    subprocess.run(["docker", "compose", "-f", "compose.client.yaml", "-f", "compose.e2e.yaml",
                    "restart", "worker"], check=True)
    call(review + "/revise", "REVIEW", {"feedback": "Clarify renewal timing"})
    wait_report(review, lambda r: r.get("status") == "awaiting-review" and
                r["report"]["recommended_actions"] == "Clarify renewal timing")
    call(review + "/approve", "REVIEW", {})
    final = wait_report(review, lambda r: r.get("status") == "completed")
    assert final["approved_by"] == "Fixture reviewer"
    assert sorted(final["sources"]) == sorted(sources)
    assert final["report"]["recommended_actions"] == "Clarify renewal timing"
    print("Two PDFs extracted, both clauses verified, worker restarted, report revised and approved.")


if __name__ == "__main__":
    if os.environ.get("REVIEW_MODEL_TEST") == "ollama":
        verify_live_model()
    else:
        verify_recovery()
