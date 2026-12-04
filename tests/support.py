import uuid
from datetime import date

from app.clock import db_now
from app.models import IntelCheckItem, IntelItem, IntelMatch, IntelTag
from app.services import summary as summary_service

ORG_A = uuid.UUID("11111111-1111-4111-8111-111111111111")
ORG_B = uuid.UUID("22222222-2222-4222-8222-222222222222")

RAW_TEXT = (
    "2026 年 12 月 3 日，长三角智能制造协会发布《2026 年度供应链协同对接会通知》。"
    "本次对接会面向年营收 5000 万元以上的制造业会员企业，报名截止 2026 年 12 月 20 日。"
    "参会企业需提供营业执照副本与近一年纳税证明。"
    "原文链接：https://www.smartmfg.org.cn/news/2026-12-03-supply-chain.html。"
)


def headers(agent: str = "emp-a", org=ORG_A, role: str = "member_manager", name: str | None = None) -> dict:
    return {
        "X-Agent-Id": agent,
        "X-Org-Id": str(org),
        "X-Role": role,
        "X-Display-Name": name or agent,
    }


def make_item(session, org_id=ORG_A, status: str = "pending_review", **overrides) -> IntelItem:
    values = dict(
        org_id=org_id,
        title="供应链协同对接会开始报名",
        institution="长三角智能制造协会",
        published_on=date(2026, 12, 3),
        source_url="https://www.smartmfg.org.cn/news/2026-12-03-supply-chain.html",
        raw_text=RAW_TEXT,
        summary="协会发布供应链协同对接会通知，面向年营收 5000 万元以上的制造业会员企业。",
        audience="制造业会员企业",
        key_conditions=["年营收 5000 万元以上", "需提供营业执照副本"],
        deadline=date(2026, 12, 20),
        status=status,
        created_by="seed",
    )
    values.update(overrides)
    item = IntelItem(**values)
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


def add_check_items(session, item: IntelItem) -> list[IntelCheckItem]:
    created = []
    for draft in summary_service.generate_check_items(item):
        # keep the field order stable for assertions
        check = IntelCheckItem(
            org_id=item.org_id,
            item_id=item.id,
            field=draft["field"],
            field_label=draft["field_label"],
            extracted_value=draft["extracted_value"],
            source_sentence=draft["source_sentence"],
            result="pending",
            summary_version=item.summary_version,
            is_active=True,
            sort_order=draft["sort_order"],
            created_by="seed",
        )
        session.add(check)
        created.append(check)
    session.commit()
    for check in created:
        session.refresh(check)
    return created


def add_match(session, item: IntelItem, member_id: str = "m-1001", member_name: str = "测试会员甲", score: int = 88) -> IntelMatch:
    match = IntelMatch(
        org_id=item.org_id,
        item_id=item.id,
        member_id=member_id,
        member_name=member_name,
        score=score,
        created_by="seed",
    )
    session.add(match)
    session.commit()
    session.refresh(match)
    return match


def add_tag(session, item: IntelItem, name: str, source: str = "ai") -> IntelTag:
    tag = IntelTag(org_id=item.org_id, item_id=item.id, name=name, source=source, created_by="seed")
    session.add(tag)
    session.commit()
    session.refresh(tag)
    return tag


def add_needs_human(session, item: IntelItem) -> IntelTag:
    return add_tag(session, item, "needs_human")


def latest_item(session, item: IntelItem) -> IntelItem:
    session.expire_all()
    return session.get(IntelItem, item.id)


def review(client, item, hdrs=None) -> dict:
    response = client.get("/api/intel/items/%s/review" % item.id, headers=hdrs or headers())
    assert response.status_code == 200, response.text
    return response.json()


def finish_all_but(client, item, keep_pending: int = 0, hdrs=None) -> list[dict]:
    data = review(client, item, hdrs)
    checks = data["check_items"]
    target = checks[: len(checks) - keep_pending] if keep_pending else checks
    for check in target:
        response = client.patch(
            "/api/intel/check-items/%s" % check["id"],
            json={"result": "ok"},
            headers=hdrs or headers(),
        )
        assert response.status_code == 200, response.text
    return checks
