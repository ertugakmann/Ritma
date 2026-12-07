import type { ComponentPropsWithoutRef, ReactNode } from "react";
import { cn } from "@/lib/cn";

export function Card({
  className,
  ...props
}: ComponentPropsWithoutRef<"section">) {
  return (
    <section
      className={cn(
        "rounded-card border border-border bg-surface p-4 sm:p-5",
        className,
      )}
      {...props}
    />
  );
}

interface CardHeaderProps {
  id: string;
  title: string;
  /** Optional trailing element such as a badge or link. */
  action?: ReactNode;
}

/** Card heading. `id` is used by the parent section's `aria-labelledby`. */
export function CardHeader({ id, title, action }: CardHeaderProps) {
  return (
    <div className="mb-4 flex min-h-6 items-center justify-between gap-3">
      <h2 id={id} className="text-sm font-medium text-fg-muted">
        {title}
      </h2>
      {action}
    </div>
  );
}
