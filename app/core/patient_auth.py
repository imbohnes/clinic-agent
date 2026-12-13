from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError

from app.core.config import get_settings


_bearer_scheme = HTTPBearer(auto_error=False)
_ALGORITHM = "HS256"


def create_patient_token(patient_id: UUID) -> str:
    """Create a signed, time-limited token for a trusted patient identity."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.patient_token_expire_minutes)

    payload = {
        "sub": str(patient_id),
        "token_type": "patient",
        "iat": now,
        "exp": expires_at,
    }

    return jwt.encode(
        payload,
        settings.patient_token_secret,
        algorithm=_ALGORITHM,
    )


def get_current_patient_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> UUID:
    """Validate a patient JWT and return its patient UUID."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Patient bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    settings = get_settings()

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.patient_token_secret,
            algorithms=[_ALGORITHM],
            options={"require": ["sub", "exp", "iat", "token_type"]},
        )

        if payload.get("token_type") != "patient":
            raise InvalidTokenError("Incorrect token type")

        subject = payload.get("sub")
        if not isinstance(subject, str):
            raise InvalidTokenError("Invalid subject")

        return UUID(subject)
    except (InvalidTokenError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired patient token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
