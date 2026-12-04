from datetime import timedelta

from sqlalchemy import delete

from app.clock import db_now
from app.models import IntelCheckItem
from tests.support import (
    add_check_items,
    add_needs_human,
    finish_all_but,
    headers,
    make_item,
    review,
)


def test_submit_blocked_by_one_pending_check_item(client, db):
    item = make_item(db)
    add_check_items(db, item)
    checks = finish_all_but(client, item, keep_pending=1)
    pending = checks[-1]

    response = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())

    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "unfinished_items"
    assert body["count"] == 1
    assert len(body["unfinished"]) == 1
    entry = body["unfinished"][0]
    assert entry["check_item_id"] == pending["id"]
    assert entry["field"] == pending["field"]
    assert entry["reason"] == "result_pending"


def test_submit_succeeds_when_every_item_is_ok(client, db):
    item = make_item(db)
    add_check_items(db, item)
    finish_all_but(client, item)

    response = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "submitted"
    assert body["submitted_at"]
    assert body["lock_released"] is True


def test_wrong_result_also_blocks_submit(client, db):
    item = make_item(db)
    add_check_items(db, item)
    checks = finish_all_but(client, item, keep_pending=1)
    target = checks[-1]
    patched = client.patch(
        "/api/intel/check-items/%s" % target["id"],
        json={"result": "wrong", "note": "机构名与原文不一致"},
        headers=headers(),
    )
    assert patched.status_code == 200, patched.text

    response = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())

    assert response.status_code == 409
    assert response.json()["unfinished"][0]["reason"] == "result_wrong"


def test_submit_blocked_by_unresolved_needs_human_tag(client, db):
    item = make_item(db)
    add_check_items(db, item)
    add_needs_human(db, item)
    finish_all_but(client, item)

    response = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())

    assert response.status_code == 409
    reasons = [entry["reason"] for entry in response.json()["unfinished"]]
    assert reasons == ["needs_human_unresolved"]


def test_submit_blocked_when_source_link_recheck_fails(client, db, monkeypatch):
    monkeypatch.setenv("LINK_BROKEN_HOSTS", "www.smartmfg.org.cn")
    item = make_item(db)
    add_check_items(db, item)
    finish_all_but(client, item)

    response = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())

    assert response.status_code == 409
    body = response.json()
    assert [entry["reason"] for entry in body["unfinished"]] == ["link_recheck_failed"]
    assert body["unfinished"][0]["field"] == "source_url"


def test_submit_blocked_when_no_active_check_items(client, db):
    item = make_item(db)
    add_check_items(db, item)
    db.execute(delete(IntelCheckItem).where(IntelCheckItem.item_id == item.id))
    db.commit()

    response = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())

    assert response.status_code == 409
    assert response.json()["unfinished"][0]["reason"] == "check_items_missing"


def test_submitting_twice_returns_409_already_submitted(client, db):
    item = make_item(db)
    add_check_items(db, item)
    finish_all_but(client, item)
    first = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())
    assert first.status_code == 200, first.text

    second = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())

    assert second.status_code == 409
    assert second.json()["code"] == "already_submitted"


def test_lock_of_another_employee_blocks_the_final_submit(client, db):
    item = make_item(db)
    add_check_items(db, item)
    finish_all_but(client, item, hdrs=headers("emp-a"))
    claimed = client.post("/api/intel/items/%s/claim" % item.id, headers=headers("emp-a"))
    assert claimed.status_code == 200
    expiry = db_now() + timedelta(minutes=31)

    response = client.post("/api/intel/items/%s/submit" % item.id, headers=headers("emp-b"))

    assert response.status_code == 409
    assert response.json()["code"] == "lock_held"
    assert response.json()["holder"]["agent_id"] == "emp-a"


def test_review_lists_all_unfinished_fields_together(client, db, monkeypatch):
    monkeypatch.setenv("LINK_BROKEN_HOSTS", "www.smartmfg.org.cn")
    item = make_item(db)
    add_check_items(db, item)
    add_needs_human(db, item)

    response = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())

    assert response.status_code == 409
    body = response.json()
    kinds = sorted({entry["kind"] for entry in body["unfinished"]})
    assert kinds == ["check_item", "source_link", "tag"]
    assert body["count"] == len(body["unfinished"]) == 9
