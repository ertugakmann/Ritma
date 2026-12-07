import { io } from "next/cache";

/**
 * Current date, rendered per request. `await io()` keeps the clock read out of
 * the prerendered shell, so the date is never stale. Render inside <Suspense>.
 */
export async function TodayDate() {
  await io();
  const now = new Date();
  const long = now.toLocaleDateString("en-GB", {
    weekday: "long",
    day: "numeric",
    month: "long",
  });
  const short = now.toLocaleDateString("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
  return (
    <time dateTime={now.toISOString().slice(0, 10)} className="text-sm text-fg-muted">
      <span className="hidden sm:inline">{long}</span>
      <span className="sm:hidden">{short}</span>
    </time>
  );
}

export function TodayDateFallback() {
  return <span className="block h-4 w-16 rounded bg-surface-raised sm:w-36" aria-hidden="true" />;
}
