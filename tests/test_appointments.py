from collections.abc import Generator
from datetime import date, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 — register all tables
from app.core.config import get_settings
from app.core.patient_auth import create_patient_token
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Doctor, DoctorSchedule, Patient, Service


@pytest.fixture
def clinic_client() -> Generator[dict, None, None]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    testing_session_local = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )

    Base.metadata.create_all(bind=engine)

    with testing_session_local() as db:
        patient = Patient(full_name="بیمار آزمایشی", phone="test-1001")
        other_patient = Patient(full_name="بیمار دیگر", phone="test-1002")
        doctor = Doctor(full_name="پزشک آزمایشی", specialty="پوست")
        service = Service(name="ویزیت آزمایشی", duration_minutes=30)
        db.add_all([patient, other_patient, doctor, service])
        db.flush()

        clinic_tz = ZoneInfo(get_settings().clinic_timezone)
        clinic_date = datetime.now(clinic_tz).date() + timedelta(days=14)

        schedule = DoctorSchedule(
            doctor_id=doctor.id,
            weekday=clinic_date.weekday(),
            start_time=time(9, 0),
            end_time=time(12, 0),
            slot_duration_minutes=30,)

        db.add(schedule)
        db.commit()

        values = {
            "patient_id": patient.id,
            "doctor_id": doctor.id,
            "service_id": service.id,
            "clinic_date": clinic_date,
            "patient_token": create_patient_token(patient.id),
            "other_token": create_patient_token(other_patient.id),
            "timezone": get_settings().clinic_timezone,
            "schedule_id": schedule.id,  
            "session_local": testing_session_local,
        }

    def override_get_db():
        db: Session = testing_session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            yield {"client": client, **values}
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _local_start(clinic_date: date, hour: int, timezone_name: str) -> str:
    local_dt = datetime.combine(
        clinic_date,
        time(hour, 0),
        tzinfo=ZoneInfo(timezone_name),
    )
    return local_dt.isoformat()


def test_appointment_routes_require_authentication(clinic_client: dict) -> None:
    response = clinic_client["client"].get("/appointments/me")

    assert response.status_code == 401


def test_available_slots_and_booking(clinic_client: dict) -> None:
    client = clinic_client["client"]
    headers = _headers(clinic_client["patient_token"])

    slots_response = client.get(
        "/appointments/slots",
        params={
            "doctor_id": str(clinic_client["doctor_id"]),
            "service_id": str(clinic_client["service_id"]),
            "clinic_date": clinic_client["clinic_date"].isoformat(),
        },
        headers=headers,
    )

    assert slots_response.status_code == 200
    slots = slots_response.json()["items"]
    assert slots

    response = client.post(
        "/appointments",
        headers=headers,
        json={
            "doctor_id": str(clinic_client["doctor_id"]),
            "service_id": str(clinic_client["service_id"]),
            "starts_at": slots[0]["starts_at"],
            "confirmation": "CONFIRM",
        },
    )

    assert response.status_code == 201
    assert response.json()["status"] == "confirmed"
    assert response.json()["patient_id"] == str(clinic_client["patient_id"])


def test_nonexistent_patient_in_valid_jwt_gets_controlled_404(
    clinic_client: dict,
) -> None:
    token = create_patient_token(uuid4())

    response = clinic_client["client"].post(
        "/appointments",
        headers=_headers(token),
        json={
            "doctor_id": str(clinic_client["doctor_id"]),
            "service_id": str(clinic_client["service_id"]),
            "starts_at": _local_start(
                clinic_client["clinic_date"],
                9,
                clinic_client["timezone"],
            ),
            "confirmation": "CONFIRM",
        },
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Patient not found"}


def test_double_booking_is_rejected_sequentially(clinic_client: dict) -> None:
    client = clinic_client["client"]
    headers = _headers(clinic_client["patient_token"])
    payload = {
        "doctor_id": str(clinic_client["doctor_id"]),
        "service_id": str(clinic_client["service_id"]),
        "starts_at": _local_start(
            clinic_client["clinic_date"],
            9,
            clinic_client["timezone"],
        ),
        "confirmation": "CONFIRM",
    }

    first = client.post("/appointments", headers=headers, json=payload)
    second = client.post("/appointments", headers=headers, json=payload)

    assert first.status_code == 201
    assert second.status_code == 409


def test_patient_cannot_cancel_another_patients_appointment(
    clinic_client: dict,
) -> None:
    client = clinic_client["client"]
    owner_headers = _headers(clinic_client["patient_token"])

    booking = client.post(
        "/appointments",
        headers=owner_headers,
        json={
            "doctor_id": str(clinic_client["doctor_id"]),
            "service_id": str(clinic_client["service_id"]),
            "starts_at": _local_start(
                clinic_client["clinic_date"],
                9,
                clinic_client["timezone"],
            ),
            "confirmation": "CONFIRM",
        },
    )
    assert booking.status_code == 201

    response = client.post(
        f"/appointments/{booking.json()['id']}/cancel",
        headers=_headers(clinic_client["other_token"]),
    )

    assert response.status_code == 404


def test_cancelled_slot_can_be_booked_again(clinic_client: dict) -> None:
    client = clinic_client["client"]
    headers = _headers(clinic_client["patient_token"])
    payload = {
        "doctor_id": str(clinic_client["doctor_id"]),
        "service_id": str(clinic_client["service_id"]),
        "starts_at": _local_start(
            clinic_client["clinic_date"],
            9,
            clinic_client["timezone"],
        ),
        "confirmation": "CONFIRM",
    }

    booking = client.post("/appointments", headers=headers, json=payload)
    assert booking.status_code == 201

    cancellation = client.post(
        f"/appointments/{booking.json()['id']}/cancel",
        headers=headers,
    )
    assert cancellation.status_code == 200
    assert cancellation.json()["status"] == "cancelled"

    second_booking = client.post("/appointments", headers=headers, json=payload)
    assert second_booking.status_code == 201


def test_reschedule_updates_appointment_time(clinic_client: dict) -> None:
    client = clinic_client["client"]
    headers = _headers(clinic_client["patient_token"])

    booking = client.post(
        "/appointments",
        headers=headers,
        json={
            "doctor_id": str(clinic_client["doctor_id"]),
            "service_id": str(clinic_client["service_id"]),
            "starts_at": _local_start(
                clinic_client["clinic_date"],
                9,
                clinic_client["timezone"],
            ),
            "confirmation": "CONFIRM",
        },
    )
    assert booking.status_code == 201

    response = client.post(
        f"/appointments/{booking.json()['id']}/reschedule",
        headers=headers,
        json={
            "starts_at": _local_start(
                clinic_client["clinic_date"],
                10,
                clinic_client["timezone"],
            ),
            "confirmation": "CONFIRM",
        },
    )

    assert response.status_code == 200
    assert response.json()["starts_at"] != booking.json()["starts_at"]


def test_reschedule_cannot_access_another_patients_appointment(
    clinic_client: dict,
) -> None:
    client = clinic_client["client"]

    booking = client.post(
        "/appointments",
        headers=_headers(clinic_client["patient_token"]),
        json={
            "doctor_id": str(clinic_client["doctor_id"]),
            "service_id": str(clinic_client["service_id"]),
            "starts_at": _local_start(
                clinic_client["clinic_date"],
                9,
                clinic_client["timezone"],
            ),
            "confirmation": "CONFIRM",
        },
    )
    assert booking.status_code == 201

    response = client.post(
        f"/appointments/{booking.json()['id']}/reschedule",
        headers=_headers(clinic_client["other_token"]),
        json={
            "starts_at": _local_start(
                clinic_client["clinic_date"],
                10,
                clinic_client["timezone"],
            ),
            "confirmation": "CONFIRM",
        },
    )

    assert response.status_code == 404


def test_naive_datetime_is_rejected(clinic_client: dict) -> None:
    response = clinic_client["client"].post(
        "/appointments",
        headers=_headers(clinic_client["patient_token"]),
        json={
            "doctor_id": str(clinic_client["doctor_id"]),
            "service_id": str(clinic_client["service_id"]),
            "starts_at": (
                f"{clinic_client['clinic_date'].isoformat()}T09:00:00"
            ),
            "confirmation": "CONFIRM",
        },
    )

    assert response.status_code == 422


def test_confirmation_field_is_required(clinic_client: dict) -> None:
    response = clinic_client["client"].post(
        "/appointments",
        headers=_headers(clinic_client["patient_token"]),
        json={
            "doctor_id": str(clinic_client["doctor_id"]),
            "service_id": str(clinic_client["service_id"]),
            "starts_at": _local_start(
                clinic_client["clinic_date"],
                9,
                clinic_client["timezone"],
            ),
        },
    )

    assert response.status_code == 422


def test_appointment_crossing_midnight_is_rejected(
    clinic_client: dict,
) -> None:
    client = clinic_client["client"]

    # Change only this test's schedule and service duration.
    with clinic_client["session_local"]() as db:
        schedule = db.get(
            DoctorSchedule,
            clinic_client["schedule_id"],
        )
        service = db.get(
            Service,
            clinic_client["service_id"],
        )

        schedule.start_time = time(23, 0)
        schedule.end_time = time(23, 59)
        service.duration_minutes = 60

        db.commit()

    response = client.post(
        "/appointments",
        headers=_headers(clinic_client["patient_token"]),
        json={
            "doctor_id": str(clinic_client["doctor_id"]),
            "service_id": str(clinic_client["service_id"]),
            "starts_at": _local_start(
                clinic_client["clinic_date"],
                23,
                clinic_client["timezone"],
            ).replace("T23:00:00", "T23:30:00"),
            "confirmation": "CONFIRM",
        },
    )

    assert response.status_code == 422
    assert "crossing midnight" in response.json()["detail"].lower()