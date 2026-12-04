from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..clock import db_now, iso_z
from ..config import get_settings
from ..db import get_session
from ..errors import AppError
from ..models import IntelCheckItem, IntelItem, IntelMatch, IntelTag
from ..schemas import CheckItemUpdate, MatchRemove, RejectRequest, SummaryUpdate, TagsUpdate
from ..security import Principal, current_principal, ensure_reviewer, load_item, parse_uuid
from ..serializers import check_item_payload, item_payload, match_payload, tag_payload
from ..services import gate, lock, summary
from ..services.linkcheck import get_link_probe

router = APIRouter(prefix="/api/intel", tags=["intel"])


def _active_checks(session: Session, item_id) -> list[IntelCheckItem]:
    return list(
        session.scalars(
            select(IntelCheckItem)
            .where(IntelCheckItem.item_id == item_id, IntelCheckItem.is_active.is_(True))
            .order_by(IntelCheckItem.sort_order, IntelCheckItem.field)
        ).all()
    )


def _tags(session: Session, item_id) -> list[IntelTag]:
    return list(session.scalars(select(IntelTag).where(IntelTag.item_id == item_id).order_by(IntelTag.name)).all())


def _matches(session: Session, item_id) -> list[IntelMatch]:
    return list(session.scalars(select(IntelMatch).where(IntelMatch.item_id == item_id).order_by(IntelMatch.score.desc())).all())


def _require_reason(raw: str | None, field: str = "reason") -> str:
    text = (raw or "").strip()
    minimum = get_settings().reason_min_chars
    if len(text) < minimum:
        raise AppError(
            422,
            "validation_error",
            "%s must be at least %d characters" % (field, minimum),
            {"errors": [{"field": field, "message": "at least %d non-space characters are required" % minimum}]},
        )
    return text


@router.get("/items/{item_id}/review")
def get_review(
    item_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
) -> dict:
    item = load_item(session, item_id, principal.org_id)
    ensure_reviewer(principal)
    payload = item_payload(item, principal, db_now())
    payload["check_items"] = [check_item_payload(check) for check in _active_checks(session, item.id)]
    payload["tags"] = [tag_payload(tag) for tag in _tags(session, item.id)]
    payload["matches"] = [match_payload(match) for match in _matches(session, item.id)]
    payload["permissions"] = {"role": principal.role, "can_review": True}
    return payload


@router.post("/items/{item_id}/claim")
def claim_item(
    item_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
) -> dict:
    item = load_item(session, item_id, principal.org_id)
    ensure_reviewer(principal)
    return lock.claim(session, item, principal, db_now(), get_settings().lock_ttl_seconds)


@router.patch("/check-items/{check_id}")
def update_check_item(
    check_id: str,
    body: CheckItemUpdate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
) -> dict:
    check = session.get(IntelCheckItem, parse_uuid(check_id, "check item"))
    if check is None or check.org_id != principal.org_id:
        raise AppError(404, "not_found", "check item not found")
    item = load_item(session, str(check.item_id), principal.org_id)
    ensure_reviewer(principal)
    if not check.is_active:
        raise AppError(
            409,
            "check_item_superseded",
            "this check item was regenerated after the summary changed",
            {"check_item_id": str(check.id), "summary_version": check.summary_version},
        )
    corrected = (body.corrected_value or "").strip()
    if body.result == "fixed" and not corrected:
        raise AppError(
            422,
            "validation_error",
            "corrected_value is required when result is fixed",
            {"errors": [{"field": "corrected_value", "message": "a non-empty corrected value is required"}]},
        )
    now = db_now()
    lock.ensure_write_access(session, item, principal, now, get_settings().lock_ttl_seconds)
    check.result = body.result
    check.corrected_value = corrected if body.result == "fixed" else None
    check.note = (body.note or "").strip() or None
    check.reviewed_by = principal.agent_id
    check.reviewed_at = now
    session.add(check)
    session.commit()
    session.refresh(check)
    return {"check_item": check_item_payload(check), "summary_version": check.summary_version}


@router.put("/items/{item_id}/summary")
def update_summary(
    item_id: str,
    body: SummaryUpdate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
) -> dict:
    item = load_item(session, item_id, principal.org_id)
    ensure_reviewer(principal)
    text = (body.summary or "").strip()
    limit = get_settings().summary_max_chars
    if not text:
        raise AppError(
            422,
            "validation_error",
            "summary must not be empty",
            {"errors": [{"field": "summary", "message": "summary must not be empty"}]},
        )
    if len(text) > limit:
        raise AppError(
            422,
            "validation_error",
            "summary exceeds %d characters" % limit,
            {"errors": [{"field": "summary", "message": "at most %d characters, got %d" % (limit, len(text))}]},
        )
    now = db_now()
    lock.ensure_write_access(session, item, principal, now, get_settings().lock_ttl_seconds)
    item.summary = text
    if body.audience is not None:
        item.audience = body.audience.strip() or None
    if body.key_conditions is not None:
        item.key_conditions = [str(value).strip() for value in body.key_conditions if str(value).strip()]
    if body.deadline is not None:
        item.deadline = body.deadline
    if item.status == "submitted":
        item.status = "pending_review"
        item.submitted_at = None
    superseded, created = summary.regenerate(session, item, now, principal.agent_id)
    session.refresh(item)
    return {
        "item_id": str(item.id),
        "summary_version": item.summary_version,
        "summary_length": len(text),
        "superseded_check_items": superseded,
        "regenerated_check_items": len(created),
        "check_items": [check_item_payload(check) for check in created],
    }


@router.patch("/items/{item_id}/tags")
def update_tags(
    item_id: str,
    body: TagsUpdate,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
) -> dict:
    item = load_item(session, item_id, principal.org_id)
    ensure_reviewer(principal)
    added = [(name or "").strip() for name in body.add]
    removed = [(name or "").strip() for name in body.remove]
    if any(not name for name in added):
        raise AppError(422, "validation_error", "tag name must not be empty", {"errors": [{"field": "add", "message": "tag name must not be empty"}]})
    if any(not name for name in removed):
        raise AppError(422, "validation_error", "tag name must not be empty", {"errors": [{"field": "remove", "message": "tag name must not be empty"}]})
    note = None
    if body.resolve_needs_human:
        note = _require_reason(body.resolution_note, "resolution_note")
    now = db_now()
    lock.ensure_write_access(session, item, principal, now, get_settings().lock_ttl_seconds)
    existing = {tag.name: tag for tag in _tags(session, item.id)}
    for name in added:
        tag = existing.get(name)
        if tag is None:
            tag = IntelTag(org_id=item.org_id, site_id=item.site_id, created_by=principal.agent_id, item_id=item.id, name=name, source="human")
            session.add(tag)
            existing[name] = tag
        else:
            tag.source = "human"
    for name in removed:
        tag = existing.get(name)
        if tag is not None:
            session.delete(tag)
            existing.pop(name, None)
    if body.resolve_needs_human:
        item.needs_human_resolved_at = now
        item.needs_human_resolved_by = principal.agent_id
        item.needs_human_note = note
        for tag in existing.values():
            if tag.name == "needs_human":
                tag.needs_human_resolved_at = now
                tag.needs_human_resolved_by = principal.agent_id
                tag.needs_human_note = note
    session.add(item)
    session.commit()
    return {
        "item_id": str(item.id),
        "tags": [tag_payload(tag) for tag in _tags(session, item.id)],
        "needs_human": {
            "resolved_at": iso_z(item.needs_human_resolved_at),
            "resolved_by": item.needs_human_resolved_by,
            "note": item.needs_human_note,
        },
    }


@router.post("/matches/{match_id}/remove")
def remove_match(
    match_id: str,
    body: MatchRemove,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
) -> dict:
    match = session.get(IntelMatch, parse_uuid(match_id, "intel match"))
    if match is None or match.org_id != principal.org_id:
        raise AppError(404, "not_found", "intel match not found")
    item = load_item(session, str(match.item_id), principal.org_id)
    ensure_reviewer(principal)
    reason = _require_reason(body.reason)
    if match.removed_at is not None:
        raise AppError(409, "already_removed", "this match was already removed", {"removed_at": iso_z(match.removed_at)})
    now = db_now()
    lock.ensure_write_access(session, item, principal, now, get_settings().lock_ttl_seconds)
    match.removed_at = now
    match.removed_by = principal.agent_id
    match.remove_reason = reason
    session.add(match)
    session.commit()
    session.refresh(match)
    return {"match": match_payload(match), "item_id": str(item.id)}


@router.post("/items/{item_id}/link-check")
def recheck_source_link(
    item_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
) -> dict:
    item = load_item(session, item_id, principal.org_id)
    ensure_reviewer(principal)
    status = gate.run_link_recheck(session, item, get_link_probe(), db_now(), force=True)
    return {
        "item_id": str(item.id),
        "status": status,
        "detail": item.link_check_detail,
        "checked_at": iso_z(item.link_checked_at),
    }


@router.post("/items/{item_id}/submit")
def submit_item(
    item_id: str,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
) -> dict:
    item = load_item(session, item_id, principal.org_id)
    ensure_reviewer(principal)
    if item.status == "submitted":
        raise AppError(409, "already_submitted", "this item was already submitted", {"submitted_at": iso_z(item.submitted_at)})
    if item.status == "rejected":
        raise AppError(409, "invalid_state", "a rejected item cannot be submitted", {"rejected_at": iso_z(item.rejected_at)})
    now = db_now()
    gate.run_link_recheck(session, item, get_link_probe(), now)
    unfinished = gate.unfinished_entries(session, item)
    if unfinished:
        raise AppError(409, "unfinished_items", "cannot submit: unfinished review items", {"unfinished": unfinished, "count": len(unfinished), "item_id": str(item.id)})
    lock.ensure_write_access(session, item, principal, now, get_settings().lock_ttl_seconds)
    item.status = "submitted"
    item.submitted_at = now
    lock.release(session, item)
    session.add(item)
    session.commit()
    session.refresh(item)
    return {
        "item_id": str(item.id),
        "status": item.status,
        "submitted_at": iso_z(item.submitted_at),
        "summary_version": item.summary_version,
        "submitted_by": principal.agent_id,
        "lock_released": item.lock_holder_id is None,
    }


@router.post("/items/{item_id}/reject")
def reject_item(
    item_id: str,
    body: RejectRequest,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_session),
) -> dict:
    item = load_item(session, item_id, principal.org_id)
    ensure_reviewer(principal)
    reason = _require_reason(body.reason)
    if item.status == "submitted":
        raise AppError(409, "invalid_state", "a submitted item cannot be rejected", {"submitted_at": iso_z(item.submitted_at)})
    if item.status == "rejected":
        raise AppError(409, "invalid_state", "this item was already rejected", {"rejected_at": iso_z(item.rejected_at)})
    now = db_now()
    lock.ensure_write_access(session, item, principal, now, get_settings().lock_ttl_seconds)
    item.status = "rejected"
    item.rejected_at = now
    item.reject_reason = reason
    lock.release(session, item)
    session.add(item)
    session.commit()
    session.refresh(item)
    return {
        "item_id": str(item.id),
        "status": item.status,
        "rejected_at": iso_z(item.rejected_at),
        "reject_reason": item.reject_reason,
        "lock_released": item.lock_holder_id is None,
    }
