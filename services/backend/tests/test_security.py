import hashlib
import hmac
import json
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from catalog_ai.config import settings
from catalog_ai.db import now
from catalog_ai.security import pkce, verify_bridge


def test_pkce_rfc7636_vector():
    assert (
        pkce("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
        == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )


def test_bridge_rejects_bad_signature_before_database():
    with patch.object(settings(), "bridge_secret", "s" * 32):
        with pytest.raises(HTTPException) as error:
            verify_bridge(b"{}", "invalid")
    assert error.value.status_code == 401


@pytest.mark.parametrize("timestamp,audience", [(0, "catalog-ai"), (None, "other")])
def test_bridge_rejects_expiry_and_wrong_audience(timestamp, audience):
    secret = "s" * 32
    body = json.dumps(
        {"timestamp": now().timestamp() if timestamp is None else timestamp, "audience": audience}
    ).encode()
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    with patch.object(settings(), "bridge_secret", secret):
        with pytest.raises(HTTPException):
            verify_bridge(body, signature)
