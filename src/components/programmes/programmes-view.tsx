"use client";

import { ClipboardList, Plus } from "lucide-react";
import Link from "next/link";
import { useCallback, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { getProgramme, listProgrammes } from "@/lib/api/programmes";
import { useApiResource } from "@/lib/api/use-resource";
import { useRefreshableResource } from "@/lib/api/use-refreshable-resource";
import { buildWeekSchedule } from "@/lib/programmes/schedule";
import { STATUS_LABEL, blockingActiveProgramme, groupProgrammes } from "@/lib/programmes/status";
import type { ProgrammeResponse } from "@/types/workouts";
import { CreateProgrammeForm } from "./create-programme-form";
import { ProgrammeActions } from "./programme-actions";
import { ScheduleSkeleton, WeekSchedule } from "./week-schedule";

// Module-level, so the reference never changes and the request is not repeated on re-render.
const loadProgrammes = (signal: AbortSignal) => listProgrammes({ signal });

function SkeletonCard({ title, rows, label }: { title: string; rows: number; label: string }) {
  return (
    <Card aria-label={title}>
      <div role="status" aria-label={label}>
        <div className="mb-4 h-5 w-32 animate-pulse-soft rounded-md bg-surface-raised" aria-hidden="true" />
        <div className="flex flex-col gap-3" aria-hidden="true">
          {Array.from({ length: rows }, (_, i) => (
            <div key={i} className="h-11 animate-pulse-soft rounded-control bg-surface-raised" />
          ))}
        </div>
      </div>
    </Card>
  );
}

interface ListActions {
  programmes: readonly ProgrammeResponse[];
  /** After a confirmed change or a failure that shows the list is out of date. */
  refresh: () => void;
}

/** The active programme's schedule: its own request, loading, error and retry. */
function ActiveProgramme({ programme, programmes, refresh }: { programme: ProgrammeResponse } & ListActions) {
  const { id } = programme;
  // Changes only when the active programme does, so a reload of the list refetches nothing.
  const load = useCallback(
    async (signal: AbortSignal) => {
      const detail = await getProgramme(id, { signal });
      return buildWeekSchedule(detail.days); // a malformed schedule throws here: a normal load error
    },
    [id],
  );
  const resource = useApiResource(load);

  let body;
  if (resource.status === "loading") {
    body = <ScheduleSkeleton label="Loading the weekly schedule" />;
  } else if (resource.status === "error") {
    body = (
      <ErrorState compact title="Could not load the weekly schedule" error={resource.error} onRetry={resource.retry} />
    );
  } else if (resource.data.every((row) => row.day === null)) {
    body = (
      <EmptyState
        icon={<ClipboardList className="size-5" aria-hidden="true" />}
        title="No scheduled days"
        description="This programme has no training days yet, so every day is a rest day."
      />
    );
  } else {
    body = <WeekSchedule rows={resource.data} />;
  }

  return (
    <Card aria-labelledby={`programme-${id}-heading`} className="animate-fade-up">
      <CardHeader id={`programme-${id}-heading`} title="Active programme" action={<Badge tone="accent">Active</Badge>} />
      <Link href={`/programmes/${id}`} className="mb-3 block break-words text-xl font-semibold tracking-tight hover:underline">
        {programme.name}
      </Link>
      <div className="mb-4">
        <ProgrammeActions
          programme={programme}
          blocker={blockingActiveProgramme(programmes, id)}
          openLink
          onChanged={refresh}
          onStale={refresh}
        />
      </div>
      {body}
    </Card>
  );
}

function ProgrammeRows({
  id,
  title,
  programmes,
  list,
  delay,
}: {
  id: string;
  title: string;
  programmes: ProgrammeResponse[];
  list: ListActions;
  delay: string;
}) {
  return (
    <Card aria-labelledby={id} className={`animate-fade-up ${delay}`}>
      <CardHeader id={id} title={title} />
      <ul className="divide-y divide-border">
        {programmes.map((programme) => (
          <li key={programme.id} className="flex flex-col gap-3 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex min-w-0 items-center gap-2.5">
              <Link href={`/programmes/${programme.id}`} className="min-w-0 break-words text-sm font-medium hover:underline">
                {programme.name}
              </Link>
              <span className="shrink-0">
                <Badge tone={programme.status === "draft" ? "warning" : "neutral"}>{STATUS_LABEL[programme.status]}</Badge>
              </span>
            </div>
            <ProgrammeActions
              programme={programme}
              blocker={blockingActiveProgramme(list.programmes, programme.id)}
              openLink
              onChanged={list.refresh}
              onStale={list.refresh}
            />
          </li>
        ))}
      </ul>
    </Card>
  );
}

/**
 * Owns the programme list and the create form. The active programme (at most one) fetches its own
 * schedule, so a failed schedule retries on its own; draft and archived programmes are only listed.
 * After a change the list is re-read quietly, so an open dialog or message is not wiped out.
 */
export function ProgrammesView() {
  const list = useRefreshableResource(loadProgrammes);
  const [creating, setCreating] = useState(false);
  const refreshList = list.refresh;
  const refresh = useCallback(() => void refreshList(), [refreshList]);

  if (list.status === "loading") {
    return <SkeletonCard title="Active programme" rows={4} label="Loading programmes" />;
  }
  if (list.status === "error") {
    return (
      <Card aria-labelledby="programmes-error-heading">
        <CardHeader id="programmes-error-heading" title="Your programmes" />
        <ErrorState title="Could not load your programmes" error={list.error} onRetry={list.retry} />
      </Card>
    );
  }

  const { active, drafts, archived } = groupProgrammes(list.data);
  const actions: ListActions = { programmes: list.data, refresh };
  return (
    <>
      <div className="flex justify-end">
        <Button className="w-full sm:w-auto" aria-expanded={creating} onClick={() => setCreating(true)} aria-disabled={creating || undefined}>
          <Plus className="size-4" aria-hidden="true" />
          Create programme
        </Button>
      </div>
      {creating ? <CreateProgrammeForm onCancel={() => setCreating(false)} onCreated={() => setCreating(false)} /> : null}

      {list.data.length === 0 ? (
        <Card aria-labelledby="no-programmes-heading">
          <CardHeader id="no-programmes-heading" title="Your programmes" />
          <EmptyState
            icon={<ClipboardList className="size-5" aria-hidden="true" />}
            title="No programmes yet"
            description="Create a programme, build its weekly schedule, then activate it to follow it."
          />
        </Card>
      ) : null}

      {list.data.length > 0 && active.length === 0 ? (
        <Card aria-labelledby="no-active-heading">
          <CardHeader id="no-active-heading" title="Active programme" />
          <EmptyState
            icon={<ClipboardList className="size-5" aria-hidden="true" />}
            title="No active programme"
            description={
              drafts.length > 0
                ? "Activate a draft below to see its weekly schedule here."
                : "Create a programme and activate it to see its weekly schedule here."
            }
          />
        </Card>
      ) : null}
      {active.map((programme) => (
        <ActiveProgramme key={programme.id} programme={programme} {...actions} />
      ))}
      {drafts.length > 0 ? (
        <ProgrammeRows id="drafts-heading" title="Drafts" programmes={drafts} list={actions} delay="[animation-delay:60ms]" />
      ) : null}
      {archived.length > 0 ? (
        <ProgrammeRows id="archived-heading" title="Archived" programmes={archived} list={actions} delay="[animation-delay:120ms]" />
      ) : null}
    </>
  );
}
