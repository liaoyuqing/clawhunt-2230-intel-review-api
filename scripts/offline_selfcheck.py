"""Offline self check (no PostgreSQL, no S2-IAM gateway).

Runs the core review flow against an in-memory SQLite database with the
FastAPI ASGI client: the models, the four lock columns and the single atomic
UPDATE all execute on SQLite as well, so the acceptance rules can be verified
without any external service. Identity headers are supplied directly (mock
mode, GATEWAY_SHARED_SECRET unset) and one extra case exercises the gateway
signature path locally.

Every case prints CASE / EXPECT / ACTUAL / RESULT. The script writes the same
output to docs/checks/offline-selfcheck.log and ends with OFFLINE_SELFCHECK_OK.
"""

import os
import sys
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["LINK_PROBE_MODE"] = "rule"
os.environ.pop("GATEWAY_SHARED_SECRET", None)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.clock import db_now  # noqa: E402
from app.config import reset_settings  # noqa: E402
from app.db import use_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Base, IntelCheckItem, IntelItem, IntelMatch  # noqa: E402
from app.security import gateway_signature_payload, sign_gateway_identity  # noqa: E402
from app.services import summary as summary_service  # noqa: E402

LOG = ROOT / "docs" / "checks" / "offline-selfcheck.log"
ORG_A = uuid.UUID("11111111-1111-4111-8111-111111111111")
ORG_B = uuid.UUID("22222222-2222-4222-8222-222222222222")
SOURCE_URL = "https://www.smartmfg.org.cn/news/2026-12-03-supply-chain.html"
RAW_TEXT = (
    "On 3 December 2026 the Yangtze Manufacturing Association published the supply chain notice for members. "
    "Annual revenue above 50 million yuan is required. "
    "Registration closes on 20 December 2026. "
    "Source: " + SOURCE_URL + "."
)

OUTPUT = []
FAILURES = []
CASES = [0]


def emit(line: str = "") -> None:
    print(line)
    OUTPUT.append(line)


def case(name: str, expect: str, actual: str, ok: bool) -> None:
    CASES[0] += 1
    emit("CASE    " + name)
    emit("EXPECT  " + expect)
    emit("ACTUAL  " + actual)
    emit("RESULT  " + ("PASS" if ok else "FAIL"))
    if not ok:
        FAILURES.append(name)
    emit()


def headers(agent: str = "emp-a", org=ORG_A, role: str = "member_manager") -> dict:
    return {"X-Agent-Id": agent, "X-Org-Id": str(org), "X-Role": role, "X-Display-Name": agent}


def seed_item(session, org=ORG_A) -> IntelItem:
    item = IntelItem(
        org_id=org,
        title="Supply chain matchmaking notice",
        institution="Yangtze Manufacturing Association",
        published_on=date(2026, 12, 3),
        source_url=SOURCE_URL,
        raw_text=RAW_TEXT,
        summary="The association opened registration for the supply chain matchmaking event.",
        audience="manufacturing member companies",
        key_conditions=["annual revenue above 50 million yuan", "business licence copy required"],
        deadline=date(2026, 12, 20),
        status="pending_review",
        created_by="seed",
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    for draft in summary_service.generate_check_items(item):
        session.add(
            IntelCheckItem(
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
        )
    session.commit()
    return item


def review(client, item, hdrs=None) -> dict:
    response = client.get("/api/intel/items/%s/review" % item.id, headers=hdrs or headers())
    assert response.status_code == 200, response.text
    return response.json()


def finish_all(client, item, keep_pending_field=None) -> None:
    for check in review(client, item)["check_items"]:
        if check["field"] == keep_pending_field:
            continue
        response = client.patch(
            "/api/intel/check-items/%s" % check["id"], json={"result": "ok"}, headers=headers()
        )
        assert response.status_code == 200, response.text


def main() -> int:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
    use_engine(engine)
    app = create_app()

    with TestClient(app) as client:
        # AC1: a single pending check item blocks submit and is listed
        session = Session()
        item = seed_item(session)
        finish_all(client, item, keep_pending_field="institution")
        response = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())
        body = response.json()
        entry = (body.get("unfinished") or [{}])[0]
        case(
            "AC1-pending-check-item-blocks-submit",
            "409 unfinished_items, count=1, field=institution, reason=result_pending",
            "status=%s code=%s count=%s field=%s reason=%s"
            % (response.status_code, body.get("code"), body.get("count"), entry.get("field"), entry.get("reason")),
            response.status_code == 409
            and body.get("code") == "unfinished_items"
            and body.get("count") == 1
            and entry.get("field") == "institution"
            and entry.get("reason") == "result_pending",
        )

        finish_all(client, item)
        response = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())
        body = response.json()
        case(
            "AC1-all-ok-submits-and-releases-lock",
            "200 status=submitted lock_released=true",
            "status=%s code=%s item_status=%s lock_released=%s"
            % (response.status_code, body.get("code"), body.get("status"), body.get("lock_released")),
            response.status_code == 200 and body.get("status") == "submitted" and body.get("lock_released") is True,
        )

        # AC2: fixed without corrected value, match removal without reason
        item2 = seed_item(session)
        first_check = review(client, item2)["check_items"][0]
        response = client.patch(
            "/api/intel/check-items/%s" % first_check["id"], json={"result": "fixed"}, headers=headers()
        )
        body = response.json()
        case(
            "AC2-fixed-without-corrected-value-422",
            "422 validation_error errors[0].field=corrected_value",
            "status=%s code=%s field=%s"
            % (response.status_code, body.get("code"), (body.get("errors") or [{}])[0].get("field")),
            response.status_code == 422
            and body.get("code") == "validation_error"
            and (body.get("errors") or [{}])[0].get("field") == "corrected_value",
        )

        match = IntelMatch(
            org_id=item2.org_id, item_id=item2.id, member_id="m-offline", member_name="member A", score=88, created_by="seed"
        )
        session.add(match)
        session.commit()
        session.refresh(match)
        response = client.post("/api/intel/matches/%s/remove" % match.id, json={}, headers=headers())
        body = response.json()
        case(
            "AC2-remove-match-without-reason-422",
            "422 validation_error errors[0].field=reason",
            "status=%s code=%s field=%s"
            % (response.status_code, body.get("code"), (body.get("errors") or [{}])[0].get("field")),
            response.status_code == 422 and (body.get("errors") or [{}])[0].get("field") == "reason",
        )

        # AC3: second employee cannot claim an unexpired lock; takeover after expiry
        item3 = seed_item(session)
        first = client.post("/api/intel/items/%s/claim" % item3.id, headers=headers("emp-a"))
        second = client.post("/api/intel/items/%s/claim" % item3.id, headers=headers("emp-b"))
        second_body = second.json()
        holder = (second_body.get("holder") or {})
        case(
            "AC3-second-employee-gets-409-lock-held",
            "200 for emp-a then 409 lock_held with holder emp-a",
            "first=%s second=%s code=%s holder=%s"
            % (first.status_code, second.status_code, second_body.get("code"), holder.get("agent_id")),
            first.status_code == 200
            and second.status_code == 409
            and second_body.get("code") == "lock_held"
            and holder.get("agent_id") == "emp-a",
        )

        session.expire_all()
        stale = session.get(IntelItem, item3.id)
        stale.lock_expires_at = db_now() - timedelta(minutes=1)
        session.add(stale)
        session.commit()
        takeover = client.post("/api/intel/items/%s/claim" % item3.id, headers=headers("emp-b"))
        takeover_body = takeover.json()
        new_holder = (takeover_body.get("holder") or {}).get("agent_id")
        case(
            "AC3-expired-lease-can-be-taken-over",
            "200 renewed=false holder=emp-b",
            "status=%s renewed=%s holder=%s" % (takeover.status_code, takeover_body.get("renewed"), new_holder),
            takeover.status_code == 200 and takeover_body.get("renewed") is False and new_holder == "emp-b",
        )

        # AC4: another org gets 404 on read, write and claim, without leaking fields
        item4 = seed_item(session, org=ORG_B)
        foreign_check = review(client, item4, headers("emp-b", org=ORG_B))["check_items"][0]
        foreign_headers = headers("emp-b", org=ORG_B)
        read = client.get("/api/intel/items/%s/review" % item.id, headers=foreign_headers)
        read_body = read.json()
        write = client.patch(
            "/api/intel/check-items/%s" % foreign_check["id"], json={"result": "ok"}, headers=headers("emp-a", org=ORG_A)
        )
        claim = client.post("/api/intel/items/%s/claim" % item.id, headers=foreign_headers)
        leaked = any(key in read_body for key in ("title", "summary", "institution"))
        case(
            "AC4-cross-org-read-write-claim-404",
            "404 not_found on GET/PATCH/claim, response carries no title/summary",
            "read=%s write=%s claim=%s code=%s leaked_fields=%s"
            % (read.status_code, write.status_code, claim.status_code, read_body.get("code"), leaked),
            read.status_code == 404
            and write.status_code == 404
            and claim.status_code == 404
            and read_body.get("code") == "not_found"
            and not leaked,
        )

        # Summary endpoint: missing body field is rejected and nothing is written
        item5 = seed_item(session)
        before = review(client, item5)
        response = client.put("/api/intel/items/%s/summary" % item5.id, json={}, headers=headers())
        body = response.json()
        after = review(client, item5)
        case(
            "summary-missing-returns-422-and-keeps-value",
            "422 errors[0].field=summary, stored summary and summary_version unchanged",
            "status=%s field=%s summary_unchanged=%s version=%s->%s"
            % (
                response.status_code,
                (body.get("errors") or [{}])[0].get("field"),
                after["summary"] == before["summary"],
                before["summary_version"],
                after["summary_version"],
            ),
            response.status_code == 422
            and (body.get("errors") or [{}])[0].get("field") == "summary"
            and after["summary"] == before["summary"]
            and after["summary_version"] == before["summary_version"],
        )

        # Gateway signature path is also verifiable offline
        os.environ["GATEWAY_SHARED_SECRET"] = "offline-selfcheck-secret"
        reset_settings()
        try:
            stamp = int(time.time())
            hdrs = headers("signed-employee")
            payload = gateway_signature_payload(
                hdrs["X-Agent-Id"], hdrs["X-Org-Id"], hdrs["X-Role"], hdrs["X-Display-Name"], stamp
            )
            hdrs["X-Gateway-Timestamp"] = str(stamp)
            hdrs["X-Gateway-Signature"] = sign_gateway_identity(os.environ["GATEWAY_SHARED_SECRET"], payload)
            signed = client.get("/api/intel/items/%s/review" % item5.id, headers=hdrs)
        finally:
            os.environ.pop("GATEWAY_SHARED_SECRET", None)
            reset_settings()
        case(
            "gateway-signature-accepted-offline",
            "200 with a valid HMAC signature over the mock identity headers",
            "status=%s role=%s" % (signed.status_code, (signed.json().get("permissions") or {}).get("role")),
            signed.status_code == 200,
        )

        session.close()

    emit("CASES   %d run, %d passed, %d failed" % (CASES[0], CASES[0] - len(FAILURES), len(FAILURES)))
    if FAILURES:
        emit("OFFLINE_SELFCHECK_FAILED: " + ", ".join(FAILURES))
    else:
        emit("OFFLINE_SELFCHECK_OK")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("\n".join(OUTPUT) + "\n", encoding="utf-8")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
