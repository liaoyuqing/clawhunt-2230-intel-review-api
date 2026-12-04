import threading

import pytest
from freezegun import freeze_time
from sqlalchemy.orm import sessionmaker

from app.clock import db_now
from app.errors import AppError
from app.models import IntelItem
from app.security import Principal
from app.services import lock
from tests.support import ORG_A, add_check_items, headers, make_item, review


def _claim(client, item, agent="emp-a"):
    return client.post("/api/intel/items/%s/claim" % item.id, headers=headers(agent))


def test_second_employee_is_rejected_while_the_lock_is_held(client, db):
    item = make_item(db)
    add_check_items(db, item)

    first = _claim(client, item, "emp-a")
    assert first.status_code == 200, first.text
    assert first.json()["holder"]["agent_id"] == "emp-a"

    second = _claim(client, item, "emp-b")

    assert second.status_code == 409, second.text
    body = second.json()
    assert body["code"] == "lock_held"
    assert body["holder"]["agent_id"] == "emp-a"
    assert body["expires_at"]


def test_lock_expires_after_thirty_minutes_and_is_reclaimable(client, db):
    item = make_item(db)
    add_check_items(db, item)

    with freeze_time("2026-12-04 10:00:00") as frozen:
        first = _claim(client, item, "emp-a")
        assert first.status_code == 200
        assert first.json()["expires_at"] == "2026-12-04T10:30:00Z"

        blocked = _claim(client, item, "emp-b")
        assert blocked.status_code == 409

        frozen.move_to("2026-12-04 10:31:00")
        taken = _claim(client, item, "emp-b")

    assert taken.status_code == 200, taken.text
    assert taken.json()["holder"]["agent_id"] == "emp-b"


def test_previous_holder_cannot_write_after_the_lease_expires(client, db):
    item = make_item(db)
    checks = add_check_items(db, item)

    with freeze_time("2026-12-04 10:00:00") as frozen:
        assert _claim(client, item, "emp-a").status_code == 200
        frozen.move_to("2026-12-04 10:31:00")
        response = client.patch(
            "/api/intel/check-items/%s" % checks[0].id,
            json={"result": "ok"},
            headers=headers("emp-a"),
        )

    assert response.status_code == 409
    assert response.json()["code"] == "lock_expired"


def test_same_employee_reclaim_renews_the_lease(client, db):
    item = make_item(db)
    add_check_items(db, item)

    with freeze_time("2026-12-04 10:00:00") as frozen:
        assert _claim(client, item, "emp-a").status_code == 200
        frozen.move_to("2026-12-04 10:20:00")
        renewed = _claim(client, item, "emp-a")

    assert renewed.status_code == 200
    assert renewed.json()["renewed"] is True
    assert renewed.json()["expires_at"] == "2026-12-04T10:50:00Z"


def test_non_reviewer_role_cannot_claim(client, db):
    item = make_item(db)
    add_check_items(db, item)

    response = client.post(
        "/api/intel/items/%s/claim" % item.id,
        headers=headers("emp-x", role="viewer"),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "forbidden_role"


def test_claim_of_another_org_item_is_404(client, db):
    from tests.support import ORG_B

    item = make_item(db)
    add_check_items(db, item)

    response = client.post(
        "/api/intel/items/%s/claim" % item.id,
        headers=headers("emp-z", org=ORG_B),
    )

    assert response.status_code == 404


def test_two_workers_cannot_both_win_the_same_claim(engine, db, is_postgres):
    if not is_postgres:
        pytest.skip("concurrent row level locking is asserted on PostgreSQL")
    item = make_item(db)
    barrier = threading.Barrier(2)
    outcomes: list[str] = []
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)

    def worker(agent: str) -> None:
        session = factory()
        try:
            row = session.get(IntelItem, item.id)
            principal = Principal(agent_id=agent, org_id=ORG_A, role="member_manager", display_name=agent)
            barrier.wait(timeout=10)
            try:
                lock.claim(session, row, principal, db_now(), 1800)
                outcomes.append("won:" + agent)
            except AppError as exc:
                outcomes.append("lost:" + agent + ":" + exc.code)
        finally:
            session.close()

    threads = [threading.Thread(target=worker, args=(agent,)) for agent in ("emp-a", "emp-b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert len(outcomes) == 2
    assert len([value for value in outcomes if value.startswith("won:")]) == 1
    assert sorted(value.split(":")[2] for value in outcomes if value.startswith("lost:")) == ["lock_held"]
