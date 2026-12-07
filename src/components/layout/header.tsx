import { Suspense } from "react";
import { UserRound } from "lucide-react";
import { Logo } from "./logo";
import { TodayDate, TodayDateFallback } from "./today-date";

export function Header() {
  return (
    <header className="sticky top-0 z-20 border-b border-border bg-canvas/90 backdrop-blur-md">
      <div className="mx-auto flex h-header max-w-6xl items-center gap-3 px-4 sm:px-6 lg:px-8">
        <div className="lg:hidden">
          <Logo />
        </div>
        {/* Right-aligned beside the avatar on mobile, left-aligned on desktop. */}
        <div className="max-lg:ml-auto lg:mr-auto">
          <Suspense fallback={<TodayDateFallback />}>
            <TodayDate />
          </Suspense>
        </div>
        <div
          role="img"
          aria-label="Profile placeholder"
          className="grid size-9 shrink-0 place-items-center rounded-full border border-border-strong bg-surface-raised text-fg-muted"
        >
          <UserRound className="size-[18px]" aria-hidden="true" />
        </div>
      </div>
    </header>
  );
}
