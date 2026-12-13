from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Appointment, Doctor, DoctorSchedule, Patient, Service


ACTIVE_APPOINTMENT_STATUSES = ("pending", "confirmed")


class AppointmentError(Exception):
    def __init__(self, detail: str, http_status: int) -> None:
        super().__init__(detail)
        self.detail = detail
        self.http_status = http_status


def _clinic_timezone() -> ZoneInfo:
    try:
        return ZoneInfo(get_settings().clinic_timezone)
    except ZoneInfoNotFoundError as exc:
        raise RuntimeError("Configured clinic timezone is invalid") from exc


def _as_utc(value: datetime) -> datetime:
    """Normalize database datetimes to UTC, including SQLite test values."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _require_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise AppointmentError(
            "Appointment time must include a timezone offset",
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return value.astimezone(timezone.utc)


def _get_patient(db: Session, patient_id: UUID) -> Patient:
    patient = db.get(Patient, patient_id)
    if patient is None:
        raise AppointmentError(
            "Patient not found",
            status.HTTP_404_NOT_FOUND,
        )
    return patient


def _get_doctor(
    db: Session,
    doctor_id: UUID,
    *,
    lock: bool = False,
) -> Doctor:
    statement = select(Doctor).where(Doctor.id == doctor_id)
    if lock:
        statement = statement.with_for_update()

    doctor = db.scalar(statement)
    if doctor is None or not doctor.is_active:
        raise AppointmentError(
            "Doctor not found or inactive",
            status.HTTP_404_NOT_FOUND,
        )
    return doctor


def _get_service(db: Session, service_id: UUID) -> Service:
    service = db.get(Service, service_id)
    if service is None or not service.is_active:
        raise AppointmentError(
            "Service not found or inactive",
            status.HTTP_404_NOT_FOUND,
        )
    return service


def _get_schedule_for_start(
    db: Session,
    *,
    doctor_id: UUID,
    starts_at_utc: datetime,
    duration_minutes: int,
) -> DoctorSchedule:
    """Find a schedule that contains the entire non-overnight appointment."""
    tz = _clinic_timezone()
    local_start = starts_at_utc.astimezone(tz)
    local_end = (
        starts_at_utc + timedelta(minutes=duration_minutes)
    ).astimezone(tz)

    if local_end.date() != local_start.date():
        raise AppointmentError(
            "Appointments crossing midnight are not supported",
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    start_time = local_start.time().replace(tzinfo=None)
    end_time = local_end.time().replace(tzinfo=None)

    schedules = db.scalars(
        select(DoctorSchedule).where(
            DoctorSchedule.doctor_id == doctor_id,
            DoctorSchedule.weekday == local_start.weekday(),
            DoctorSchedule.is_active.is_(True),
        )
    ).all()

    for schedule in schedules:
        if start_time < schedule.start_time:
            continue
        if end_time > schedule.end_time:
            continue

        schedule_start = datetime.combine(local_start.date(), schedule.start_time)
        candidate_start = datetime.combine(local_start.date(), start_time)
        elapsed_seconds = (candidate_start - schedule_start).total_seconds()
        slot_seconds = schedule.slot_duration_minutes * 60

        if elapsed_seconds >= 0 and elapsed_seconds % slot_seconds == 0:
            return schedule

    raise AppointmentError(
        "The requested appointment is outside the doctor's available schedule",
        status.HTTP_409_CONFLICT,
    )


def _has_overlap(
    db: Session,
    *,
    doctor_id: UUID,
    starts_at: datetime,
    ends_at: datetime,
    exclude_appointment_id: UUID | None = None,
) -> bool:
    statement = select(Appointment.id).where(
        Appointment.doctor_id == doctor_id,
        Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
        Appointment.starts_at < ends_at,
        Appointment.ends_at > starts_at,
    )

    if exclude_appointment_id is not None:
        statement = statement.where(Appointment.id != exclude_appointment_id)

    return db.scalar(statement.limit(1)) is not None


def _validate_future_slot(starts_at: datetime) -> datetime:
    starts_at_utc = _require_aware_utc(starts_at)
    if starts_at_utc <= datetime.now(timezone.utc):
        raise AppointmentError(
            "Appointments must be scheduled in the future",
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return starts_at_utc


def _validate_local_candidate(candidate: datetime, tz: ZoneInfo) -> bool:
    """Reject nonexistent local times around timezone offset transitions."""
    round_trip = candidate.astimezone(timezone.utc).astimezone(tz)
    return round_trip.replace(tzinfo=None) == candidate.replace(tzinfo=None)


def search_available_slots(
    db: Session,
    *,
    doctor_id: UUID,
    service_id: UUID,
    clinic_date: date,
) -> list[tuple[datetime, datetime]]:
    """Return available slots as UTC instants.

    This method owns its read transaction. Pass it a fresh Session.
    """
    tz = _clinic_timezone()

    if clinic_date < datetime.now(tz).date():
        raise AppointmentError(
            "Cannot search for slots on a past date",
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    with db.begin():
        doctor = _get_doctor(db, doctor_id)
        service = _get_service(db, service_id)

        schedules = db.scalars(
            select(DoctorSchedule).where(
                DoctorSchedule.doctor_id == doctor.id,
                DoctorSchedule.weekday == clinic_date.weekday(),
                DoctorSchedule.is_active.is_(True),
            )
        ).all()

        day_start = datetime.combine(clinic_date, time.min, tzinfo=tz)
        day_end = datetime.combine(
            clinic_date + timedelta(days=1),
            time.min,
            tzinfo=tz,
        )
        day_start_utc = day_start.astimezone(timezone.utc)
        day_end_utc = day_end.astimezone(timezone.utc)

        appointments = db.scalars(
            select(Appointment).where(
                Appointment.doctor_id == doctor.id,
                Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
                Appointment.starts_at < day_end_utc,
                Appointment.ends_at > day_start_utc,
            )
        ).all()

        occupied = [
            (_as_utc(item.starts_at), _as_utc(item.ends_at))
            for item in appointments
        ]

        duration = timedelta(minutes=service.duration_minutes)
        results: dict[datetime, datetime] = {}

        for schedule in schedules:
            cursor = datetime.combine(
                clinic_date,
                schedule.start_time,
                tzinfo=tz,
            )
            schedule_end = datetime.combine(
                clinic_date,
                schedule.end_time,
                tzinfo=tz,
            )
            step = timedelta(minutes=schedule.slot_duration_minutes)

            while cursor < schedule_end:
                if not _validate_local_candidate(cursor, tz):
                    cursor += step
                    continue

                starts_at_utc = cursor.astimezone(timezone.utc)
                ends_at_utc = starts_at_utc + duration
                local_end = ends_at_utc.astimezone(tz)

                # Overnight appointments are unsupported. Do not offer them.
                if local_end.date() == clinic_date and local_end <= schedule_end:
                    if (
                        starts_at_utc > datetime.now(timezone.utc)
                        and not any(
                            occupied_start < ends_at_utc
                            and occupied_end > starts_at_utc
                            for occupied_start, occupied_end in occupied
                        )
                    ):
                        results[starts_at_utc] = ends_at_utc

                cursor += step

        return sorted(results.items())


def create_appointment(
    db: Session,
    *,
    patient_id: UUID,
    doctor_id: UUID,
    service_id: UUID,
    starts_at: datetime,
) -> Appointment:
    """Create a confirmed appointment within a service-owned transaction.

    Pass a fresh Session with no transaction already in progress. PostgreSQL's
    doctor-row lock serializes booking attempts for the same doctor.
    """
    starts_at_utc = _validate_future_slot(starts_at)

    try:
        with db.begin():
            _get_patient(db, patient_id)

            # On PostgreSQL, this lock serializes booking mutations by doctor.
            doctor = _get_doctor(db, doctor_id, lock=True)
            service = _get_service(db, service_id)

            _get_schedule_for_start(
                db,
                doctor_id=doctor.id,
                starts_at_utc=starts_at_utc,
                duration_minutes=service.duration_minutes,
            )

            ends_at_utc = starts_at_utc + timedelta(
                minutes=service.duration_minutes
            )
            if _has_overlap(
                db,
                doctor_id=doctor.id,
                starts_at=starts_at_utc,
                ends_at=ends_at_utc,
            ):
                raise AppointmentError(
                    "The requested appointment slot is no longer available",
                    status.HTTP_409_CONFLICT,
                )

            appointment = Appointment(
                patient_id=patient_id,
                doctor_id=doctor.id,
                service_id=service.id,
                starts_at=starts_at_utc,
                ends_at=ends_at_utc,
                status="confirmed",
            )
            db.add(appointment)
            db.flush()

        return appointment
    except IntegrityError as exc:
        # The transaction context has rolled back before this handler runs.
        raise AppointmentError(
            "Appointment could not be saved because clinic data changed",
            status.HTTP_409_CONFLICT,
        ) from exc


def get_patient_appointments(
    db: Session,
    *,
    patient_id: UUID,
) -> list[Appointment]:
    """Return only appointments belonging to the authenticated patient."""
    with db.begin():
        return list(
            db.scalars(
                select(Appointment)
                .where(Appointment.patient_id == patient_id)
                .order_by(Appointment.starts_at.desc())
            ).all()
        )


def cancel_appointment(
    db: Session,
    *,
    patient_id: UUID,
    appointment_id: UUID,
) -> Appointment:
    """Cancel an appointment owned by the patient in the JWT."""
    try:
        with db.begin():
            appointment = db.scalar(
                select(Appointment)
                .where(
                    Appointment.id == appointment_id,
                    Appointment.patient_id == patient_id,
                )
                .with_for_update()
            )

            if appointment is None:
                # Do not reveal whether another patient's appointment exists.
                raise AppointmentError(
                    "Appointment not found",
                    status.HTTP_404_NOT_FOUND,
                )

            if appointment.status not in ACTIVE_APPOINTMENT_STATUSES:
                raise AppointmentError(
                    "Only pending or confirmed appointments can be cancelled",
                    status.HTTP_409_CONFLICT,
                )

            appointment.status = "cancelled"
            db.flush()

        return appointment
    except IntegrityError as exc:
        raise AppointmentError(
            "Appointment could not be updated because clinic data changed",
            status.HTTP_409_CONFLICT,
        ) from exc


def reschedule_appointment(
    db: Session,
    *,
    patient_id: UUID,
    appointment_id: UUID,
    starts_at: datetime,
) -> Appointment:
    """Reschedule only the authenticated patient's appointment."""
    starts_at_utc = _validate_future_slot(starts_at)

    try:
        with db.begin():
            appointment = db.scalar(
                select(Appointment)
                .where(
                    Appointment.id == appointment_id,
                    Appointment.patient_id == patient_id,
                )
                .with_for_update()
            )

            if appointment is None:
                raise AppointmentError(
                    "Appointment not found",
                    status.HTTP_404_NOT_FOUND,
                )

            if appointment.status not in ACTIVE_APPOINTMENT_STATUSES:
                raise AppointmentError(
                    "Only pending or confirmed appointments can be rescheduled",
                    status.HTTP_409_CONFLICT,
                )

            # The appointment's doctor does not change. Lock that doctor's row
            # before checking availability, matching booking's lock strategy.
            doctor = _get_doctor(db, appointment.doctor_id, lock=True)
            service = _get_service(db, appointment.service_id)

            _get_schedule_for_start(
                db,
                doctor_id=doctor.id,
                starts_at_utc=starts_at_utc,
                duration_minutes=service.duration_minutes,
            )

            ends_at_utc = starts_at_utc + timedelta(
                minutes=service.duration_minutes
            )
            if _has_overlap(
                db,
                doctor_id=doctor.id,
                starts_at=starts_at_utc,
                ends_at=ends_at_utc,
                exclude_appointment_id=appointment.id,
            ):
                raise AppointmentError(
                    "The requested appointment slot is no longer available",
                    status.HTTP_409_CONFLICT,
                )

            appointment.starts_at = starts_at_utc
            appointment.ends_at = ends_at_utc
            db.flush()

        return appointment
    except IntegrityError as exc:
        raise AppointmentError(
            "Appointment could not be updated because clinic data changed",
            status.HTTP_409_CONFLICT,
        ) from exc


def appointment_as_utc_dict(appointment: Appointment) -> dict:
    """Normalize ORM timestamps for consistent UTC API responses."""
    return {
        "id": appointment.id,
        "patient_id": appointment.patient_id,
        "doctor_id": appointment.doctor_id,
        "service_id": appointment.service_id,
        "starts_at": _as_utc(appointment.starts_at),
        "ends_at": _as_utc(appointment.ends_at),
        "status": appointment.status,
        "patient_note": appointment.patient_note,
        "created_at": _as_utc(appointment.created_at),
        "updated_at": _as_utc(appointment.updated_at),
    }
