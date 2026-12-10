"""workout session tracking: one active session, title and target snapshots, completion

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09 15:00:00.000000

Adds what the Workout Session API needs on top of 0001:
- workout_sessions.title: snapshot of the programme day's name (NULL for a manual session);
- workout_session_exercises.completed (false by default) and planned target snapshots;
- a partial unique index allowing at most one in_progress session per user;
- an index for history ordered by started_at DESC, id DESC.
Existing rows migrate as: title NULL, completed false, targets NULL.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('workout_sessions', sa.Column('title', sa.String(length=100), nullable=True))

    op.add_column('workout_session_exercises',
                  sa.Column('completed', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('workout_session_exercises', sa.Column('target_sets', sa.SmallInteger(), nullable=True))
    op.add_column('workout_session_exercises', sa.Column('target_reps', sa.SmallInteger(), nullable=True))
    op.add_column('workout_session_exercises',
                  sa.Column('target_weight', sa.Numeric(precision=7, scale=2), nullable=True))
    op.create_check_constraint('ck_workout_session_exercises_target_sets', 'workout_session_exercises',
                               'target_sets IS NULL OR target_sets > 0')
    op.create_check_constraint('ck_workout_session_exercises_target_reps', 'workout_session_exercises',
                               'target_reps IS NULL OR target_reps > 0')
    op.create_check_constraint('ck_workout_session_exercises_target_weight', 'workout_session_exercises',
                               'target_weight IS NULL OR target_weight >= 0')

    op.create_index('uq_workout_sessions_one_active_per_user', 'workout_sessions', ['user_id'], unique=True,
                    postgresql_where=sa.text("status = 'in_progress'"))
    op.create_index('ix_workout_sessions_user_started_id', 'workout_sessions',
                    ['user_id', sa.text('started_at DESC'), sa.text('id DESC')], unique=False)


def downgrade() -> None:
    op.drop_index('ix_workout_sessions_user_started_id', table_name='workout_sessions')
    op.drop_index('uq_workout_sessions_one_active_per_user', table_name='workout_sessions',
                  postgresql_where=sa.text("status = 'in_progress'"))

    op.drop_constraint('ck_workout_session_exercises_target_weight', 'workout_session_exercises', type_='check')
    op.drop_constraint('ck_workout_session_exercises_target_reps', 'workout_session_exercises', type_='check')
    op.drop_constraint('ck_workout_session_exercises_target_sets', 'workout_session_exercises', type_='check')
    op.drop_column('workout_session_exercises', 'target_weight')
    op.drop_column('workout_session_exercises', 'target_reps')
    op.drop_column('workout_session_exercises', 'target_sets')
    op.drop_column('workout_session_exercises', 'completed')

    op.drop_column('workout_sessions', 'title')
