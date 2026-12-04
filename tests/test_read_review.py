from tests.support import add_check_items, add_match, add_tag, headers, make_item, review


def test_review_returns_every_documented_field(client, db):
    item = make_item(db)
    add_check_items(db, item)
    add_match(db, item)
    add_tag(db, item, "政策补贴")

    data = review(client, item)

    assert data["title"] == "供应链协同对接会开始报名"
    assert data["institution"] == "长三角智能制造协会"
    assert data["published_on"] == "2026-12-03"
    assert data["source_url"].startswith("https://")
    assert data["summary"]
    assert data["audience"] == "制造业会员企业"
    assert data["key_conditions"] == ["年营收 5000 万元以上", "需提供营业执照副本"]
    assert data["deadline"] == "2026-12-20"
    assert [tag["name"] for tag in data["tags"]] == ["政策补贴"]
    assert [match["member_id"] for match in data["matches"]] == ["m-1001"]
    assert data["summary_version"] == 1
    assert data["permissions"]["can_review"] is True


def test_review_check_items_carry_the_source_sentence(client, db):
    item = make_item(db)
    checks = add_check_items(db, item)

    data = review(client, item)

    assert len(checks) == len(data["check_items"]) == 7
    fields = [check["field"] for check in data["check_items"]]
    assert fields == [
        "institution",
        "published_on",
        "audience",
        "deadline",
        "source_url",
        "key_condition_1",
        "key_condition_2",
    ]
    for check in data["check_items"]:
        assert check["result"] == "pending"
        assert check["source_sentence"]
        assert check["extracted_value"]
    by_field = {check["field"]: check for check in data["check_items"]}
    assert "长三角智能制造协会" in by_field["institution"]["source_sentence"]
    assert "12 月 20 日" in by_field["deadline"]["source_sentence"]


def test_review_exposes_the_current_lock_holder(client, db):
    item = make_item(db)
    add_check_items(db, item)

    claimed = client.post("/api/intel/items/%s/claim" % item.id, headers=headers("emp-a"))
    assert claimed.status_code == 200, claimed.text

    mine = review(client, item, headers("emp-a"))
    assert mine["lock"]["holder_agent_id"] == "emp-a"
    assert mine["lock"]["is_mine"] is True
    assert mine["lock"]["remaining_seconds"] > 1700

    other = review(client, item, headers("emp-b"))
    assert other["lock"]["holder_agent_id"] == "emp-a"
    assert other["lock"]["is_mine"] is False
