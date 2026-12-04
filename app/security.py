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
) -> Principal:
    if not x_agent_id or not x_org_id:
        raise AppError(401, "unauthenticated", "X-Agent-Id and X-Org-Id headers are required")
    try:
        org_id = uuid.UUID(x_org_id.strip())
    except (ValueError, AttributeError):
        raise AppError(401, "unauthenticated", "X-Org-Id is not a valid identifier")
    agent_id = x_agent_id.strip()
    return Principal(
        agent_id=agent_id,
        org_id=org_id,
        role=(x_role or "viewer").strip(),
        display_name=(x_display_name or agent_id).strip(),
    )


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
