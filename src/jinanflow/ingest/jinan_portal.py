"""Jinan open-data portal (data.jinan.gov.cn): import of 库表/文件 exports and the signed API client.

Used for Tier A GPS (T05), air quality (T07), facilities (T08) and Tier B orders if approved.
Implementation: T05/T07. The request signing below follows the portal's API documentation.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
import uuid

GATEWAY = "http://data.jinan.gov.cn/gateway/api/1/"
RIDE_HAILING_ORDERS_ENDPOINT = GATEWAY + "wycfycx"  # GET, params PAGE / PAGENUM


def signed_headers(
    client_id: str,
    secret: str,
    *,
    timestamp_ms: int | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    """Headers for gateway API calls.

    X-Signature = Base64(HmacSHA256(key=secret, message=X-Client-Id + X-Timestamp + X-Nonce)).
    The timestamp is in milliseconds and stays valid for 10 minutes.
    """
    timestamp = str(int(time.time() * 1000) if timestamp_ms is None else timestamp_ms)
    nonce = nonce or uuid.uuid4().hex
    message = f"{client_id}{timestamp}{nonce}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).digest()
    return {
        "X-Client-Id": client_id,
        "X-Timestamp": timestamp,
        "X-Nonce": nonce,
        "X-Signature": base64.b64encode(digest).decode("ascii"),
    }
