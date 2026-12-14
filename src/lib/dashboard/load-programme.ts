import { getProgramme, listProgrammes } from "../api/programmes.ts";
import { buildWeekSchedule } from "../programmes/schedule.ts";
import type { ActiveProgramme } from "./overview.ts";

/** The active programme with its Monday-first schedule, or null when none is active. A malformed
 *  schedule throws, which callers show as an ordinary load error. */
export async function loadActiveProgramme(signal: AbortSignal): Promise<ActiveProgramme | null> {
  const programmes = await listProgrammes({ signal });
  const active = programmes.find((p) => p.status === "active");
  if (!active) return null;
  const detail = await getProgramme(active.id, { signal });
  return { name: detail.name, rows: buildWeekSchedule(detail.days) };
}
