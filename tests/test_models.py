import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 — register all tables
from app.db.base import Base
from app.models import Service
from collections.abc import Generator

@pytest.fixture
def session() -> Generator[Session]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)

    db = Session(engine)
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_model_metadata_creates_all_phase_one_tables(session: Session) -> None:
    expected_tables = {
        "patients",
        "doctors",
        "services",
        "doctor_schedules",
        "appointments",
        "conversations",
        "messages",
        "knowledge_documents",
        "notifications",
        "admin_users",
    }

    assert expected_tables.issubset(Base.metadata.tables)


def test_service_rejects_nonpositive_duration(session: Session) -> None:
    session.add(
        Service(
            name="Invalid test service",
            duration_minutes=0,
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()

    session.rollback()
