import re
from datetime import datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from ..models import IntelCheckItem, IntelItem

FIELD_LABELS = {
    "institution": "机构",
    "published_on": "日期",
    "audience": "适用对象",
    "deadline": "截止日期",
    "source_url": "原文链接",
    "summary": "摘要",
}

FIELD_KEYWORDS = {
    "institution": ("机构", "主办", "承办", "协办", "由", "公司", "协会"),
    "published_on": ("年", "月", "日", "发布", "通知"),
    "audience": ("适用", "面向", "对象", "会员", "企业"),
    "deadline": ("截止", "报名", "申报", "前"),
    "source_url": ("http", "原文", "链接"),
}

_SENTENCE_RE = re.compile(r"[^。！？；;\n]+[。！？；;]?")


def split_sentences(text: str) -> list[str]:
    return [match.group(0).strip() for match in _SENTENCE_RE.finditer(text or "") if match.group(0).strip()]


def pick_source_sentence(sentences: list[str], keywords: tuple[str, ...], value: str) -> str:
    if value and len(value) >= 2:
        for sentence in sentences:
            if value in sentence:
                return sentence
    for sentence in sentences:
        if any(keyword and keyword in sentence for keyword in keywords):
            return sentence
    return sentences[0] if sentences else ""


def _value_of(item: IntelItem, field: str) -> str | None:
    value = getattr(item, field)
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    return value.isoformat()


def generate_check_items(item: IntelItem) -> list[dict]:
    """Derive one check item per reviewer visible field plus one per condition.

    Regeneration is the contract: after the summary changes every assertion the
    reviewer sees belongs to the new summary version and carries the sentence it
    was extracted from.
    """
    sentences = split_sentences(item.raw_text)
    drafts: list[dict] = []
    for field in ("institution", "published_on", "audience", "deadline", "source_url"):
        value = _value_of(item, field)
        if value is None:
            continue
        drafts.append(
            {
                "field": field,
                "field_label": FIELD_LABELS[field],
                "extracted_value": value,
                "source_sentence": pick_source_sentence(sentences, FIELD_KEYWORDS[field], value),
            }
        )
    for index, condition in enumerate(item.key_conditions or [], start=1):
        text = str(condition).strip()
        if not text:
            continue
        drafts.append(
            {
                "field": "key_condition_%d" % index,
                "field_label": "关键条件 %d" % index,
                "extracted_value": text,
                "source_sentence": pick_source_sentence(sentences, (text[:6],), text),
            }
        )
    for index, draft in enumerate(drafts):
        draft["sort_order"] = index
    if not drafts:
        drafts.append(
            {
                "field": "summary",
                "field_label": FIELD_LABELS["summary"],
                "extracted_value": item.summary,
                "source_sentence": pick_source_sentence(sentences, ("",), item.summary),
            }
        )
    for index, draft in enumerate(drafts):
        draft["sort_order"] = index
    return drafts


def regenerate(session: Session, item: IntelItem, now: datetime, actor: str) -> tuple[int, list[IntelCheckItem]]:
    superseded = session.execute(
        update(IntelCheckItem)
        .where(IntelCheckItem.item_id == item.id, IntelCheckItem.is_active.is_(True))
        .values(is_active=False, superseded_at=now)
        .execution_options(synchronize_session=False)
    ).rowcount
    item.summary_version = (item.summary_version or 0) + 1
    created: list[IntelCheckItem] = []
    for draft in generate_check_items(item):
        check = IntelCheckItem(
            org_id=item.org_id,
            site_id=item.site_id,
            created_by=actor,
            item_id=item.id,
            field=draft["field"],
            field_label=draft["field_label"],
            extracted_value=draft["extracted_value"],
            source_sentence=draft["source_sentence"],
            result="pending",
            summary_version=item.summary_version,
            is_active=True,
            sort_order=draft["sort_order"],
        )
        session.add(check)
        created.append(check)
    session.add(item)
    session.commit()
    for check in created:
        session.refresh(check)
    return superseded, created
