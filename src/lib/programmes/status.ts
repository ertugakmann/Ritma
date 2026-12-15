import type { ProgrammeResponse, ProgrammeStatus } from "../../types/workouts.ts";

export const STATUS_LABEL: Record<ProgrammeStatus, string> = { draft: "Draft", active: "Active", archived: "Archived" };

/**
 * What the backend allows for each status (backend/app/api/routes/programmes.py):
 *   draft     -> activate (409 while another programme is active), edit the schedule, delete
 *   active    -> archive, edit the schedule; deleting is a 409
 *   archived  -> delete only; it can't be activated or edited again, and nothing un-archives it
 */
export interface ProgrammeCapabilities {
  editSchedule: boolean;
  activate: boolean;
  archive: boolean;
  delete: boolean;
}

export function programmeCapabilities(status: ProgrammeStatus): ProgrammeCapabilities {
  switch (status) {
    case "draft":
      return { editSchedule: true, activate: true, archive: false, delete: true };
    case "active":
      return { editSchedule: true, activate: false, archive: true, delete: false };
    case "archived":
      return { editSchedule: false, activate: false, archive: false, delete: true };
  }
}

/** The active programme that stops `programmeId` from being activated, or null when none does. */
export function blockingActiveProgramme(
  programmes: readonly ProgrammeResponse[],
  programmeId: number,
): ProgrammeResponse | null {
  return programmes.find((p) => p.status === "active" && p.id !== programmeId) ?? null;
}

export interface ProgrammeGroups {
  active: ProgrammeResponse[];
  drafts: ProgrammeResponse[];
  archived: ProgrammeResponse[];
}

/** Splits the list by status, keeping the order it came in (newest first). */
export function groupProgrammes(programmes: readonly ProgrammeResponse[]): ProgrammeGroups {
  return {
    active: programmes.filter((p) => p.status === "active"),
    drafts: programmes.filter((p) => p.status === "draft"),
    archived: programmes.filter((p) => p.status === "archived"),
  };
}
