/**
 * MOCK DATA — Phase 1 only.
 *
 * Builds a sample dashboard relative to a given "today" so the sample week,
 * recent activity and header date always agree. Nothing is persisted, and this
 * is NOT the streak engine: it generates a small fake history from a fixed
 * weekly plan, then derives every figure from that one history so the numbers
 * are internally coherent. Replace with real API data in a later phase.
 *
 * Sample rules:
 *  - The plan below repeats weekly; days without a workout are rest days.
 *  - Every planned session in the past was completed, except the most recent
 *    Tuesday before today, which was missed.
 *  - Today's workout is scheduled but not yet done.
 *  - "Streak" = consecutive planned sessions completed (rest days don't break
 *    it, a missed session does).
 */
import type { MuscleGroup, Weekday } from "@/types/common";
import type {
  DashboardData,
  MuscleGroupVolume,
  RecentSession,
  WeekDayStatus,
  WeeklyFrequencyPoint,
} from "@/types/dashboard";
import type { PlannedExercise, ProgrammeDay } from "@/types/programme";

const WEEKDAYS: readonly Weekday[] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const WEEKDAY_LABELS: Record<Weekday, string> = {
  mon: "Mon",
  tue: "Tue",
  wed: "Wed",
  thu: "Thu",
  fri: "Fri",
  sat: "Sat",
  sun: "Sun",
};

const HISTORY_WEEKS = 6;
const CONSISTENCY_WINDOW_WEEKS = 4;
/** Sessions completed before the generated history window (sample figure). */
const MOCK_EARLIER_WORKOUTS = 52;
const MOCK_LONGEST_STREAK = 21;

let nextExerciseId = 0;
function exercise(
  name: string,
  muscleGroup: MuscleGroup,
  plannedSets: number,
  repTarget: string,
): PlannedExercise {
  nextExerciseId += 1;
  return { id: `mock-ex-${nextExerciseId}`, name, muscleGroup, plannedSets, repTarget };
}

function day(
  id: string,
  name: string,
  weekday: Weekday,
  estimatedMinutes: number,
  exercises: PlannedExercise[],
): ProgrammeDay {
  return { id, name, weekday, estimatedMinutes, exercises };
}

const programmeDays: readonly ProgrammeDay[] = [
  day("mock-push", "Push", "mon", 60, [
    exercise("Barbell Bench Press", "chest", 4, "6-8"),
    exercise("Overhead Press", "shoulders", 3, "8-10"),
    exercise("Incline Dumbbell Press", "chest", 3, "8-10"),
    exercise("Lateral Raise", "shoulders", 3, "12-15"),
    exercise("Triceps Pushdown", "arms", 3, "10-12"),
  ]),
  day("mock-pull", "Pull", "tue", 60, [
    exercise("Weighted Pull-up", "back", 4, "6-8"),
    exercise("Barbell Row", "back", 4, "8-10"),
    exercise("Seated Cable Row", "back", 3, "10-12"),
    exercise("Face Pull", "shoulders", 3, "12-15"),
    exercise("Dumbbell Curl", "arms", 3, "10-12"),
  ]),
  day("mock-legs", "Legs", "thu", 70, [
    exercise("Back Squat", "legs", 4, "5-6"),
    exercise("Romanian Deadlift", "legs", 3, "8-10"),
    exercise("Leg Press", "legs", 3, "10-12"),
    exercise("Leg Curl", "legs", 3, "10-12"),
    exercise("Plank", "core", 3, "45 sec"),
  ]),
  day("mock-upper", "Upper Body", "fri", 65, [
    exercise("Incline Dumbbell Press", "chest", 4, "8-10"),
    exercise("Weighted Pull-up", "back", 4, "6-8"),
    exercise("Seated Cable Row", "back", 3, "10-12"),
    exercise("Overhead Press", "shoulders", 3, "8-10"),
    exercise("Lateral Raise", "shoulders", 3, "12-15"),
    exercise("Triceps Pushdown", "arms", 3, "10-12"),
  ]),
  day("mock-lower", "Lower Body", "sat", 65, [
    exercise("Front Squat", "legs", 4, "6-8"),
    exercise("Walking Lunge", "legs", 3, "10 / leg"),
    exercise("Hip Thrust", "legs", 3, "8-10"),
    exercise("Calf Raise", "legs", 4, "12-15"),
    exercise("Hanging Leg Raise", "core", 3, "10-12"),
  ]),
];

/** Average load per set, used only to make the sample volume look plausible. */
const MOCK_KG_PER_SET: Record<string, number> = {
  "mock-push": 380,
  "mock-pull": 420,
  "mock-legs": 620,
  "mock-upper": 400,
  "mock-lower": 560,
};

const plannedByWeekday = new Map<Weekday, ProgrammeDay>(
  programmeDays.flatMap((d) => (d.weekday ? [[d.weekday, d] as const] : [])),
);

// --- Date helpers (UTC calendar arithmetic, so DST never shifts a day) ------

const DAY_MS = 86_400_000;

/** Calendar day (UTC midnight) built from the viewer's local date parts. */
function toCalendarDay(date: Date): number {
  return Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
}

function weekdayOf(dayMs: number): Weekday {
  // getUTCDay: 0 = Sunday. Shift so Monday = 0.
  return WEEKDAYS[(new Date(dayMs).getUTCDay() + 6) % 7];
}

function isoDate(dayMs: number): string {
  return new Date(dayMs).toISOString().slice(0, 10);
}

// --- Generated sample history ------------------------------------------------

interface HistoryEntry {
  dayMs: number;
  workout: ProgrammeDay;
  completed: boolean;
}

function buildHistory(todayMs: number): HistoryEntry[] {
  const start = todayMs - HISTORY_WEEKS * 7 * DAY_MS;

  let lastTuesday: number | null = null;
  for (let ms = todayMs - DAY_MS; ms >= start; ms -= DAY_MS) {
    if (weekdayOf(ms) === "tue") {
      lastTuesday = ms;
      break;
    }
  }

  const entries: HistoryEntry[] = [];
  for (let ms = start; ms < todayMs; ms += DAY_MS) {
    const workout = plannedByWeekday.get(weekdayOf(ms));
    if (workout) entries.push({ dayMs: ms, workout, completed: ms !== lastTuesday });
  }
  return entries;
}

function setsOf(workout: ProgrammeDay): number {
  return workout.exercises.reduce((sum, e) => sum + e.plannedSets, 0);
}

export function buildMockDashboard(now: Date): DashboardData {
  const todayMs = toCalendarDay(now);
  const history = buildHistory(todayMs);
  const completed = history.filter((e) => e.completed);

  // Week (Mon–Sun) containing today.
  const weekStart = todayMs - WEEKDAYS.indexOf(weekdayOf(todayMs)) * DAY_MS;
  const week = WEEKDAYS.map((weekday, i) => {
    const dayMs = weekStart + i * DAY_MS;
    const workout = plannedByWeekday.get(weekday) ?? null;
    let status: WeekDayStatus;
    if (!workout) status = "rest";
    else if (dayMs === todayMs) status = "today";
    else if (dayMs > todayMs) status = "upcoming";
    else status = history.find((e) => e.dayMs === dayMs)?.completed ? "completed" : "missed";
    return { weekday, label: WEEKDAY_LABELS[weekday], workoutName: workout?.name ?? null, status };
  });

  // Streak: completed sessions since the most recent miss.
  let currentStreak = 0;
  for (let i = history.length - 1; i >= 0 && history[i].completed; i--) currentStreak++;

  // Consistency over the last N weeks of history.
  const windowStart = todayMs - CONSISTENCY_WINDOW_WEEKS * 7 * DAY_MS;
  const windowEntries = history.filter((e) => e.dayMs >= windowStart);
  const consistencyPercent = Math.round(
    (windowEntries.filter((e) => e.completed).length / Math.max(windowEntries.length, 1)) * 100,
  );

  // Recent activity: latest four completed sessions.
  const recentSessions: RecentSession[] = completed
    .slice(-4)
    .reverse()
    .map(({ dayMs, workout }) => ({
      session: {
        id: `mock-session-${isoDate(dayMs)}`,
        programmeDayId: workout.id,
        name: workout.name,
        date: isoDate(dayMs),
        durationMinutes: workout.estimatedMinutes - 3,
      },
      totalSets: setsOf(workout),
      totalVolumeKg: setsOf(workout) * (MOCK_KG_PER_SET[workout.id] ?? 400),
    }));

  // Weekly frequency: oldest → current week.
  const recentWeeks: WeeklyFrequencyPoint[] = [];
  for (let w = 5; w >= 0; w--) {
    const from = weekStart - w * 7 * DAY_MS;
    const to = from + 7 * DAY_MS;
    recentWeeks.push({
      label: w === 0 ? "Now" : `W-${w}`,
      sessions: completed.filter((e) => e.dayMs >= from && e.dayMs < to).length,
      isCurrent: w === 0,
    });
  }

  // Muscle-group sets over the last 7 days.
  const volumeByGroup = new Map<MuscleGroup, number>();
  for (const entry of completed.filter((e) => e.dayMs >= todayMs - 7 * DAY_MS)) {
    for (const ex of entry.workout.exercises) {
      volumeByGroup.set(ex.muscleGroup, (volumeByGroup.get(ex.muscleGroup) ?? 0) + ex.plannedSets);
    }
  }
  const muscleVolume: MuscleGroupVolume[] = [...volumeByGroup]
    .map(([muscleGroup, sets]) => ({ muscleGroup, sets }))
    .sort((a, b) => b.sets - a.sets);

  const thisWeek = recentWeeks[recentWeeks.length - 1];

  return {
    streak: {
      currentStreakSessions: currentStreak,
      longestStreakSessions: Math.max(MOCK_LONGEST_STREAK, currentStreak),
      totalCompletedWorkouts: MOCK_EARLIER_WORKOUTS + completed.length,
      consistencyPercent,
      consistencyWindowWeeks: CONSISTENCY_WINDOW_WEEKS,
    },
    todaysWorkout: plannedByWeekday.get(weekdayOf(todayMs)) ?? null,
    week,
    recentSessions,
    insights: {
      plannedSessionsThisWeek: week.filter((d) => d.workoutName !== null).length,
      completedSessionsThisWeek: thisWeek.sessions,
      recentWeeks,
      muscleVolume,
    },
  };
}
