"use client";

import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { ButtonLink } from "@/components/ui/button-link";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { activateProgramme, archiveProgramme, deleteProgramme } from "@/lib/api/programmes";
import { useAuth } from "@/lib/auth/auth-context";
import type { ProgrammeAction } from "@/lib/programmes/messages";
import { performProgrammeAction } from "@/lib/programmes/perform";
import { programmeCapabilities } from "@/lib/programmes/status";
import { createLock } from "@/lib/workout/lock";
import type { ProgrammeResponse } from "@/types/workouts";

export type ProgrammeChange = "activated" | "archived" | "deleted";

interface ProgrammeActionsProps {
  programme: ProgrammeResponse;
  /** The active programme that stops this one from being activated, if there is one. */
  blocker: ProgrammeResponse | null;
  /** Show a link that opens the programme: "Edit schedule", or "View" for an archived one. */
  openLink?: boolean;
  /** Set while the screen has unsaved edits: the status actions wait until they are saved or discarded. */
  lockedReason?: string | null;
  /** Runs after the backend confirmed the change. */
  onChanged: (change: ProgrammeChange) => void | Promise<void>;
  /** Runs after a failure that shows the screen may be out of date (409, 404): re-read the programmes. */
  onStale: () => void;
}

type Dialog = "activate" | "archive" | "delete";

/**
 * The buttons a programme offers for its status, each behind an explicit confirmation. Activating
 * never archives the active programme for the user; deleting is never offered for an active one.
 * One action runs at a time, so a double press can't send it twice.
 */
export function ProgrammeActions({ programme, blocker, openLink = false, lockedReason = null, onChanged, onStale }: ProgrammeActionsProps) {
  const { refreshAuth } = useAuth();
  const [lock] = useState(createLock);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const caps = programmeCapabilities(programme.status);
  const locked = lockedReason !== null;
  const { name } = programme;

  const openDialog = (next: Dialog) => {
    if (locked) return;
    setError(null);
    setDialog(next);
  };
  const closeDialog = () => {
    setDialog(null);
    setError(null);
  };

  async function run(action: ProgrammeAction, call: () => Promise<unknown>, change: ProgrammeChange) {
    if (lock.busy) return;
    setBusy(true);
    setError(null);
    try {
      const outcome = await performProgrammeAction(lock, action, call);
      if (outcome.kind === "failed") {
        setError(outcome.failure.message); // the dialog stays open
        if (outcome.failure.unauthorized) await refreshAuth();
        if (outcome.failure.resync) onStale();
      } else if (outcome.kind === "done") {
        setDialog(null);
        await onChanged(change);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="flex flex-wrap gap-2">
        {openLink && caps.editSchedule ? (
          <ButtonLink href={`/programmes/${programme.id}`} variant="secondary" className="min-h-10 px-3.5 text-sm" aria-label={`Edit schedule of ${name}`}>
            Edit schedule
          </ButtonLink>
        ) : null}
        {openLink && !caps.editSchedule ? (
          <ButtonLink href={`/programmes/${programme.id}`} variant="secondary" className="min-h-10 px-3.5 text-sm" aria-label={`View ${name}`}>
            View
          </ButtonLink>
        ) : null}
        {caps.activate ? (
          <Button size="sm" aria-label={`Activate ${name}`} aria-disabled={locked || undefined} onClick={() => openDialog("activate")}>
            Activate
          </Button>
        ) : null}
        {caps.archive ? (
          <Button size="sm" variant="secondary" aria-label={`Archive ${name}`} aria-disabled={locked || undefined} onClick={() => openDialog("archive")}>
            Archive
          </Button>
        ) : null}
        {caps.delete ? (
          <Button size="sm" variant="danger" aria-label={`Delete ${name}`} aria-disabled={locked || undefined} onClick={() => openDialog("delete")}>
            Delete
          </Button>
        ) : null}
      </div>
      {locked ? <p className="mt-2 text-xs text-fg-subtle">{lockedReason}</p> : null}

      {dialog === "activate" && blocker ? (
        <ConfirmDialog
          title="Archive the active programme first"
          confirmLabel={null}
          cancelLabel="Got it"
          error={error}
          onConfirm={closeDialog}
          onCancel={closeDialog}
        >
          <p>
            Only one programme can be active at a time, and <strong className="break-words text-fg">{blocker.name}</strong> is active right now.
            To activate <strong className="break-words text-fg">{name}</strong>, archive {blocker.name} first. Ritma never archives a programme for you.
          </p>
          <p>
            <Link href={`/programmes/${blocker.id}`} className="text-accent underline underline-offset-2">
              Open {blocker.name}
            </Link>{" "}
            to archive it.
          </p>
        </ConfirmDialog>
      ) : null}
      {dialog === "activate" && !blocker ? (
        <ConfirmDialog
          title={`Activate “${name}”?`}
          confirmLabel="Activate"
          busy={busy}
          error={error}
          onConfirm={() => void run("activate", () => activateProgramme(programme.id), "activated")}
          onCancel={closeDialog}
        >
          <p>This becomes your active programme. Today&rsquo;s workout and your weekly overview will follow its schedule.</p>
          <p>Only one programme can be active at a time. To switch to another later, you will need to archive this one first.</p>
        </ConfirmDialog>
      ) : null}
      {dialog === "archive" ? (
        <ConfirmDialog
          title={`Archive “${name}”?`}
          confirmLabel="Archive"
          busy={busy}
          error={error}
          onConfirm={() => void run("archive", () => archiveProgramme(programme.id), "archived")}
          onCancel={closeDialog}
        >
          <p>This deactivates the programme: you will have no active programme, so nothing is scheduled on your dashboard until you activate another one.</p>
          <p>
            Archiving can&rsquo;t be undone. An archived programme can&rsquo;t be activated or edited again, but you can still view it, and your workout history is kept.
          </p>
        </ConfirmDialog>
      ) : null}
      {dialog === "delete" ? (
        <ConfirmDialog
          title={`Delete “${name}”?`}
          confirmLabel="Delete programme"
          tone="danger"
          busy={busy}
          error={error}
          onConfirm={() => void run("delete", () => deleteProgramme(programme.id), "deleted")}
          onCancel={closeDialog}
        >
          <p>The programme and its weekly schedule will be removed for good.</p>
          <p>Your workout history is not touched. Workouts you did from this programme stay in your history, but they will no longer be linked to it.</p>
        </ConfirmDialog>
      ) : null}
    </>
  );
}
