"""prevent overlapping active appointments

Revision ID: 5d2cb2f16e01
Revises: c428f795847e
Create Date: 2026-12-13 22:00:16.943025

"""

from typing import Sequence, Union

from alembic import op


revision: str = "5d2cb2f16e01"
down_revision: Union[str, None] = "c428f795847e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE appointments
        ADD CONSTRAINT ex_appointments_no_active_overlap
        EXCLUDE USING gist (
            doctor_id WITH =,
            tstzrange(starts_at, ends_at, '[)') WITH &&
        )
        WHERE (status IN ('pending', 'confirmed'));
    """)


def downgrade() -> None:
    op.drop_constraint(
        "ex_appointments_no_active_overlap",
        "appointments",
        type_="exclude",
    )