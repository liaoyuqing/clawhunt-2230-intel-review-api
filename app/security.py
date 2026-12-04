import hashlib
import hmac
import time
import uuid
from dataclasses import dataclass

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from .config import get_settings
from .errors import AppError
from .models import IntelItem


@dataclass(frozen=True)
class Principal:
    """Stub for S2-IAM: identity, org and role come from signed headers.

    The production gateway forwards the token subject as X-Agent-Id, the
    tenant as X-Org-Id and the role as X-Role; this service never trusts a
    caller supplied org id inside the payload.
    """

    agent_id: str
    org_id: uuid.UUID
    role: str
    display_name: str


def current_principal(
    x_agent_id: str | None = Header(default=None, alias="X-Agent-Id"),
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
    x_role: str | None = Header(default=None, alias="X-Role"),
    x_display_name: str | None = Header(default=None, alias="X-Display-Name"),
    x_gateway_signature: str | None = Header(default=None, alias="X-Gateway-Signature"),
    x_gateway_timestamp: str | None = Header(default=None, alias="X-Gateway-Timestamp"),
) -> Principal:
    if not x_agent_id or not x_org_id:
        raise AppError(401, "unauthenticated", "X-Agent-Id and X-Org-Id headers are required")
    try:
        org_id = uuid.UUID(x_org_id.strip())
    except (ValueError, AttributeError):
        raise AppError(401, "unauthenticated", "X-Org-Id is not a valid identifier")
    agent_id = x_agent_id.strip()
    role = (x_role or "viewer").strip()
    display_name = (x_display_name or agent_id).strip()
    verify_gateway_signature(agent_id, str(org_id), role, display_name, x_gateway_signature, x_gateway_timestamp)
    return Principal(agent_id=agent_id, org_id=org_id, role=role, display_name=display_name)


def gateway_signature_payload(
    agent_id: str, org_id: str, role: str, display_name: str, timestamp: str | int
) -> str:
    """Canonical string the gateway signs: agent_id|org_id|role|display_name|timestamp."""
    return "|".join([agent_id, org_id, role, display_name, str(timestamp)])


def sign_gateway_identity(secret: str, payload: str) -> str:
    """HMAC-SHA256 of the canonical identity string, hex encoded (gateway side)."""
    return hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_gateway_signature(
    agent_id: str,
    org_id: str,
    role: str,
    display_name: str,
    signature: str | None,
    timestamp: str | None,
) -> None:
    """Reject forged X-Org-Id/X-Role headers when a gateway secret is configured.

    With GATEWAY_SHARED_SECRET unset the service keeps the mock header mode used for
    local integration; in production the gateway must sign every forwarded identity.
    """
    settings = get_settings()
    secret = settings.gateway_shared_secret
    if not secret:
        return
    if not signature or not timestamp:
        raise AppError(
            401,
            "invalid_signature",
            "X-Gateway-Signature and X-Gateway-Timestamp are required when the gateway secret is configured",
        )
    try:
        stamp = int(str(timestamp).strip())
    except (TypeError, ValueError):
        raise AppError(401, "invalid_signature", "X-Gateway-Timestamp must be epoch seconds")
    skew = settings.gateway_signature_skew_seconds
    if abs(int(time.time()) - stamp) > skew:
        raise AppError(
            401,
            "invalid_signature",
            "gateway timestamp is outside the %d second window" % skew,
        )
    expected = sign_gateway_identity(secret, gateway_signature_payload(agent_id, org_id, role, display_name, stamp))
    provided = str(signature).strip().lower()
    if not hmac.compare_digest(expected, provided):
        raise AppError(401, "invalid_signature", "gateway signature does not match the forwarded identity")


def ensure_reviewer(principal: Principal) -> None:
    if principal.role not in get_settings().reviewer_roles:
        raise AppError(
            403,
            "forbidden_role",
            "reviewing intel items requires the member_manager or content_operator role",
        )


def parse_uuid(raw: str, subject: str = "intel item") -> uuid.UUID:
    try:
        return uuid.UUID(str(raw))
    except (ValueError, AttributeError, TypeError):
        raise AppError(404, "not_found", subject + " not found")


def load_item(session: Session, item_id: str, org_id: uuid.UUID) -> IntelItem:
    """Org scoped load: another tenant's row is indistinguishable from a missing row."""
    item = session.get(IntelItem, parse_uuid(item_id))
    if item is None or item.deleted_at is not None or item.org_id != org_id:
        raise AppError(404, "not_found", "intel item not found")
    return item
