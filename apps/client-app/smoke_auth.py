"""Exercise scoped access against a disposable API and Temporal instance."""
import hashlib
import json
import os
import secrets
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def configure():
    config = {}
    for name, tenant, role in (("OP", "alpha", "operator"), ("READ", "alpha", "reader"),
                               ("REVIEW", "alpha", "reviewer"), ("FOREIGN", "beta", "reviewer")):
        token = secrets.token_urlsafe(32)
        if os.getenv("GITHUB_ACTIONS") == "true":
            with open("/dev/stderr", "w") as log:
                print(f"::add-mask::{token}", file=log)
        print(f"SMOKE_{name}={token}")
        config[hashlib.sha256(token.encode()).hexdigest()] = {"tenant": tenant, "role": role}
    print("REVIEW_TOKEN_DIGESTS=" + json.dumps(config))


def call(path, expected, token=None, body=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request("http://localhost:8000/contract-review/" + path, headers=headers,
                      data=json.dumps(body).encode() if body is not None else None)
    try:
        with urlopen(request, timeout=10) as response:
            status, result = response.status, json.load(response)
    except HTTPError as exc:
        status, result = exc.code, {}
    if status != expected:
        raise RuntimeError(f"{path}: expected {expected}, got {status}")
    return result


def verify():
    op, reader, other = [os.environ["SMOKE_" + name] for name in ("OP", "READ", "FOREIGN")]
    source = {"s3_paths": ["s3://temporal-dev/alpha/nda.pdf"]}
    call("start", 401, body=source)
    call("start", 401, "invalid", source)
    call("start", 403, reader, source)
    call("start", 403, op, {"s3_paths": ["s3://temporal-dev/beta/nda.pdf"]})
    review = call("start", 200, op, source)["workflow_id"]
    for path, body in (("status", None), ("report", None), ("assign", {"name": "A"}),
                       ("approve", {}), ("revise", {"feedback": "review"})):
        call(f"{review}/{path}", 404, other, body)
    call(f"{review}/approve", 403, reader, {})
    call(f"{review}/assign", 200, op, {"name": "A"})


if __name__ == "__main__":
    configure() if "--configure" in sys.argv else verify()
