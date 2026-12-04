from datetime import datetime, timedelta

from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from ..clock import iso_z
from ..errors import AppError
from ..models import IntelItem
from ..security import Principal


def _holder_block(item: IntelItem) -> dict:
    return {
        "holder": {
            "agent_id": item.lock_holder_id,
            "name": item.lock_holder_name,
        },
        "expires_at": iso_z(item.lock_expires_at),
    }


def _lease_is_active(item: IntelItem, now: datetime) -> bool:
    return (
        item.lock_holder_id is not None
        and item.lock_expires_at is not None
        and item.lock_expires_at > now
    )


def _write_lease(session: Session, item: IntelItem, principal: Principal, now: datetime, ttl: int, keep_acquired: bool) -> bool:
    """Single statement claim: the row level predicate decides the winner.

    The UPDATE is atomic and takes the row lock in PostgreSQL, so two workers
    cannot both win even when they run in different processes.
    """
    expires = now + timedelta(seconds=ttl)
    values = {
        "lock_holder_id": principal.agent_id,
        "lock_holder_name": principal.display_name,
        "lock_expires_at": expires,
    }
    if not keep_acquired:
        values["lock_acquired_at"] = now
    stmt = (
        update(IntelItem)
        .where(
            IntelItem.id == item.id,
            IntelItem.org_id == principal.org_id,
            IntelItem.deleted_at.is_(None),
            or_(
                IntelItem.lock_holder_id.is_(None),
                IntelItem.lock_holder_id == principal.agent_id,
                IntelItem.lock_expires_at.is_(None),
                IntelItem.lock_expires_at <= now,
            ),
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    result = session.execute(stmt)
    session.commit()
    session.refresh(item)
    return result.rowcount == 1


def claim(session: Session, item: IntelItem, principal: Principal, now: datetime, ttl: int) -> dict:
    active = _lease_is_active(item, now)
    if active and item.lock_holder_id != principal.agent_id:
        raise AppError(409, "lock_held", "another employee is reviewing this item", _holder_block(item))
    renewed = active and item.lock_holder_id == principal.agent_id
    won = _write_lease(session, item, principal, now, ttl, keep_acquired=renewed)
    if not won:
        session.refresh(item)
        if item.lock_holder_id == principal.agent_id:
            renewed = True
        else:
            raise AppError(409, "lock_held", "another employee is reviewing this item", _holder_block(item))
    return {
        "item_id": str(item.id),
        "holder": {"agent_id": item.lock_holder_id, "name": item.lock_holder_name},
        "acquired_at": iso_z(item.lock_acquired_at),
        "expires_at": iso_z(item.lock_expires_at),
        "ttl_seconds": ttl,
        "renewed": renewed,
    }


def ensure_write_access(session: Session, item: IntelItem, principal: Principal, now: datetime, ttl: int) -> None:
    """A write by a reviewer takes a free lock, renews its own lease, and
    is rejected while another employee holds an unexpired lease.

    An expired lease is never reused silently: the previous holder must claim
    again, so a worker stalled past the timeout cannot overwrite newer edits.
    """
    if item.lock_holder_id is None:
        claim(session, item, principal, now, ttl)
        return
    if item.lock_holder_id == principal.agent_id:
        if not _lease_is_active(item, now):
            raise AppError(
                409,
                "lock_expired",
                "your review lock expired, claim the item again",
                {"expires_at": iso_z(item.lock_expires_at), "holder": {"agent_id": item.lock_holder_id, "name": item.lock_holder_name}},
            )
        claim(session, item, principal, now, ttl)
        return
    if not _lease_is_active(item, now):
        raise AppError(
            409,
            "lock_expired",
            "the previous review lock expired, claim the item before writing",
            {"expires_at": iso_z(item.lock_expires_at), "holder": {"agent_id": item.lock_holder_id, "name": item.lock_holder_name}},
        )
    raise AppError(409, "lock_held", "another employee is reviewing this item", _holder_block(item))


def release(session: Session, item: IntelItem) -> None:
    item.lock_holder_id = None
    item.lock_holder_name = None
    item.lock_acquired_at = None
    item.lock_expires_at = None
