from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
import os
from threading import Barrier
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import app.models  # noqa: F401 — register all tables
from app.core.config import get_settings
from app.core.patient_auth import create_patient_token
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.main import app
from app.models import Doctor, DoctorSchedule, Patient, Service


pytestmark = pytest.mark.postgres


@pytest.fixture
def postgres_booking_data():
    if os.getenv("RUN_POSTGRES_INTEGRATION") != "1":
        pytest.skip("Set RUN_POSTGRES_INTEGRATION=1 to run PostgreSQL tests")

    if engine.dialect.name != "postgresql":
        pytest.fail(
            "This test requires PostgreSQL. Set DATABASE_URL to a PostgreSQL "
            "test database before starting pytest."
        )

    database_name = engine.url.database or ""
    if not database_name.endswith("_test"):
        pytest.fail(
            "Refusing to reset a database whose name does not end in '_test'. "
            "Use a disposable database such as clinic_test."
        )

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    try:
        with SessionLocal() as db:
            patient_a = Patient(
                full_name="بیمار آزمایشی یک",
                phone="pg-test-1001",
            )
            patient_b = Patient(
                full_name="بیمار آزمایشی دو",
                phone="pg-test-1002",
            )
            doctor = Doctor(
                full_name="پزشک آزمایشی",
                specialty="پوست",
            )
            service = Service(
                name="ویزیت همزمان آزمایشی",
                duration_minutes=30,
            )
            db.add_all([patient_a, patient_b, doctor, service])
            db.flush()

            tz = ZoneInfo(get_settings().clinic_timezone)
            clinic_date = datetime.now(tz).date() + timedelta(days=14)
            db.add(
                DoctorSchedule(
                    doctor_id=doctor.id,
                    weekday=clinic_date.weekday(),
                    start_time=time(9, 0),
                    end_time=time(12, 0),
                    slot_duration_minutes=30,
                )
            )
            db.commit()

            data = {
                "doctor_id": doctor.id,
                "service_id": service.id,
                "clinic_date": clinic_date,
                "token_a": create_patient_token(patient_a.id),
                "token_b": create_patient_token(patient_b.id),
                "timezone": get_settings().clinic_timezone,
            }

        yield data
    finally:
        Base.metadata.drop_all(bind=engine)


def test_only_one_concurrent_booking_for_overlapping_slot_succeeds(
    postgres_booking_data: dict,
) -> None:
    data = postgres_booking_data
    request_barrier = Barrier(2)

    local_start = datetime.combine(
        data["clinic_date"],
        time(9, 0),
        tzinfo=ZoneInfo(data["timezone"]),
    ).isoformat()

    payload = {
        "doctor_id": str(data["doctor_id"]),
        "service_id": str(data["service_id"]),
        "starts_at": local_start,
        "confirmation": "CONFIRM",
    }

    def submit_booking(token: str) -> int:
        # Each thread owns a distinct TestClient/request and DB session.
        with TestClient(app) as client:
            request_barrier.wait(timeout=10)
            response = client.post(
                "/appointments",
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
            )
            return response.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(submit_booking, data["token_a"]),
            executor.submit(submit_booking, data["token_b"]),
        ]
        statuses = [future.result(timeout=30) for future in futures]

    assert statuses.count(201) == 1
    assert statuses.count(409) == 1
