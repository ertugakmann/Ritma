import type {
  ProgrammeDetailResponse,
  ProgrammeResponse,
  ScheduleInput,
} from "../../types/workouts.ts";
import { apiRequest } from "./client.ts";
import { MAX_ID, checkInt, get } from "./query.ts";
import type { ReadOptions } from "./query.ts";

/** GET /programmes: the user's programmes, newest first. Summaries only, without the schedule. */
export function listProgrammes(options: ReadOptions = {}) {
  return get<ProgrammeResponse[]>("/programmes", {}, options);
}

/** GET /programmes/{id}: one programme with its weekly schedule. 404 if missing or not the user's. */
export function getProgramme(programmeId: number, options: ReadOptions = {}) {
  checkInt("programmeId", programmeId, 1, MAX_ID);
  return get<ProgrammeDetailResponse>(`/programmes/${programmeId}`, {}, options);
}

// --- mutations ---------------------------------------------------------------------------------------
//
// Every one of these changes data, so none is retried or cached here, and none may be assumed to
// have worked until it resolves: use the returned object, not what was sent. Statuses: 404 the
// programme is gone (or not the user's), 409 its status does not allow this, 422 invalid input.

/** The longest programme or day name the backend keeps (MAX_PROGRAMME_NAME_LENGTH), in characters. */
export const MAX_NAME_LENGTH = 100;
/** The most training days a schedule can hold (MAX_DAYS). */
export const MAX_SCHEDULE_DAYS = 7;
/** The most exercises one day can hold (MAX_EXERCISES_PER_DAY). */
export const MAX_EXERCISES_PER_DAY = 30;

/** POST /programmes: a new programme. It always starts as a draft. 201 with the summary; 422 for a bad name. */
export function createProgramme(name: string, options: ReadOptions = {}) {
  return apiRequest<ProgrammeResponse>("/programmes", { method: "POST", body: { name }, ...options });
}

/** PATCH /programmes/{id}: renames. The name is the only thing the backend lets this change. */
export function renameProgramme(programmeId: number, name: string, options: ReadOptions = {}) {
  checkInt("programmeId", programmeId, 1, MAX_ID);
  return apiRequest<ProgrammeResponse>(`/programmes/${programmeId}`, { method: "PATCH", body: { name }, ...options });
}

/**
 * DELETE /programmes/{id} (204): drafts and archived programmes only; an active one is a 409. The
 * programme's schedule goes with it. Workout history stays, with its programme links set to null.
 */
export function deleteProgramme(programmeId: number, options: ReadOptions = {}) {
  checkInt("programmeId", programmeId, 1, MAX_ID);
  return apiRequest<void>(`/programmes/${programmeId}`, { method: "DELETE", ...options });
}

/** POST /programmes/{id}/activate: draft -> active. 409 if another programme is active (it is never
 *  switched automatically) or if this one is archived. Activating an active programme is a no-op. */
export function activateProgramme(programmeId: number, options: ReadOptions = {}) {
  checkInt("programmeId", programmeId, 1, MAX_ID);
  return apiRequest<ProgrammeResponse>(`/programmes/${programmeId}/activate`, { method: "POST", ...options });
}

/** POST /programmes/{id}/archive: active -> archived, for good (nothing un-archives). 409 for a draft. */
export function archiveProgramme(programmeId: number, options: ReadOptions = {}) {
  checkInt("programmeId", programmeId, 1, MAX_ID);
  return apiRequest<ProgrammeResponse>(`/programmes/${programmeId}/archive`, { method: "POST", ...options });
}

/**
 * PUT /programmes/{id}/schedule: replaces the WHOLE week (draft and active programmes; 409 for an
 * archived one). Days left out become rest days and exercises are stored in the order given, so
 * always send the complete schedule. Answers with the saved programme. More days or exercises than
 * the backend allows throws a RangeError before any request is sent.
 */
export function replaceSchedule(programmeId: number, schedule: ScheduleInput, options: ReadOptions = {}) {
  checkInt("programmeId", programmeId, 1, MAX_ID);
  if (schedule.days.length > MAX_SCHEDULE_DAYS) throw new RangeError(`At most ${MAX_SCHEDULE_DAYS} days`);
  for (const day of schedule.days) {
    if (day.exercises.length > MAX_EXERCISES_PER_DAY) {
      throw new RangeError(`At most ${MAX_EXERCISES_PER_DAY} exercises per day`);
    }
  }
  // Only the fields the backend knows: it answers 422 to anything else.
  const body: ScheduleInput = {
    days: schedule.days.map((day) => ({
      day_of_week: day.day_of_week,
      name: day.name,
      exercises: day.exercises.map((planned) => ({
        exercise_id: planned.exercise_id,
        target_sets: planned.target_sets,
        target_reps: planned.target_reps,
        target_weight: planned.target_weight,
        rest_seconds: planned.rest_seconds,
      })),
    })),
  };
  return apiRequest<ProgrammeDetailResponse>(`/programmes/${programmeId}/schedule`, {
    method: "PUT",
    body,
    ...options,
  });
}
