import json
import logging
import time
import uuid

import jwt
import pytest

from app.core import security
from app.core.config import get_settings
from app.core.exceptions import UnauthorizedError
from app.core.logging import JsonFormatter, redact, request_id_var


def test_password_hashing_is_argon2id_and_verifies():
    h = security.hash_password("Correct-Horse-9")
    assert h.startswith("$argon2id$")
    assert security.verify_password("Correct-Horse-9", h)
    assert not security.verify_password("wrong", h)
    assert not security.verify_password("anything", None)  # unknown account path


def test_password_strength_rules():
    assert security.validate_password_strength("Short1")
    assert security.validate_password_strength("alllowercase123")
    assert not security.validate_password_strength("Correct-Horse-9")


def test_access_token_roundtrip_and_type_confusion():
    uid = uuid.uuid4()
    access, _ = security.create_access_token(uid, 3)
    claims = security.decode_token(access, security.ACCESS)
    assert claims.sub == uid and claims.token_version == 3
    with pytest.raises(UnauthorizedError):
        security.decode_token(access, security.REFRESH)  # access token cannot be used as refresh
    refresh, *_ = security.create_refresh_token(uid, uuid.uuid4())
    with pytest.raises(UnauthorizedError):
        security.decode_token(refresh, security.ACCESS)


def test_expired_and_tampered_tokens_rejected():
    s = get_settings()
    expired = jwt.encode({"sub": str(uuid.uuid4()), "type": "access", "jti": "x", "exp": int(time.time()) - 10}, s.jwt_secret_key, s.jwt_algorithm)
    with pytest.raises(UnauthorizedError) as e:
        security.decode_token(expired, security.ACCESS)
    assert e.value.code == "TOKEN_EXPIRED"
    wrong_key = jwt.encode({"sub": str(uuid.uuid4()), "type": "access", "jti": "x", "exp": int(time.time()) + 60}, "another-secret-key-another-secret", s.jwt_algorithm)
    with pytest.raises(UnauthorizedError):
        security.decode_token(wrong_key, security.ACCESS)
    none_alg = jwt.encode({"sub": str(uuid.uuid4()), "type": "access", "jti": "x"}, None, algorithm="none")
    with pytest.raises(UnauthorizedError):
        security.decode_token(none_alg, security.ACCESS)


def test_redaction_of_secrets():
    jwt_like = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop"
    assert jwt_like not in redact(f"token {jwt_like} sent")
    assert "hunter2" not in redact("login password=hunter2 failed")
    assert "Bearer abc" not in redact("Authorization: Bearer abc.def.ghi")
    assert "person@example.com" not in redact("user person@example.com logged in")


def test_json_log_format_has_required_fields():
    rec = logging.LogRecord("app.test", logging.WARNING, "f", 1, "hello %s", ("world",), None)
    rec.status = 418
    token = request_id_var.set("req-12345678")
    try:
        data = json.loads(JsonFormatter("Tamil Marabu API", "testing").format(rec))
    finally:
        request_id_var.reset(token)
    assert {"timestamp", "level", "environment", "app", "module", "message", "request_id"} <= data.keys()
    assert data["request_id"] == "req-12345678" and data["status"] == 418 and data["level"] == "WARNING"


def test_json_log_keeps_tamil_text_unescaped():
    rec = logging.LogRecord("app", logging.INFO, "f", 1, "தமிழ்", (), None)
    assert "தமிழ்" in JsonFormatter("a", "e").format(rec)
