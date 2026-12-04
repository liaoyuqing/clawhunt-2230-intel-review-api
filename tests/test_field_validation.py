from tests.support import add_check_items, add_match, headers, make_item, review


def _first_check(client, item):
    return review(client, item)["check_items"][0]


def test_fixed_without_corrected_value_returns_422(client, db):
    item = make_item(db)
    add_check_items(db, item)
    check = _first_check(client, item)

    response = client.patch(
        "/api/intel/check-items/%s" % check["id"],
        json={"result": "fixed"},
        headers=headers(),
    )

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["errors"][0]["field"] == "corrected_value"


def test_fixed_with_blank_corrected_value_returns_422(client, db):
    item = make_item(db)
    add_check_items(db, item)
    check = _first_check(client, item)

    response = client.patch(
        "/api/intel/check-items/%s" % check["id"],
        json={"result": "fixed", "corrected_value": "   "},
        headers=headers(),
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "corrected_value"


def test_fixed_with_a_value_is_accepted(client, db):
    item = make_item(db)
    add_check_items(db, item)
    check = _first_check(client, item)

    response = client.patch(
        "/api/intel/check-items/%s" % check["id"],
        json={"result": "fixed", "corrected_value": "长三角智能装备协会"},
        headers=headers(),
    )

    assert response.status_code == 200, response.text
    body = response.json()["check_item"]
    assert body["result"] == "fixed"
    assert body["corrected_value"] == "长三角智能装备协会"


def test_unknown_result_value_returns_422(client, db):
    item = make_item(db)
    add_check_items(db, item)
    check = _first_check(client, item)

    response = client.patch(
        "/api/intel/check-items/%s" % check["id"],
        json={"result": "maybe"},
        headers=headers(),
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "result"


def test_remove_match_without_reason_returns_422(client, db):
    item = make_item(db)
    add_check_items(db, item)
    match = add_match(db, item)

    response = client.post("/api/intel/matches/%s/remove" % match.id, json={}, headers=headers())

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["errors"][0]["field"] == "reason"


def test_remove_match_with_too_short_reason_returns_422(client, db):
    item = make_item(db)
    add_check_items(db, item)
    match = add_match(db, item)

    response = client.post(
        "/api/intel/matches/%s/remove" % match.id,
        json={"reason": "错"},
        headers=headers(),
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "reason"


def test_remove_match_with_reason_is_recorded(client, db):
    item = make_item(db)
    add_check_items(db, item)
    match = add_match(db, item)

    response = client.post(
        "/api/intel/matches/%s/remove" % match.id,
        json={"reason": "该会员属于服务业，与本次制造业对接会不匹配"},
        headers=headers(),
    )

    assert response.status_code == 200, response.text
    body = response.json()["match"]
    assert body["removed"] is True
    assert body["remove_reason"] == "该会员属于服务业，与本次制造业对接会不匹配"
    assert body["removed_by"] == "emp-a"

    again = client.post(
        "/api/intel/matches/%s/remove" % match.id,
        json={"reason": "重复提交同一个剔除请求"},
        headers=headers(),
    )
    assert again.status_code == 409
    assert again.json()["code"] == "already_removed"


def test_reject_without_reason_returns_422(client, db):
    item = make_item(db)
    response = client.post("/api/intel/items/%s/reject" % item.id, json={"reason": " "}, headers=headers())
    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "reason"
