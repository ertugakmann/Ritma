"""workout streaks: planned-session flag and schedule history

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-10 12:00:00.000000

Adds what planned-workout streaks need on top of 0002:
- workout_sessions.is_planned: the session was started from a programme day. Existing rows are
  set from programme_day_id (sessions whose link was already removed cannot be recovered).
- schedule_history: the planned weekdays from a local date on. Each user with an active programme
  gets one row effective from the migration day; earlier schedules are unknown, so streaks are
  tracked from then on.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('workout_sessions',
                  sa.Column('is_planned', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.execute("UPDATE workout_sessions SET is_planned = true WHERE programme_day_id IS NOT NULL")

    op.create_table('schedule_history',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('effective_from', sa.Date(), nullable=False),
    sa.Column('weekdays', postgresql.ARRAY(sa.SmallInteger()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('weekdays <@ ARRAY[0,1,2,3,4,5,6]::smallint[]', name='ck_schedule_history_weekdays'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'effective_from', name='uq_schedule_history_user_effective')
    )
    op.execute("""
        INSERT INTO schedule_history (user_id, effective_from, weekdays)
        SELECT p.user_id, (now() AT TIME ZONE u.timezone)::date,
               COALESCE(array_agg(d.day_of_week ORDER BY d.day_of_week) FILTER (WHERE d.id IS NOT NULL),
                        ARRAY[]::smallint[])
        FROM programmes p
        JOIN users u ON u.id = p.user_id
        LEFT JOIN programme_days d ON d.programme_id = p.id
        WHERE p.status = 'active'
        GROUP BY p.user_id, u.timezone
    """)


def downgrade() -> None:
    op.drop_table('schedule_history')
    op.drop_column('workout_sessions', 'is_planned')
