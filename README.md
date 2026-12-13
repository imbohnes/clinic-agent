
# AI Clinic Management Agent

A Python backend foundation for an AI-powered clinic management assistant.

The project currently focuses on secure clinic appointment management, patient authentication, scheduling, and database-level booking consistency. It is designed as the foundation for future AI agent capabilities.

## Features

- Patient authentication using JWT.
- Browse available appointment slots.
- Book appointments.
- Retrieve a patient's appointment history.
- Cancel appointments.
- Reschedule appointments.
- Patient ownership validation to prevent unauthorized access.
- Transaction-based appointment booking.
- PostgreSQL exclusion constraint to prevent overlapping active appointments for the same doctor.
- Database schema management with Alembic.
- Automated tests with Pytest.

## Tech Stack

- **Language:** Python
- **API:** FastAPI
- **Database:** PostgreSQL
- **ORM:** SQLAlchemy
- **Migrations:** Alembic
- **Validation:** Pydantic
- **Authentication:** JWT
- **Testing:** Pytest
- **Containerization:** Docker Compose

## Project Structure

```text
ai-clinic-agent/
├── alembic/
│   └── versions/
├── app/
│   ├── api/
│   │   └── routes/
│   ├── core/
│   ├── db/
│   ├── models/
│   ├── schemas/
│   └── services/
├── scripts/
├── tests/
├── .env.example
├── alembic.ini
├── compose.yaml
├── pyproject.toml
├── pytest.ini
└── requirements.txt
# clinic-agent
# clinic-agent
