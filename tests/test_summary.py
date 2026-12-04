from tests.support import add_check_items, headers, make_item, review


def test_summary_update_regenerates_check_items(client, db):
    item = make_item(db)
    old_checks = add_check_items(db, item)
    old_id = old_checks[0].id

    response = client.put(
        "/api/intel/items/%s/summary" % item.id,
        json={
            "summary": "协会发布对接会通知，面向年营收 8000 万元以上的制造业会员企业，需提前报名。",
            "audience": "制造业会员企业（营收 8000 万元以上）",
            "key_conditions": ["年营收 8000 万元以上", "需提前报名"],
        },
        headers=headers(),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary_version"] == 2
    assert body["superseded_check_items"] == 7
    assert body["regenerated_check_items"] == 7
    assert all(check["summary_version"] == 2 for check in body["check_items"])

    current = review(client, item)
    assert current["summary_version"] == 2
    assert len(current["check_items"]) == 7
    conditions = [check["extracted_value"] for check in current["check_items"] if check["field"].startswith("key_condition")]
    assert conditions == ["年营收 8000 万元以上", "需提前报名"]

    stale = client.patch(
        "/api/intel/check-items/%s" % old_id,
        json={"result": "ok"},
        headers=headers(),
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "check_item_superseded"


def test_summary_longer_than_150_characters_returns_422(client, db):
    item = make_item(db)
    add_check_items(db, item)

    response = client.put(
        "/api/intel/items/%s/summary" % item.id,
        json={"summary": "情" * 151},
        headers=headers(),
    )

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["errors"][0]["field"] == "summary"
    assert "151" in body["errors"][0]["message"]


def test_summary_at_the_limit_is_accepted(client, db):
    item = make_item(db)
    add_check_items(db, item)

    response = client.put(
        "/api/intel/items/%s/summary" % item.id,
        json={"summary": "情" * 150},
        headers=headers(),
    )

    assert response.status_code == 200, response.text
    assert response.json()["summary_length"] == 150


def test_submitted_item_returns_to_review_after_summary_change(client, db):
    item = make_item(db)
    add_check_items(db, item)
    for check in review(client, item)["check_items"]:
        assert client.patch(
            "/api/intel/check-items/%s" % check["id"],
            json={"result": "ok"},
            headers=headers(),
        ).status_code == 200
    assert client.post("/api/intel/items/%s/submit" % item.id, headers=headers()).status_code == 200

    changed = client.put(
        "/api/intel/items/%s/summary" % item.id,
        json={"summary": "修改后的摘要，全部核对项需要重新核对。"},
        headers=headers(),
    )

    assert changed.status_code == 200, changed.text
    assert response_status(client, item) == "pending_review"
    blocked = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "unfinished_items"


def response_status(client, item) -> str:
    return review(client, item)["status"]
