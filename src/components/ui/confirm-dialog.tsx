"use client";

import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";

interface ConfirmDialogProps {
  title: string;
  children: ReactNode;
  /** The button that does it. Null when there is nothing to confirm (the dialog only explains). */
  confirmLabel: string | null;
  cancelLabel?: string;
  tone?: "primary" | "danger";
  /** The action is running: the confirm button ignores presses and the dialog can't be dismissed. */
  busy?: boolean;
  /** Why the last attempt failed. The dialog stays open so the user can retry or cancel. */
  error?: string | null;
  onConfirm: () => void;
  onCancel: () => void;
}

/**
 * A modal confirmation on the browser's own <dialog>: focus stays inside while it is open, Escape
 * closes it and the page behind is inert. Mount it only while it should show; when it goes away
 * focus returns to the control that opened it (if that is still on the page).
 */
export function ConfirmDialog({
  title,
  children,
  confirmLabel,
  cancelLabel = "Cancel",
  tone = "primary",
  busy = false,
  error = null,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();

  // Read while rendering, before the dialog takes focus: an effect would run twice under Strict
  // Mode and the second run would find focus already inside the dialog.
  const [opener] = useState(() => (typeof document !== "undefined" && document.activeElement instanceof HTMLElement ? document.activeElement : null));

  useEffect(() => {
    ref.current?.showModal();
    return () => {
      if (opener?.isConnected) opener.focus();
    };
  }, [opener]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={`${id}-title`}
      aria-describedby={`${id}-body`}
      onCancel={(event) => {
        event.preventDefault(); // Escape: let the parent decide, never close behind its back
        if (!busy) onCancel();
      }}
      className="m-auto w-[min(32rem,calc(100vw-2rem))] rounded-card border border-border-strong bg-surface p-5 text-fg backdrop:bg-black/60 sm:p-6"
    >
      <h2 id={`${id}-title`} className="text-lg font-semibold tracking-tight">
        {title}
      </h2>
      <div id={`${id}-body`} className="mt-3 flex flex-col gap-3 text-sm text-fg-muted">
        {children}
      </div>
      {error ? (
        <p role="alert" className="mt-4 rounded-control bg-danger-soft px-3.5 py-3 text-sm text-danger">
          {error}
        </p>
      ) : null}
      <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button variant="secondary" aria-disabled={busy || undefined} onClick={() => !busy && onCancel()}>
          {cancelLabel}
        </Button>
        {confirmLabel ? (
          <Button variant={tone} aria-disabled={busy || undefined} onClick={() => !busy && onConfirm()}>
            {busy ? "Working…" : confirmLabel}
          </Button>
        ) : null}
      </div>
    </dialog>
  );
}
