from uuid import uuid4

from app.core.patient_auth import create_patient_token
from app.db.session import SessionLocal
from app.models import Patient


def main() -> None:
    patient = Patient(
        full_name="بیمار نمونه",
        phone=f"demo-{uuid4().hex[:12]}",
    )

    with SessionLocal() as db:
        db.add(patient)
        db.commit()
        db.refresh(patient)

    token = create_patient_token(patient.id)

    print("Synthetic patient created.")
    print(f"Patient ID: {patient.id}")
    print("Patient bearer token (keep private):")
    print(token)


if __name__ == "__main__":
    main()
