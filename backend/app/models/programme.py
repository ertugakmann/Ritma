from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    ARRAY,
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
    literal_column,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base



class Programme(Base):
    """Planned training. Actual workouts live in WorkoutSession."""

    __tablename__ = "programmes"
    __table_args__ = (
        CheckConstraint("status IN ('draft', 'active', 'archived')", name="ck_programmes_status"),
        # At most one active programme per user, enforced by PostgreSQL itself.
        Index(
            "uq_programmes_one_active_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    days: Mapped[list["ProgrammeDay"]] = relationship(
        back_populates="programme",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ProgrammeDay.day_of_week",
    )


class ProgrammeDay(Base):
    """A training day in a programme. Weekdays without a row are rest days."""

    __tablename__ = "programme_days"
    __table_args__ = (
        CheckConstraint("day_of_week BETWEEN 0 AND 6", name="ck_programme_days_day_of_week"),
        UniqueConstraint("programme_id", "day_of_week", name="uq_programme_days_programme_weekday"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    programme_id: Mapped[int] = mapped_column(ForeignKey("programmes.id", ondelete="CASCADE"))
    day_of_week: Mapped[int] = mapped_column(SmallInteger)  # 0 = Monday ... 6 = Sunday
    name: Mapped[str] = mapped_column(String(100))

    programme: Mapped[Programme] = relationship(back_populates="days")
    exercises: Mapped[list["ProgrammeExercise"]] = relationship(
        back_populates="programme_day",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ProgrammeExercise.position",
    )


class Exercise(Base):
    """user_id NULL = shared exercise; otherwise a personal exercise of that user."""

    __tablename__ = "exercises"
    __table_args__ = (
        # Unique names per scope, case-insensitive. Two indexes because NULLs
        # are never equal in a plain unique index.
        Index(
            "uq_exercises_shared_name",
            func.lower(literal_column("name")),
            unique=True,
            postgresql_where=text("user_id IS NULL"),
        ),
        Index(
            "uq_exercises_user_name",
            "user_id",
            func.lower(literal_column("name")),
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    muscle_group: Mapped[str | None] = mapped_column(String(50))
    equipment: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def is_shared(self) -> bool:
        """Plain Python, not a column: shared exercises have no owner."""
        return self.user_id is None


class ProgrammeExercise(Base):
    """Planned targets for an exercise on a programme day (not performed data)."""

    __tablename__ = "programme_exercises"
    __table_args__ = (
        CheckConstraint("target_sets > 0", name="ck_programme_exercises_sets"),
        CheckConstraint("target_reps > 0", name="ck_programme_exercises_reps"),
        CheckConstraint("target_weight IS NULL OR target_weight >= 0", name="ck_programme_exercises_weight"),
        CheckConstraint("rest_seconds IS NULL OR rest_seconds >= 0", name="ck_programme_exercises_rest"),
        CheckConstraint("position >= 0", name="ck_programme_exercises_position"),
        Index("ix_programme_exercises_day_position", "programme_day_id", "position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    programme_day_id: Mapped[int] = mapped_column(ForeignKey("programme_days.id", ondelete="CASCADE"))
    # RESTRICT: an exercise used in a programme cannot be deleted from under it.
    exercise_id: Mapped[int] = mapped_column(ForeignKey("exercises.id", ondelete="RESTRICT"), index=True)
    target_sets: Mapped[int] = mapped_column(SmallInteger)
    target_reps: Mapped[int] = mapped_column(SmallInteger)
    target_weight: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))  # kg
    rest_seconds: Mapped[int | None] = mapped_column()
    position: Mapped[int] = mapped_column(SmallInteger)

    programme_day: Mapped[ProgrammeDay] = relationship(back_populates="exercises")
    exercise: Mapped[Exercise] = relationship()


class ScheduleHistory(Base):
    """The weekdays the user planned to train, from `effective_from` (a local date) until the next
    row. A row is appended whenever the active schedule changes (programme activated or archived,
    or its schedule saved), never overwritten: a date can have several rows, applied in id order,
    so streaks can judge a date by every schedule that applied to it. Empty `weekdays` means no
    active plan. Nothing before the first row is known."""

    __tablename__ = "schedule_history"
    __table_args__ = (
        CheckConstraint("weekdays <@ ARRAY[0,1,2,3,4,5,6]::smallint[]", name="ck_schedule_history_weekdays"),
        Index("ix_schedule_history_user_effective", "user_id", "effective_from", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    effective_from: Mapped[date] = mapped_column(Date)  # in the user's timezone
    weekdays: Mapped[list[int]] = mapped_column(ARRAY(SmallInteger))  # 0 = Monday ... 6 = Sunday
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
