"""initial schema

Revision ID: 0001
Revises: 
Create Date: 2026-12-07 13:05:25.251380

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0001'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('timezone', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('uq_users_email_lower', 'users', [sa.literal_column('lower(email)')], unique=True)
    op.create_table('auth_sessions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.String(length=128), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token_hash')
    )
    op.create_index(op.f('ix_auth_sessions_user_id'), 'auth_sessions', ['user_id'], unique=False)
    op.create_table('exercises',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('muscle_group', sa.String(length=50), nullable=True),
    sa.Column('equipment', sa.String(length=50), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('uq_exercises_shared_name', 'exercises', [sa.literal_column('lower(name)')], unique=True, postgresql_where=sa.text('user_id IS NULL'))
    op.create_index('uq_exercises_user_name', 'exercises', ['user_id', sa.literal_column('lower(name)')], unique=True, postgresql_where=sa.text('user_id IS NOT NULL'))
    op.create_table('programmes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('status', sa.String(length=20), server_default='draft', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('draft', 'active', 'archived')", name='ck_programmes_status'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_programmes_user_id'), 'programmes', ['user_id'], unique=False)
    op.create_index('uq_programmes_one_active_per_user', 'programmes', ['user_id'], unique=True, postgresql_where=sa.text("status = 'active'"))
    op.create_table('programme_days',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('programme_id', sa.Integer(), nullable=False),
    sa.Column('day_of_week', sa.SmallInteger(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.CheckConstraint('day_of_week BETWEEN 0 AND 6', name='ck_programme_days_day_of_week'),
    sa.ForeignKeyConstraint(['programme_id'], ['programmes.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('programme_id', 'day_of_week', name='uq_programme_days_programme_weekday')
    )
    op.create_table('programme_exercises',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('programme_day_id', sa.Integer(), nullable=False),
    sa.Column('exercise_id', sa.Integer(), nullable=False),
    sa.Column('target_sets', sa.SmallInteger(), nullable=False),
    sa.Column('target_reps', sa.SmallInteger(), nullable=False),
    sa.Column('target_weight', sa.Numeric(precision=7, scale=2), nullable=True),
    sa.Column('rest_seconds', sa.Integer(), nullable=True),
    sa.Column('position', sa.SmallInteger(), nullable=False),
    sa.CheckConstraint('position >= 0', name='ck_programme_exercises_position'),
    sa.CheckConstraint('rest_seconds IS NULL OR rest_seconds >= 0', name='ck_programme_exercises_rest'),
    sa.CheckConstraint('target_reps > 0', name='ck_programme_exercises_reps'),
    sa.CheckConstraint('target_sets > 0', name='ck_programme_exercises_sets'),
    sa.CheckConstraint('target_weight IS NULL OR target_weight >= 0', name='ck_programme_exercises_weight'),
    sa.ForeignKeyConstraint(['exercise_id'], ['exercises.id'], ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['programme_day_id'], ['programme_days.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_programme_exercises_day_position', 'programme_exercises', ['programme_day_id', 'position'], unique=False)
    op.create_index(op.f('ix_programme_exercises_exercise_id'), 'programme_exercises', ['exercise_id'], unique=False)
    op.create_table('workout_sessions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('programme_id', sa.Integer(), nullable=True),
    sa.Column('programme_day_id', sa.Integer(), nullable=True),
    sa.Column('scheduled_date', sa.Date(), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('status', sa.String(length=20), server_default='in_progress', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status <> 'completed' OR completed_at IS NOT NULL", name='ck_workout_sessions_completed_at'),
    sa.CheckConstraint("status IN ('in_progress', 'completed', 'abandoned')", name='ck_workout_sessions_status'),
    sa.CheckConstraint('completed_at IS NULL OR completed_at >= started_at', name='ck_workout_sessions_time_order'),
    sa.ForeignKeyConstraint(['programme_day_id'], ['programme_days.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['programme_id'], ['programmes.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_workout_sessions_user_scheduled', 'workout_sessions', ['user_id', 'scheduled_date'], unique=False)
    op.create_table('workout_session_exercises',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('workout_session_id', sa.Integer(), nullable=False),
    sa.Column('exercise_id', sa.Integer(), nullable=True),
    sa.Column('name_snapshot', sa.String(length=100), nullable=False),
    sa.Column('position', sa.SmallInteger(), nullable=False),
    sa.CheckConstraint('position >= 0', name='ck_workout_session_exercises_position'),
    sa.ForeignKeyConstraint(['exercise_id'], ['exercises.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['workout_session_id'], ['workout_sessions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_workout_session_exercises_exercise_id'), 'workout_session_exercises', ['exercise_id'], unique=False)
    op.create_index('ix_workout_session_exercises_session_position', 'workout_session_exercises', ['workout_session_id', 'position'], unique=False)
    op.create_table('workout_sets',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('workout_session_exercise_id', sa.Integer(), nullable=False),
    sa.Column('set_number', sa.SmallInteger(), nullable=False),
    sa.Column('reps', sa.SmallInteger(), nullable=True),
    sa.Column('weight', sa.Numeric(precision=7, scale=2), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint('reps IS NULL OR reps >= 0', name='ck_workout_sets_reps'),
    sa.CheckConstraint('set_number > 0', name='ck_workout_sets_set_number'),
    sa.CheckConstraint('weight IS NULL OR weight >= 0', name='ck_workout_sets_weight'),
    sa.ForeignKeyConstraint(['workout_session_exercise_id'], ['workout_session_exercises.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('workout_session_exercise_id', 'set_number', name='uq_workout_sets_exercise_number')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('workout_sets')
    op.drop_index('ix_workout_session_exercises_session_position', table_name='workout_session_exercises')
    op.drop_index(op.f('ix_workout_session_exercises_exercise_id'), table_name='workout_session_exercises')
    op.drop_table('workout_session_exercises')
    op.drop_index('ix_workout_sessions_user_scheduled', table_name='workout_sessions')
    op.drop_table('workout_sessions')
    op.drop_index(op.f('ix_programme_exercises_exercise_id'), table_name='programme_exercises')
    op.drop_index('ix_programme_exercises_day_position', table_name='programme_exercises')
    op.drop_table('programme_exercises')
    op.drop_table('programme_days')
    op.drop_index('uq_programmes_one_active_per_user', table_name='programmes', postgresql_where=sa.text("status = 'active'"))
    op.drop_index(op.f('ix_programmes_user_id'), table_name='programmes')
    op.drop_table('programmes')
    op.drop_index('uq_exercises_user_name', table_name='exercises', postgresql_where=sa.text('user_id IS NOT NULL'))
    op.drop_index('uq_exercises_shared_name', table_name='exercises', postgresql_where=sa.text('user_id IS NULL'))
    op.drop_table('exercises')
    op.drop_index(op.f('ix_auth_sessions_user_id'), table_name='auth_sessions')
    op.drop_table('auth_sessions')
    op.drop_index('uq_users_email_lower', table_name='users')
    op.drop_table('users')
