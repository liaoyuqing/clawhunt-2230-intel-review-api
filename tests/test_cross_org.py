import uuid

from tests.support import ORG_A, ORG_B, add_check_items, add_match, headers, make_item


def test_cross_org_read_returns_404_without_any_field(client, db):
    item = make_item(db)
    add_check_items(db, item)

    response = client.get("/api/intel/items/%s/review" % item.id, headers=headers("emp-b", org=ORG_B))

    assert response.status_code == 404, response.text
    body = response.json()
    assert body["code"] == "not_found"
    assert "title" not in body
    assert "summary" not in body
    assert "供应链协同对接会开始报名" not in response.text


def test_cross_org_check_item_patch_returns_404(client, db):
    item = make_item(db)
    checks = add_check_items(db, item)

    response = client.patch(
        "/api/intel/check-items/%s" % checks[0].id,
        json={"result": "ok"},
        headers=headers("emp-b", org=ORG_B),
    )

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_cross_org_match_removal_returns_404(client, db):
    item = make_item(db)
    add_check_items(db, item)
    match = add_match(db, item)

    response = client.post(
        "/api/intel/matches/%s/remove" % match.id,
        json={"reason": "跨租户尝试剔除匹配"},
        headers=headers("emp-b", org=ORG_B),
    )

    assert response.status_code == 404


def test_same_org_without_review_role_gets_403_not_404(client, db):
    item = make_item(db)
    add_check_items(db, item)

    response = client.get(
        "/api/intel/items/%s/review" % item.id,
        headers=headers("emp-x", org=ORG_A, role="sales_rep"),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "forbidden_role"


def test_missing_item_in_own_org_is_also_404(client, db):
    response = client.get(
        "/api/intel/items/%s/review" % uuid.uuid4(),
        headers=headers(),
    )
    assert response.status_code == 404

    malformed = client.get("/api/intel/items/not-a-uuid/review", headers=headers())
    assert malformed.status_code == 404
