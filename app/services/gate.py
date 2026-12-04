from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..clock import iso_z
from ..models import IntelCheckItem, IntelItem, IntelTag
from ..security import Principal

LINK_CHECK_TTL = timedelta(hours=24)


def run_link_recheck(session: Session, item: IntelItem, probe, now: datetime, force: bool = False) -> str:
    stale = item.link_checked_at is None or (now - item.link_checked_at) > LINK_CHECK_TTL
    if not force and not stale and item.link_check_status is not None:
        return item.link_check_status
    result = probe.check(item.source_url)
    item.link_check_status = result.status
    item.link_checked_at = now
    item.link_check_detail = result.detail
    session.add(item)
    session.commit()
    session.refresh(item)
    return result.status


def unfinished_entries(session: Session, item: IntelItem) -> list[dict]:
    unfinished: list[dict] = []
    checks = session.scalars(
        select(IntelCheckItem)
        .where(IntelCheckItem.item_id == item.id, IntelCheckItem.is_active.is_(True))
        .order_by(IntelCheckItem.sort_order, IntelCheckItem.field)
    ).all()
    if not checks:
        unfinished.append(
            {
                "kind": "check_items",
                "check_item_id": None,
                "field": "summary",
                "reason": "check_items_missing",
                "message": "save the summary again to regenerate the check items",
            }
        )
    for check in checks:
        if check.result == "ok":
            continue
        if check.result == "fixed" and (check.corrected_value or "").strip():
            continue
        reason = "result_%s" % check.result
        if check.result == "fixed":
            reason = "corrected_value_missing"
        unfinished.append(
            {
                "kind": "check_item",
                "check_item_id": str(check.id),
                "field": check.field,
                "reason": reason,
                "message": "check item %s is not finished" % check.field_label,
            }
        )

    tags = session.scalars(select(IntelTag).where(IntelTag.item_id == item.id)).all()
    needs_human = [t for t in tags if t.name == "needs_human" and t.needs_human_resolved_at is None]
    if needs_human:
        unfinished.append(
            {
                "kind": "tag",
                "check_item_id": None,
                "field": "tags",
                "reason": "needs_human_unresolved",
                "tag": "needs_human",
                "message": "the needs_human tag must be resolved with a note before submit",
            }
        )

    if item.link_check_status != "ok":
        unfinished.append(
            {
                "kind": "source_link",
                "check_item_id": None,
                "field": "source_url",
                "reason": "link_recheck_failed",
                "message": "the source link did not pass the recheck (%s)" % (item.link_check_detail or "unknown"),
            }
        )
    return unfinished


def submit_summary(item: IntelItem, principal: Principal, now: datetime, unfinished: list[dict]) -> dict:
    return {
        "code": "unfinished_items",
        "message": "cannot submit: %d unfinished item(s)" % len(unfinished),
        "item_id": str(item.id),
        "summary_version": item.summary_version,
        "checked_by": principal.agent_id,
        "checked_at": iso_z(now),
        "unfinished": unfinished,
        "count": len(unfinished),
    }
