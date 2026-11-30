"""Private demo credentials: store digests of random bearer tokens, never raw tokens."""
import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)
ROLES = {"reader", "operator", "reviewer"}


@dataclass(frozen=True)
class Principal:
    tenant: str
    role: str

    @property
    def workflow_prefix(self):
        return f"contract-review-{self.tenant}-"


def authenticate(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None:
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})
    digest = hashlib.sha256(credentials.credentials.encode()).hexdigest()
    try:
        entries = json.loads(os.environ["REVIEW_TOKEN_DIGESTS"])
        if not isinstance(entries, dict) or not entries:
            raise ValueError
        for token_hash, entry in entries.items():
            if not re.fullmatch(r"[0-9a-f]{64}", token_hash):
                raise ValueError
            tenant, role = entry["tenant"], entry["role"]
            if not re.fullmatch(r"[a-z0-9]{1,32}", tenant) or role not in ROLES:
                raise ValueError
            if hmac.compare_digest(token_hash, digest):
                return Principal(tenant, role)
    except (KeyError, TypeError, ValueError):
        raise HTTPException(503, "Review authentication unavailable") from None
    raise HTTPException(401, "Invalid bearer token", headers={"WWW-Authenticate": "Bearer"})


def authorize(*roles):
    def check(request: Request, principal: Principal = Depends(authenticate)):
        workflow_id = request.path_params.get("workflow_id")
        if workflow_id is not None and not re.fullmatch(
            re.escape(principal.workflow_prefix) + r"[0-9a-f]{32}", workflow_id
        ):
            raise HTTPException(404, "Review not found")
        if principal.role not in roles:
            raise HTTPException(403, "Insufficient permissions")
        return principal
    return check


def check_sources(paths, principal):
    bucket = os.getenv("REVIEW_S3_BUCKET")
    if not bucket:
        raise HTTPException(503, "Review source configuration unavailable")
    prefix = f"s3://{bucket}/{principal.tenant}/"
    for path in paths:
        key = path.removeprefix(prefix)
        if (not path.startswith(prefix) or not key.lower().endswith(".pdf")
                or any(part in {"", ".", ".."} for part in key.split("/"))
                or any(char in key for char in ("\\", ":", "%", "\x00"))):
            raise HTTPException(403, "Source outside permitted contract documents")
