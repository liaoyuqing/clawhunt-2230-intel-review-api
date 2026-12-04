from .clock import iso_date, iso_z
from .models import IntelCheckItem, IntelItem, IntelMatch, IntelTag
from .security import Principal


def check_item_payload(check: IntelCheckItem) -> dict:
    return {
        "id": str(check.id),
        "field": check.field,
        "field_label": check.field_label,
        "extracted_value": check.extracted_value,
        "source_sentence": check.source_sentence,
        "result": check.result,
        "corrected_value": check.corrected_value,
        "note": check.note,
        "reviewed_by": check.reviewed_by,
        "reviewed_at": iso_z(check.reviewed_at),
        "summary_version": check.summary_version,
        "is_active": check.is_active,
    }


def tag_payload(tag: IntelTag) -> dict:
    return {
        "id": str(tag.id),
        "name": tag.name,
        "source": tag.source,
        "needs_human_resolved_at": iso_z(tag.needs_human_resolved_at),
        "needs_human_resolved_by": tag.needs_human_resolved_by,
        "needs_human_note": tag.needs_human_note,
    }


def match_payload(match: IntelMatch) -> dict:
    return {
        "id": str(match.id),
        "member_id": match.member_id,
        "member_name": match.member_name,
        "score": match.score,
        "removed": match.removed_at is not None,
        "removed_at": iso_z(match.removed_at),
        "removed_by": match.removed_by,
        "remove_reason": match.remove_reason,
    }


def lock_payload(item: IntelItem, principal: Principal, now) -> dict | None:
    if item.lock_holder_id is None:
        return None
    active = item.lock_expires_at is not None and item.lock_expires_at > now
    remaining = 0
    if item.lock_expires_at is not None:
        remaining = max(0, int((item.lock_expires_at - now).total_seconds()))
    return {
        "holder_agent_id": item.lock_holder_id,
        "holder_name": item.lock_holder_name,
        "acquired_at": iso_z(item.lock_acquired_at),
        "expires_at": iso_z(item.lock_expires_at),
        "remaining_seconds": remaining,
        "active": active,
        "is_mine": item.lock_holder_id == principal.agent_id,
    }


def item_payload(item: IntelItem, principal: Principal, now) -> dict:
    return {
        "id": str(item.id),
        "org_id": str(item.org_id),
        "title": item.title,
        "institution": item.institution,
        "published_on": iso_date(item.published_on),
        "source_url": item.source_url,
        "summary": item.summary,
        "audience": item.audience,
        "key_conditions": list(item.key_conditions or []),
        "deadline": iso_date(item.deadline),
        "status": item.status,
        "summary_version": item.summary_version,
        "link_check": {
            "status": item.link_check_status,
            "checked_at": iso_z(item.link_checked_at),
            "detail": item.link_check_detail,
        },
        "needs_human": {
            "resolved_at": iso_z(item.needs_human_resolved_at),
            "resolved_by": item.needs_human_resolved_by,
            "note": item.needs_human_note,
        },
        "lock": lock_payload(item, principal, now),
        "submitted_at": iso_z(item.submitted_at),
        "rejected_at": iso_z(item.rejected_at),
        "reject_reason": item.reject_reason,
        "created_at": iso_z(item.created_at),
        "updated_at": iso_z(item.updated_at),
    }
