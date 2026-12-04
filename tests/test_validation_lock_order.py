from app.models import IntelCheckItem, IntelItem
from tests.support import add_check_items, headers, make_item, review

HOLDER = headers(agent="emp-a")
NON_HOLDER = headers(agent="emp-b")


def _fresh_item(db, item):
    db.expire_all()
    return db.get(IntelItem, item.id)


def test_non_holder_missing_corrected_value_returns_422_and_keeps_lock(client, db):
    """Field validation runs before ensure_write_access: a malformed write never
    touches the lock, so another employee cannot use it to steal or renew a lease.
    """
    item = make_item(db)
    checks = add_check_items(db, item)
    claim = client.post("/api/intel/items/%s/claim" % item.id, headers=HOLDER)
    assert claim.status_code == 200, claim.text
    before = _fresh_item(db, item)
    holder_before = before.lock_holder_id
    expires_before = before.lock_expires_at

    response = client.patch(
        "/api/intel/check-items/%s" % checks[0].id,
        json={"result": "fixed"},
        headers=NON_HOLDER,
    )

    assert response.status_code == 422, response.text
    assert response.json()["errors"][0]["field"] == "corrected_value"
    after = _fresh_item(db, item)
    assert after.lock_holder_id == holder_before == "emp-a"
    assert after.lock_expires_at == expires_before


def test_holder_missing_corrected_value_returns_422_and_does_not_persist(client, db):
    item = make_item(db)
    checks = add_check_items(db, item)
    assert client.post("/api/intel/items/%s/claim" % item.id, headers=HOLDER).status_code == 200

    response = client.patch(
        "/api/intel/check-items/%s" % checks[0].id,
        json={"result": "fixed"},
        headers=HOLDER,
    )

    assert response.status_code == 422, response.text
    assert response.json()["errors"][0]["field"] == "corrected_value"
    db.expire_all()
    row = db.get(IntelCheckItem, checks[0].id)
    assert row.result == "pending"
    assert row.corrected_value is None
    assert row.reviewed_by is None


def test_summary_missing_returns_422_and_keeps_value(client, db):
    """An empty body must not be read as a NULL/empty overwrite: the request is
    rejected and the stored summary plus its version stay exactly as they were.
    """
    item = make_item(db)
    before = review(client, item)

    response = client.put("/api/intel/items/%s/summary" % item.id, json={}, headers=headers())

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["errors"][0]["field"] == "summary"
    after = review(client, item)
    assert after["summary"] == before["summary"]
    assert after["summary_version"] == before["summary_version"]
