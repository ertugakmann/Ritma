"""ORM models. Import every model here so Alembic sees them via `Base.metadata`."""
from app.models.programme import Exercise, Programme, ProgrammeDay, ProgrammeExercise
from app.models.user import AuthSession, User
from app.models.workout import WorkoutSession, WorkoutSessionExercise, WorkoutSet

__all__ = [
    "AuthSession",
    "Exercise",
    "Programme",
    "ProgrammeDay",
    "ProgrammeExercise",
    "User",
    "WorkoutSession",
    "WorkoutSessionExercise",
    "WorkoutSet",
]
