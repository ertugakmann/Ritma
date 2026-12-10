from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base



class WorkoutSession(Base):
    """An actual workout. programme_id/programme_day_id are only provenance links:
    they become NULL if the plan is deleted, and nothing else here depends on them."""

    __tablename__ = "workout_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('in_progress', 'completed', 'abandoned')", name="ck_workout_sessions_status"
        ),
        CheckConstraint(
            "status <> 'completed' OR completed_at IS NOT NULL", name="ck_workout_sessions_completed_at"
        ),
        CheckConstraint(
            "completed_at IS NULL OR completed_at >= started_at", name="ck_workout_sessions_time_order"
        ),
        Index("ix_workout_sessions_user_scheduled", "user_id", "scheduled_date"),
        # At most one active session per user, enforced by PostgreSQL itself.
        Index(
            "uq_workout_sessions_one_active_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'in_progress'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    programme_id: Mapped[int | None] = mapped_column(ForeignKey("programmes.id", ondelete="SET NULL"))
    programme_day_id: Mapped[int | None] = mapped_column(
        ForeignKey("programme_days.id", ondelete="SET NULL")
    )
    # Local calendar date in the user's timezone (not a UTC timestamp).
    scheduled_date: Mapped[date | None] = mapped_column(Date)
    # Actual event times: timezone-aware, stored as UTC instants.
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="in_progress", server_default="in_progress")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Snapshot of the programme day's name when the session started; NULL for a manual session.
    title: Mapped[str | None] = mapped_column(String(100))
    # Started from a programme day. Unlike programme_day_id this survives deleting the plan, so
    # streaks can still count the session.
    is_planned: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))

    exercises: Mapped[list["WorkoutSessionExercise"]] = relationship(
        back_populates="workout_session",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="WorkoutSessionExercise.position",
    )


# History is listed newest first: started_at DESC, id DESC (the id breaks equal timestamps).
Index(
    "ix_workout_sessions_user_started_id",
    WorkoutSession.user_id,
    WorkoutSession.started_at.desc(),
    WorkoutSession.id.desc(),
)


class WorkoutSessionExercise(Base):
    __tablename__ = "workout_session_exercises"
    __table_args__ = (
        CheckConstraint("position >= 0", name="ck_workout_session_exercises_position"),
        # Planned targets copied from the programme day, so the plan stays visible after it changes.
        CheckConstraint(
            "target_sets IS NULL OR target_sets > 0", name="ck_workout_session_exercises_target_sets"
        ),
        CheckConstraint(
            "target_reps IS NULL OR target_reps > 0", name="ck_workout_session_exercises_target_reps"
        ),
        CheckConstraint(
            "target_weight IS NULL OR target_weight >= 0", name="ck_workout_session_exercises_target_weight"
        ),
        Index("ix_workout_session_exercises_session_position", "workout_session_id", "position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workout_session_id: Mapped[int] = mapped_column(ForeignKey("workout_sessions.id", ondelete="CASCADE"))
    # SET NULL: history survives deleting the exercise; name_snapshot keeps it readable.
    exercise_id: Mapped[int | None] = mapped_column(
        ForeignKey("exercises.id", ondelete="SET NULL"), index=True
    )
    name_snapshot: Mapped[str] = mapped_column(String(100))
    position: Mapped[int] = mapped_column(SmallInteger)
    # Marked done by the user. Not a timer, and independent of whether sets were logged.
    completed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # Snapshots of the planned targets (not links to programme_exercises); NULL when not planned.
    target_sets: Mapped[int | None] = mapped_column(SmallInteger)
    target_reps: Mapped[int | None] = mapped_column(SmallInteger)
    target_weight: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))  # kg

    workout_session: Mapped[WorkoutSession] = relationship(back_populates="exercises")
    sets: Mapped[list["WorkoutSet"]] = relationship(
        back_populates="workout_session_exercise",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="WorkoutSet.set_number",
    )


class WorkoutSet(Base):
    """A performed set. reps/weight/completed_at stay NULL until logged."""

    __tablename__ = "workout_sets"
    __table_args__ = (
        UniqueConstraint("workout_session_exercise_id", "set_number", name="uq_workout_sets_exercise_number"),
        CheckConstraint("set_number > 0", name="ck_workout_sets_set_number"),
        CheckConstraint("reps IS NULL OR reps >= 0", name="ck_workout_sets_reps"),
        CheckConstraint("weight IS NULL OR weight >= 0", name="ck_workout_sets_weight"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workout_session_exercise_id: Mapped[int] = mapped_column(
        ForeignKey("workout_session_exercises.id", ondelete="CASCADE")
    )
    set_number: Mapped[int] = mapped_column(SmallInteger)
    reps: Mapped[int | None] = mapped_column(SmallInteger)
    weight: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))  # kg
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    workout_session_exercise: Mapped[WorkoutSessionExercise] = relationship(back_populates="sets")
