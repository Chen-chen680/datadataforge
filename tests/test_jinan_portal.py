import base64
import hashlib
import hmac

from jinanflow.ingest.jinan_portal import signed_headers


def test_signature_follows_portal_spec():
    headers = signed_headers("cid", "secret", timestamp_ms=1700000000000, nonce="abc")
    expected = base64.b64encode(
        hmac.new(b"secret", b"cid1700000000000abc", hashlib.sha256).digest()
    ).decode()
    assert headers == {
        "X-Client-Id": "cid",
        "X-Timestamp": "1700000000000",
        "X-Nonce": "abc",
        "X-Signature": expected,
    }


def test_defaults_generate_fresh_timestamp_and_nonce():
    a = signed_headers("cid", "secret")
    b = signed_headers("cid", "secret")
    assert a["X-Nonce"] != b["X-Nonce"]
    assert len(a["X-Timestamp"]) == 13  # milliseconds
