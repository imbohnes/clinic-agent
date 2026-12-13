from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.patient_auth import get_current_patient_id
from app.db.session import get_db
from app.schemas.appointments import (
    AppointmentCreate,
    AppointmentList,
    AppointmentRead,
    AppointmentReschedule,
    AvailableSlot,
    AvailableSlotList,
)
from app.services import appointments as appointment_service
from app.services.appointments import AppointmentError


router = APIRouter(prefix="/appointments", tags=["Appointments"])


def _raise_http_error(exc: AppointmentError) -> None:
    raise HTTPException(
        status_code=exc.http_status,
        detail=exc.detail,
    ) from exc


@router.get("/slots", response_model=AvailableSlotList)
def available_slots(
    doctor_id: UUID,
    service_id: UUID,
    clinic_date: date = Query(description="Date in the clinic's local timezone"),
    db: Session = Depends(get_db),
    _patient_id: UUID = Depends(get_current_patient_id),
) -> AvailableSlotList:
    try:
        slots = appointment_service.search_available_slots(
            db,
            doctor_id=doctor_id,
            service_id=service_id,
            clinic_date=clinic_date,
        )
    except AppointmentError as exc:
        _raise_http_error(exc)

    from app.core.config import get_settings

    return AvailableSlotList(
        clinic_date=clinic_date,
        timezone=get_settings().clinic_timezone,
        items=[
            AvailableSlot(starts_at=start, ends_at=end)
            for start, end in slots
        ],
    )


@router.post(
    "",
    response_model=AppointmentRead,
    status_code=status.HTTP_201_CREATED,
)
def book_appointment(
    payload: AppointmentCreate,
    db: Session = Depends(get_db),
    patient_id: UUID = Depends(get_current_patient_id),
) -> dict:
    try:
        appointment = appointment_service.create_appointment(
            db,
            patient_id=patient_id,
            doctor_id=payload.doctor_id,
            service_id=payload.service_id,
            starts_at=payload.starts_at,
        )
    except AppointmentError as exc:
        _raise_http_error(exc)

    return appointment_service.appointment_as_utc_dict(appointment)


@router.get("/me", response_model=AppointmentList)
def list_my_appointments(
    db: Session = Depends(get_db),
    patient_id: UUID = Depends(get_current_patient_id),
) -> AppointmentList:
    appointments = appointment_service.get_patient_appointments(
        db,
        patient_id=patient_id,
    )
    return AppointmentList(
        items=[
            AppointmentRead.model_validate(
                appointment_service.appointment_as_utc_dict(appointment)
            )
            for appointment in appointments
        ]
    )


@router.post("/{appointment_id}/cancel", response_model=AppointmentRead)
def cancel_my_appointment(
    appointment_id: UUID,
    db: Session = Depends(get_db),
    patient_id: UUID = Depends(get_current_patient_id),
) -> dict:
    try:
        appointment = appointment_service.cancel_appointment(
            db,
            patient_id=patient_id,
            appointment_id=appointment_id,
        )
    except AppointmentError as exc:
        _raise_http_error(exc)

    return appointment_service.appointment_as_utc_dict(appointment)


@router.post("/{appointment_id}/reschedule", response_model=AppointmentRead)
def reschedule_my_appointment(
    appointment_id: UUID,
    payload: AppointmentReschedule,
    db: Session = Depends(get_db),
    patient_id: UUID = Depends(get_current_patient_id),
) -> dict:
    try:
        appointment = appointment_service.reschedule_appointment(
            db,
            patient_id=patient_id,
            appointment_id=appointment_id,
            starts_at=payload.starts_at,
        )
    except AppointmentError as exc:
        _raise_http_error(exc)

    return appointment_service.appointment_as_utc_dict(appointment)
