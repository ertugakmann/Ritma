"use client";

import { useId, useState, type ComponentPropsWithoutRef, type ReactNode } from "react";
import { Eye, EyeOff, Loader2 } from "lucide-react";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/cn";

const inputClass =
  "block min-h-12 w-full rounded-control border bg-surface-raised px-3.5 text-base text-fg placeholder:text-fg-subtle disabled:opacity-60";

export function AuthCard({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <Card className="animate-fade-up p-5 sm:p-7">
      <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
      <p className="mt-1 mb-6 text-sm text-fg-muted">{description}</p>
      {children}
    </Card>
  );
}

/** Form-level error. role="alert" makes screen readers announce it. */
export function FormMessage({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" className="rounded-control bg-danger-soft px-3.5 py-3 text-sm text-danger">
      {message}
    </p>
  );
}

interface FieldProps extends Omit<ComponentPropsWithoutRef<"input">, "id"> {
  label: string;
  error?: string;
}

function Field({ label, error, children }: { label: string; error?: string; children: (ids: { id: string; describedBy?: string }) => ReactNode }) {
  const id = useId();
  const errorId = `${id}-error`;
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      {children({ id, describedBy: error ? errorId : undefined })}
      {error ? (
        <p id={errorId} className="text-sm text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export function TextField({ label, error, className, ...props }: FieldProps) {
  return (
    <Field label={label} error={error}>
      {({ id, describedBy }) => (
        <input
          id={id}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={cn(inputClass, error ? "border-danger" : "border-border-strong", className)}
          {...props}
        />
      )}
    </Field>
  );
}

export function PasswordField({ label, error, className, ...props }: FieldProps) {
  const [visible, setVisible] = useState(false);
  return (
    <Field label={label} error={error}>
      {({ id, describedBy }) => (
        <div className="relative">
          <input
            id={id}
            type={visible ? "text" : "password"}
            aria-invalid={error ? true : undefined}
            aria-describedby={describedBy}
            className={cn(inputClass, "pr-12", error ? "border-danger" : "border-border-strong", className)}
            {...props}
          />
          <button
            type="button"
            onClick={() => setVisible((v) => !v)}
            aria-pressed={visible}
            aria-label={`Show ${label.toLowerCase()}`}
            className="absolute inset-y-0 right-0 grid w-12 place-items-center rounded-control text-fg-muted hover:text-fg"
          >
            {visible ? <EyeOff className="size-[18px]" aria-hidden="true" /> : <Eye className="size-[18px]" aria-hidden="true" />}
          </button>
        </div>
      )}
    </Field>
  );
}

export function SelectField({
  label,
  error,
  className,
  children,
  ...props
}: Omit<ComponentPropsWithoutRef<"select">, "id"> & { label: string; error?: string }) {
  return (
    <Field label={label} error={error}>
      {({ id, describedBy }) => (
        <select
          id={id}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={cn(inputClass, error ? "border-danger" : "border-border-strong", className)}
          {...props}
        >
          {children}
        </select>
      )}
    </Field>
  );
}

export function SubmitButton({
  busy,
  children,
  busyText,
}: {
  busy: boolean;
  children: ReactNode;
  busyText: string;
}) {
  return (
    <button
      type="submit"
      disabled={busy}
      className="inline-flex min-h-12 items-center justify-center gap-2 rounded-control bg-accent px-5 text-base font-semibold text-accent-fg transition hover:brightness-110 active:scale-[0.99] disabled:opacity-70"
    >
      {busy ? <Loader2 className="size-4 animate-spin" aria-hidden="true" /> : null}
      {busy ? busyText : children}
    </button>
  );
}
