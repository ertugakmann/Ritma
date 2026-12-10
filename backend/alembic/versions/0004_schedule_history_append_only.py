"""schedule history: several rows per user and date

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10 18:00:00.000000

A later change on the same local date used to overwrite the day's earlier schedule (unique
user_id + effective_from), which could make an already completed planned workout stop counting.
Rows are now appended and applied in id order, so the unique constraint is replaced by a plain
index. Existing rows are untouched. Downgrading keeps only the last row per user and date, so the
old constraint can be restored.
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '0004'
down_revision: Union[str, Sequence[str], None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint('uq_schedule_history_user_effective', 'schedule_history', type_='unique')
    op.create_index('ix_schedule_history_user_effective', 'schedule_history',
                    ['user_id', 'effective_from', 'id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_schedule_history_user_effective', table_name='schedule_history')
    op.execute("""
        DELETE FROM schedule_history a USING schedule_history b
        WHERE a.user_id = b.user_id AND a.effective_from = b.effective_from AND a.id < b.id
    """)
    op.create_unique_constraint('uq_schedule_history_user_effective', 'schedule_history',
                                ['user_id', 'effective_from'])
