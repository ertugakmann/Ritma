"use client";

import { getPersonalRecords } from "@/lib/api/analytics";
import { useApiResource } from "@/lib/api/use-resource";
import { mapPersonalRecords } from "@/lib/progress/records";
import { ExerciseProgress } from "./exercise-progress";
import { PersonalRecords } from "./personal-records";

// Module-level, so the reference never changes and the request is not repeated on re-render.
// Mapping happens here, so a malformed date or weight becomes a normal load error.
const loadRecords = async (signal: AbortSignal) => {
  const { items } = await getPersonalRecords({}, { signal });
  return mapPersonalRecords(items);
};

/**
 * Owns the one personal-records request. Both the records list and the exercise picker are
 * built from its result, so the page never asks for it twice. It is independent of the
 * progress summary, and exercise history has its own request inside ExerciseProgress.
 */
export function RecordsAndTrends() {
  const records = useApiResource(loadRecords);
  return (
    <>
      <PersonalRecords resource={records} />
      <ExerciseProgress records={records} />
    </>
  );
}
