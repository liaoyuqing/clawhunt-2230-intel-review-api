from tests.support import add_check_items, add_needs_human, headers, make_item, review


def _tag_names(client, item) -> list[str]:
    return [tag["name"] for tag in review(client, item)["tags"]]


def test_tags_are_added_and_removed_with_human_source(client, db):
    item = make_item(db)
    add_check_items(db, item)

    added = client.patch(
        "/api/intel/items/%s/tags" % item.id,
        json={"add": ["政策补贴", "供应链"], "remove": []},
        headers=headers(),
    )
    assert added.status_code == 200, added.text
    tags = added.json()["tags"]
    assert [tag["name"] for tag in tags] == ["供应链", "政策补贴"]
    assert all(tag["source"] == "human" for tag in tags)

    removed = client.patch(
        "/api/intel/items/%s/tags" % item.id,
        json={"add": [], "remove": ["供应链"]},
        headers=headers(),
    )
    assert removed.status_code == 200
    assert [tag["name"] for tag in removed.json()["tags"]] == ["政策补贴"]


def test_empty_tag_name_returns_422(client, db):
    item = make_item(db)
    add_check_items(db, item)

    response = client.patch(
        "/api/intel/items/%s/tags" % item.id,
        json={"add": ["  "]},
        headers=headers(),
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "add"


def test_needs_human_resolution_requires_a_note(client, db):
    item = make_item(db)
    add_check_items(db, item)
    add_needs_human(db, item)

    response = client.patch(
        "/api/intel/items/%s/tags" % item.id,
        json={"resolve_needs_human": True},
        headers=headers(),
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "resolution_note"


def test_resolving_needs_human_unblocks_submit(client, db):
    item = make_item(db)
    add_check_items(db, item)
    add_needs_human(db, item)
    for check in review(client, item)["check_items"]:
        assert client.patch(
            "/api/intel/check-items/%s" % check["id"],
            json={"result": "ok"},
            headers=headers(),
        ).status_code == 200

    blocked = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())
    assert blocked.status_code == 409
    assert blocked.json()["unfinished"][0]["reason"] == "needs_human_unresolved"

    resolved = client.patch(
        "/api/intel/items/%s/tags" % item.id,
        json={"resolve_needs_human": True, "resolution_note": "已电话核实机构全称，确认无误"},
        headers=headers(),
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["needs_human"]["resolved_by"] == "emp-a"

    submitted = client.post("/api/intel/items/%s/submit" % item.id, headers=headers())
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "submitted"
