"use client";

import { ArrowLeft, ClipboardList, Pencil } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ButtonLink } from "@/components/ui/button-link";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { getProgramme, listProgrammes, MAX_NAME_LENGTH, renameProgramme } from "@/lib/api/programmes";
import { useRefreshableResource } from "@/lib/api/use-refreshable-resource";
import { useAuth } from "@/lib/auth/auth-context";
import { draftFromSchedule } from "@/lib/programmes/editor";
import type { DraftWeek } from "@/lib/programmes/editor";
import { isNotFound } from "@/lib/programmes/messages";
import { parseName } from "@/lib/programmes/names";
import { performProgrammeAction } from "@/lib/programmes/perform";
import { buildWeekSchedule } from "@/lib/programmes/schedule";
import type { ScheduleRow } from "@/lib/programmes/schedule";
import { STATUS_LABEL, blockingActiveProgramme, programmeCapabilities } from "@/lib/programmes/status";
import { createLock } from "@/lib/workout/lock";
import type { ProgrammeResponse, ProgrammeStatus } from "@/types/workouts";
import { ProgrammeActions } from "./programme-actions";
import type { ProgrammeChange } from "./programme-actions";
import { ScheduleEditor } from "./schedule-editor";
import { ScheduleSkeleton, WeekSchedule } from "./week-schedule";

interface Workspace {
  programme: ProgrammeResponse;
  programmes: ProgrammeResponse[];
  /** The saved schedule as the editor starts from it. */
  week: DraftWeek;
  /** The same schedule for reading. */
  rows: ScheduleRow[];
}

const STATUS_TONE: Record<ProgrammeStatus, "accent" | "warning" | "neutral"> = {
  active: "accent",
  draft: "warning",
  archived: "neutral",
};

const STATUS_NOTE: Record<ProgrammeStatus, string> = {
  draft: "This programme is a draft. Build its weekly schedule, then activate it to follow it.",
  active: "This is your active programme. A schedule you save here applies right away.",
  archived: "This programme is archived. It can no longer be activated or edited, but you can still look at it or delete it. Your workout history is kept.",
};

function BackLink() {
  return (
    <Link href="/programmes" className="mb-4 inline-flex min-h-10 items-center gap-1.5 text-sm text-fg-muted hover:text-fg">
      <ArrowLeft className="size-4" aria-hidden="true" />
      All programmes
    </Link>
  );
}

/** Renames in place. Closing it, or saving an unchanged name, sends nothing. */
function RenameForm({ programme, onRenamed, onCancel }: { programme: ProgrammeResponse; onRenamed: () => void; onCancel: () => void }) {
  const { refreshAuth } = useAuth();
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [lock] = useState(createLock);
  const [name, setName] = useState(programme.name);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    input.current?.focus();
    input.current?.select();
  }, []);

  async function submit() {
    if (lock.busy) return;
    const parsed = parseName(name, "programme name");
    if (!parsed.ok) {
      setError(parsed.message);
      input.current?.focus();
      return;
    }
    if (parsed.value === programme.name) {
      onCancel();
      return;
    }
    setError(null);
    setSaving(true);
    try {
      const outcome = await performProgrammeAction(lock, "rename", () => renameProgramme(programme.id, parsed.value));
      if (outcome.kind === "done") onRenamed();
      else if (outcome.kind === "failed") {
        setError(outcome.failure.message);
        if (outcome.failure.unauthorized) await refreshAuth();
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
      className="mb-4 flex flex-col gap-2"
    >
      <label htmlFor={`${id}-name`} className="text-sm font-medium">
        Programme name
      </label>
      <input
        id={`${id}-name`}
        ref={input}
        type="text"
        autoComplete="off"
        value={name}
        onChange={(event) => {
          setName(event.target.value);
          setError(null);
        }}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        className="block min-h-12 w-full rounded-control border border-border-strong bg-surface-raised px-3 text-base text-fg aria-invalid:border-danger"
      />
      <p className="text-xs text-fg-subtle">Up to {MAX_NAME_LENGTH} characters.</p>
      {error ? (
        <p id={`${id}-error`} role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button variant="secondary" onClick={() => !saving && onCancel()} aria-disabled={saving || undefined}>
          Cancel
        </Button>
        <Button type="submit" aria-disabled={saving || undefined}>
          {saving ? "Saving…" : "Save name"}
        </Button>
      </div>
    </form>
  );
}

function ProgrammeWorkspace({ data, refresh }: { data: Workspace; refresh: () => Promise<void> }) {
  const router = useRouter();
  const { programme, programmes, week, rows } = data;
  const caps = programmeCapabilities(programme.status);
  const [renaming, setRenaming] = useState(false);
  const [dirty, setDirty] = useState(false);
  // Why a change did not go through. Kept here, not in the editor, which a refresh can replace.
  const [notice, setNotice] = useState<string | null>(null);

  const onChanged = useCallback(
    async (change: ProgrammeChange) => {
      setNotice(null);
      if (change === "deleted") router.push("/programmes");
      else await refresh(); // activated or archived: the status, the actions and the editor follow
    },
    [router, refresh],
  );
  const onStale = useCallback(
    (message?: string) => {
      if (message) setNotice(message);
      void refresh();
    },
    [refresh],
  );

  return (
    <>
      <BackLink />
      <div className="mb-6 flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <h1 className="min-w-0 break-words text-xl font-semibold tracking-tight sm:text-2xl">{programme.name}</h1>
          <Badge tone={STATUS_TONE[programme.status]}>{STATUS_LABEL[programme.status]}</Badge>
        </div>
        <p className="max-w-prose text-sm text-fg-muted">{STATUS_NOTE[programme.status]}</p>
      </div>

      {notice ? (
        <p role="alert" className="mb-4 rounded-control bg-danger-soft px-3.5 py-3 text-sm text-danger">
          {notice}
        </p>
      ) : null}
      <div className="flex flex-col gap-4 lg:gap-5">
        <Card aria-labelledby="programme-details-heading">
          <CardHeader
            id="programme-details-heading"
            title="Programme"
            action={
              renaming ? null : (
                <Button size="sm" variant="secondary" aria-label={`Rename ${programme.name}`} onClick={() => setRenaming(true)}>
                  <Pencil className="size-4" aria-hidden="true" />
                  Rename
                </Button>
              )
            }
          />
          {renaming ? (
            <RenameForm
              programme={programme}
              onCancel={() => setRenaming(false)}
              onRenamed={() => {
                setRenaming(false);
                void refresh();
              }}
            />
          ) : null}
          <ProgrammeActions
            programme={programme}
            blocker={blockingActiveProgramme(programmes, programme.id)}
            lockedReason={dirty ? "Save or discard your schedule changes before changing this programme's status." : null}
            onChanged={onChanged}
            onStale={onStale}
          />
        </Card>

        {caps.editSchedule ? (
          <ScheduleEditor key={programme.id} programmeId={programme.id} initialWeek={week} onDirtyChange={setDirty} onStale={onStale} />
        ) : (
          <Card aria-labelledby="schedule-heading">
            <CardHeader id="schedule-heading" title="Weekly schedule" />
            {rows.every((row) => row.day === null) ? (
              <EmptyState
                icon={<ClipboardList className="size-5" aria-hidden="true" />}
                title="No scheduled days"
                description="This programme has no training days, so every day was a rest day."
              />
            ) : (
              <WeekSchedule rows={rows} />
            )}
          </Card>
        )}
      </div>
    </>
  );
}

/**
 * One programme: rename, its status actions and its weekly schedule (an editor while it can still
 * be edited, a plain view once archived). It loads the programme with the list, because activation
 * depends on whether another programme is active.
 */
export function ProgrammeDetail({ programmeId }: { programmeId: number }) {
  const load = useCallback(
    async (signal: AbortSignal): Promise<Workspace> => {
      const [detail, programmes] = await Promise.all([getProgramme(programmeId, { signal }), listProgrammes({ signal })]);
      // A malformed schedule throws here, which shows as an ordinary load error rather than a broken editor.
      return { programme: detail, programmes, week: draftFromSchedule(detail.days), rows: buildWeekSchedule(detail.days) };
    },
    [programmeId],
  );
  const resource = useRefreshableResource(load);

  if (resource.status === "loading") {
    return (
      <>
        <BackLink />
        <Card aria-label="Loading the programme">
          <div role="status" aria-label="Loading the programme" className="flex flex-col gap-4" aria-busy="true">
            <div className="h-7 w-48 animate-pulse-soft rounded-md bg-surface-raised" aria-hidden="true" />
            <ScheduleSkeleton label="Loading the weekly schedule" />
          </div>
        </Card>
      </>
    );
  }
  if (resource.status === "error") {
    return (
      <>
        <BackLink />
        <Card aria-labelledby="programme-error-heading">
          <CardHeader id="programme-error-heading" title="Programme" />
          {isNotFound(resource.error) ? (
            <div className="flex flex-col gap-4">
              <EmptyState
                icon={<ClipboardList className="size-5" aria-hidden="true" />}
                title="Programme not found"
                description="It may have been deleted. Your workout history is not affected."
              />
              <ButtonLink href="/programmes" variant="secondary" className="w-full sm:w-auto sm:self-center">
                Back to programmes
              </ButtonLink>
            </div>
          ) : (
            <ErrorState title="Could not load this programme" error={resource.error} onRetry={resource.retry} />
          )}
        </Card>
      </>
    );
  }
  return <ProgrammeWorkspace data={resource.data} refresh={resource.refresh} />;
}
