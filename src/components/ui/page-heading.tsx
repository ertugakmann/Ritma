import type { ReactNode } from "react";

export function PageHeading({
  title,
  description,
  badge,
}: {
  title: string;
  description?: string;
  badge?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-col gap-2">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{title}</h1>
        {badge}
      </div>
      {description ? (
        <p className="max-w-prose text-sm text-fg-muted">{description}</p>
      ) : null}
    </div>
  );
}
