"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { createProgramme, MAX_NAME_LENGTH } from "@/lib/api/programmes";
import { useAuth } from "@/lib/auth/auth-context";
import { parseName } from "@/lib/programmes/names";
import { performProgrammeAction } from "@/lib/programmes/perform";
import { createLock } from "@/lib/workout/lock";

/**
 * Names a new programme and creates it as a draft, then opens it so its schedule can be built.
 * The name is checked before sending, the button ignores presses while the request runs, and a
 * failure keeps what was typed.
 */
export function CreateProgrammeForm({ onCancel, onCreated }: { onCancel: () => void; onCreated: () => void }) {
  const router = useRouter();
  const { refreshAuth } = useAuth();
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [lock] = useState(createLock);
  const created = useRef(false); // set once the programme exists, while the page is changing
  const [name, setName] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    input.current?.focus();
  }, []);

  async function submit() {
    if (lock.busy || created.current) return; // a second press while it runs, or once it exists, does nothing
    const parsed = parseName(name, "programme name");
    if (!parsed.ok) {
      setFieldError(parsed.message);
      input.current?.focus();
      return;
    }
    setFieldError(null);
    setNotice(null);
    setSaving(true);
    const outcome = await performProgrammeAction(lock, "create", () => createProgramme(parsed.value));
    if (outcome.kind === "done") {
      created.current = true;
      router.push(`/programmes/${outcome.value.id}`);
      onCreated(); // the router keeps this page alive behind the new one: don't leave the form open on it
      return;
    }
    if (outcome.kind === "failed") {
      if (outcome.failure.field === "name") setFieldError(outcome.failure.message);
      else setNotice(outcome.failure.message);
      if (outcome.failure.unauthorized) await refreshAuth();
    }
    setSaving(false);
  }

  const describedBy = [fieldError ? `${id}-error` : null, `${id}-hint`].filter(Boolean).join(" ");
  return (
    <Card aria-labelledby={`${id}-heading`} className="animate-fade-up">
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
        className="flex flex-col gap-3"
      >
        <h2 id={`${id}-heading`} className="text-sm font-medium text-fg-muted">
          New programme
        </h2>
        <div>
          <label htmlFor={`${id}-name`} className="mb-1.5 block text-sm font-medium">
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
              setFieldError(null);
            }}
            aria-invalid={fieldError ? true : undefined}
            aria-describedby={describedBy}
            placeholder="e.g. Push Pull Legs"
            className="block min-h-12 w-full rounded-control border border-border-strong bg-surface-raised px-3 text-base text-fg placeholder:text-fg-subtle aria-invalid:border-danger"
          />
          <p id={`${id}-hint`} className="mt-1.5 text-xs text-fg-subtle">
            Up to {MAX_NAME_LENGTH} characters. It starts as a draft: you add its weekly schedule next, then activate it.
          </p>
          {fieldError ? (
            <p id={`${id}-error`} role="alert" className="mt-1.5 text-sm text-danger">
              {fieldError}
            </p>
          ) : null}
        </div>
        {notice ? (
          <p role="alert" className="rounded-control bg-danger-soft px-3.5 py-3 text-sm text-danger">
            {notice}
          </p>
        ) : null}
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button variant="secondary" onClick={() => !saving && onCancel()} aria-disabled={saving || undefined}>
            Cancel
          </Button>
          <Button type="submit" aria-disabled={saving || undefined}>
            {saving ? "Creating…" : "Create programme"}
          </Button>
        </div>
      </form>
    </Card>
  );
}
