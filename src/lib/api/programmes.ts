import type { ProgrammeDetailResponse, ProgrammeResponse } from "../../types/workouts.ts";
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
