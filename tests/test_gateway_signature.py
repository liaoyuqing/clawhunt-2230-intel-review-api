import time

import pytest

from app.config import reset_settings
from app.security import gateway_signature_payload, sign_gateway_identity
from tests.support import headers, make_item

SECRET = "gateway-test-secret"


@pytest.fixture
def gateway_secret(monkeypatch):
    monkeypatch.setenv("GATEWAY_SHARED_SECRET", SECRET)
    reset_settings()
    yield SECRET
    monkeypatch.delenv("GATEWAY_SHARED_SECRET", raising=False)
    reset_settings()


def signed_headers(base: dict, *, secret: str = SECRET, timestamp=None, signature=None) -> dict:
    stamp = int(time.time()) if timestamp is None else int(timestamp)
    payload = gateway_signature_payload(
        base["X-Agent-Id"],
        base["X-Org-Id"],
        base["X-Role"],
        base["X-Display-Name"],
        stamp,
    )
    out = dict(base)
    out["X-Gateway-Timestamp"] = str(stamp)
    out["X-Gateway-Signature"] = signature if signature is not None else sign_gateway_identity(secret, payload)
    return out


def test_valid_gateway_signature_is_accepted(client, db, gateway_secret):
    item = make_item(db)

    response = client.get("/api/intel/items/%s/review" % item.id, headers=signed_headers(headers()))

    assert response.status_code == 200, response.text
    assert response.json()["permissions"] == {"role": "member_manager", "can_review": True}


def test_wrong_gateway_signature_is_rejected(client, db, gateway_secret):
    item = make_item(db)

    response = client.get(
        "/api/intel/items/%s/review" % item.id,
        headers=signed_headers(headers(), signature="0" * 64),
    )

    assert response.status_code == 401, response.text
    assert response.json()["code"] == "invalid_signature"


def test_missing_gateway_signature_is_rejected(client, db, gateway_secret):
    item = make_item(db)

    response = client.get("/api/intel/items/%s/review" % item.id, headers=headers())

    assert response.status_code == 401, response.text
    body = response.json()
    assert body["code"] == "invalid_signature"
    assert "X-Gateway-Signature" in body["message"]


def test_expired_gateway_timestamp_is_rejected(client, db, gateway_secret):
    item = make_item(db)

    response = client.get(
        "/api/intel/items/%s/review" % item.id,
        headers=signed_headers(headers(), timestamp=int(time.time()) - 3600),
    )

    assert response.status_code == 401, response.text
    assert response.json()["code"] == "invalid_signature"
