"""Capture acceptance evidence from a real PostgreSQL 16 run.

The script creates a private schema, seeds one intel item with the crawler
fixtures, drives the HTTP API through an ASGI client and writes the raw
response bodies into docs/checks. It never prints or stores the database
credential and drops the schema on exit.

Usage (DATABASE_URL is injected by the deployment environment):
    python scripts/capture_evidence.py
"""

import json
import os
import sys
import uuid
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA = os.environ.get("EVIDENCE_SCHEMA", "intel_evidence")
OUT = ROOT / "docs" / "checks"
ORG_A = uuid.UUID("11111111-1111-4111-8111-111111111111")
ORG_B = uuid.UUID("22222222-2222-4222-8222-222222222222")
SOURCE_URL = "https://www.smartmfg.org.cn/news/2026-12-03-supply-chain.html"


def headers(agent: str, org=ORG_A, role: str = "member_manager") -> dict:
    return {"X-Agent-Id": agent, "X-Org-Id": str(org), "X-Role": role, "X-Display-Name": agent}


def write(name: str, body) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote docs/checks/%s" % name)


def main() -> int:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url.startswith("postgresql"):
        print("DATABASE_URL must point at PostgreSQL 16", file=sys.stderr)
        return 2

    from sqlalchemy import create_engine, text

    admin = create_engine(url, isolation_level="AUTOCOMMIT", future=True)
    with admin.connect() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS %s" % SCHEMA))
    admin.dispose()

    engine = create_engine(url, future=True, connect_args={"options": "-csearch_path=%s" % SCHEMA})
    os.environ["DATABASE_URL"] = url

    from fastapi.testclient import TestClient
    from freezegun import freeze_time

    from app.clock import db_now
    from app.db import use_engine
    from app.main import create_app
    from app.models import Base, IntelItem, IntelMatch
    from app.services import summary as summary_service

    use_engine(engine)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    item = IntelItem(
        org_id=ORG_A,
        title="供应链协同对接会开始报名",
        institution="长三角智能制造协会",
        published_on=date(2026, 12, 3),
        source_url=SOURCE_URL,
        raw_text=(
            "2026 年 12 月 3 日，长三角智能制造协会发布《2026 年度供应链协同对接会通知》。"
            "本次对接会面向年营收 5000 万元以上的制造业会员企业，报名截止 2026 年 12 月 20 日。"
            "参会企业需提供营业执照副本与近一年纳税证明。"
            "原文链接：%s。" % SOURCE_URL
        ),
        summary="协会发布供应链协同对接会通知，面向年营收 5000 万元以上的制造业会员企业。",
        audience="制造业会员企业",
        key_conditions=["年营收 5000 万元以上", "需提供营业执照副本"],
        deadline=date(2026, 12, 20),
        status="pending_review",
        created_by="evidence",
    )
    from app.models import IntelCheckItem

    from app.db import get_session_factory

    session = get_session_factory()()
    session.add(item)
    session.commit()
    session.refresh(item)
    checks = []
    for draft in summary_service.generate_check_items(item):
        check = IntelCheckItem(
            org_id=ORG_A,
            item_id=item.id,
            field=draft["field"],
            field_label=draft["field_label"],
            extracted_value=draft["extracted_value"],
            source_sentence=draft["source_sentence"],
            result="pending",
            summary_version=item.summary_version,
            is_active=True,
            sort_order=draft["sort_order"],
            created_by="evidence",
        )
        session.add(check)
        checks.append(check)
    match = IntelMatch(
        org_id=ORG_A,
        item_id=item.id,
        member_id="m-1001",
        member_name="测试会员甲",
        score=88,
        created_by="evidence",
    )
    session.add(match)
    session.commit()
    session.close()

    app = create_app()
    with TestClient(app) as client:
        review = client.get("/api/intel/items/%s/review" % item.id, headers=headers("emp-a"))
        assert review.status_code == 200, review.text
        body = review.json()
        write(
            "review-200.json",
            {
                "status_code": review.status_code,
                "item": {key: body[key] for key in ("id", "title", "institution", "published_on", "source_url", "summary", "audience", "deadline", "summary_version", "lock")},
                "check_item_count": len(body["check_items"]),
                "check_items": body["check_items"],
                "tags": body["tags"],
                "matches": body["matches"],
            },
        )

        fixed = client.patch(
            "/api/intel/check-items/%s" % checks[0].id,
            json={"result": "fixed"},
            headers=headers("emp-a"),
        )
        write("fixed-422.json", {"status_code": fixed.status_code, "body": fixed.json()})

        removed = client.post("/api/intel/matches/%s/remove" % match.id, json={}, headers=headers("emp-a"))
        write("match-422.json", {"status_code": removed.status_code, "body": removed.json()})

        cross = client.get("/api/intel/items/%s/review" % item.id, headers=headers("emp-b", org=ORG_B))
        write("cross-org-404.json", {"status_code": cross.status_code, "body": cross.json()})

        for check in checks[1:]:
            ok = client.patch(
                "/api/intel/check-items/%s" % check.id,
                json={"result": "ok"},
                headers=headers("emp-a"),
            )
            assert ok.status_code == 200, ok.text

        blocked = client.post("/api/intel/items/%s/submit" % item.id, headers=headers("emp-a"))
        assert blocked.status_code == 409, blocked.text
        write("submit-409.json", {"status_code": blocked.status_code, "body": blocked.json()})

        timeline = []
        with freeze_time("2026-12-04 10:00:00") as frozen:
            claim_a = client.post("/api/intel/items/%s/claim" % item.id, headers=headers("emp-a"))
            assert claim_a.status_code == 200, claim_a.text
            timeline.append({"clock": "2026-12-04T10:00:00Z", "actor": "emp-a", "action": "claim", "status_code": claim_a.status_code, "expires_at": claim_a.json()["expires_at"], "renewed": claim_a.json()["renewed"]})
            claim_b = client.post("/api/intel/items/%s/claim" % item.id, headers=headers("emp-b"))
            timeline.append({"clock": "2026-12-04T10:00:00Z", "actor": "emp-b", "action": "claim", "status_code": claim_b.status_code, "code": claim_b.json()["code"], "holder": claim_b.json()["holder"]["agent_id"]})
            frozen.move_to("2026-12-04 10:20:00")
            renewed = client.post("/api/intel/items/%s/claim" % item.id, headers=headers("emp-a"))
            timeline.append({"clock": "2026-12-04T10:20:00Z", "actor": "emp-a", "action": "claim", "status_code": renewed.status_code, "expires_at": renewed.json()["expires_at"], "renewed": renewed.json()["renewed"]})
            frozen.move_to("2026-12-04 10:51:00")
            takeover = client.post("/api/intel/items/%s/claim" % item.id, headers=headers("emp-b"))
            timeline.append({"clock": "2026-12-04T10:51:00Z", "actor": "emp-b", "action": "claim", "status_code": takeover.status_code, "expires_at": takeover.json()["expires_at"], "renewed": takeover.json()["renewed"]})
        write("lock-409.json", {"status_code": claim_b.status_code, "body": claim_b.json()})
        write("lock-timeline.json", timeline)

        # the frozen lease is now in the past: claim again in real time before writing
        reclaim = client.post("/api/intel/items/%s/claim" % item.id, headers=headers("emp-b"))
        assert reclaim.status_code == 200, reclaim.text

        ok = client.patch(
            "/api/intel/check-items/%s" % checks[0].id,
            json={"result": "fixed", "corrected_value": "长三角智能装备协会"},
            headers=headers("emp-b"),
        )
        assert ok.status_code == 200, ok.text

        submitted = client.post("/api/intel/items/%s/submit" % item.id, headers=headers("emp-b"))
        assert submitted.status_code == 200, submitted.text
        write(
            "submit-200.json",
            {"status_code": submitted.status_code, "body": submitted.json(), "check_items": client.get("/api/intel/items/%s/review" % item.id, headers=headers("emp-b")).json()["check_items"]},
        )

    Base.metadata.drop_all(engine)
    engine.dispose()
    admin = create_engine(url, isolation_level="AUTOCOMMIT", future=True)
    with admin.connect() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS %s CASCADE" % SCHEMA))
    admin.dispose()
    print("schema %s dropped" % SCHEMA)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
