from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.core.config import Settings, validate_security_settings
from app.core.patient_auth import (
    _ALGORITHM,
    create_patient_token,
    get_current_patient_id,
)


def _credentials(token: str) -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def test_patient_token_round_trip() -> None:
    patient_id = uuid4()

    result = get_current_patient_id(
        _credentials(create_patient_token(patient_id))
    )

    assert result == patient_id


@pytest.mark.parametrize(
    "token",
    [
        "not-a-jwt",
        jwt.encode(
            {
                "sub": str(uuid4()),
                "token_type": "patient",
                "iat": datetime.now(timezone.utc) - timedelta(hours=2),
                "exp": datetime.now(timezone.utc) - timedelta(hours=1),
            },
            "local-development-only-change-this-secret",
            algorithm=_ALGORITHM,
        ),
        jwt.encode(
            {
                "sub": str(uuid4()),
                "token_type": "admin",
                "iat": datetime.now(timezone.utc),
                "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
            },
            "local-development-only-change-this-secret",
            algorithm=_ALGORITHM,
        ),
    ],
)
def test_invalid_expired_or_wrong_type_token_is_rejected(token: str) -> None:
    with pytest.raises(HTTPException) as exc_info:
        get_current_patient_id(_credentials(token))

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid or expired patient token"


def test_production_rejects_development_secret() -> None:
    settings = Settings(
        environment="production",
        patient_token_secret="local-development-only-change-this-secret",
    )

    with pytest.raises(RuntimeError, match="development secret"):
        validate_security_settings(settings)


def test_production_rejects_short_secret() -> None:
    settings = Settings(
        environment="production",
        patient_token_secret="short-secret",
    )

    with pytest.raises(RuntimeError, match="32 bytes"):
        validate_security_settings(settings)


def test_production_accepts_long_configured_secret() -> None:
    settings = Settings(
        environment="production",
        patient_token_secret="a-unique-random-secret-of-more-than-32-bytes",
    )

    validate_security_settings(settings)
