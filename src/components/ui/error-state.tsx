import { CloudOff } from "lucide-react";
import { describeLoadError } from "@/lib/api/load-error-message";

interface ErrorStateProps {
  /** Whatever the request threw. It is turned into a fixed sentence, never shown as is. */
  error: unknown;
  onRetry: () => void;
  /** A short row (text left, button right, no icon) that fits where a card section was. */
  compact?: boolean;
  /** What failed, e.g. "Training volume". Defaults to a generic title. */
  title?: string;
}

/**
 * Failed-to-load placeholder with a retry button. Same dashed frame as EmptyState, so it
 * can replace the content of a Card without changing its layout.
 */
export function ErrorState({ error, onRetry, compact = false, title = "Could not load this" }: ErrorStateProps) {
  if (compact) {
    return (
      <div
        role="alert"
        className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-0.5 max-[360px]:gap-x-3 rounded-control border border-dashed border-border px-3.5 py-3 text-left"
      >
        <p className="text-sm font-medium text-fg">{title}</p>
        <p className="text-xs text-fg-muted sm:text-sm">{describeLoadError(error)}</p>
        <button
          type="button"
          onClick={onRetry}
          className="row-span-2 col-start-2 row-start-1 inline-flex min-h-10 items-center justify-center rounded-control border border-border-strong bg-surface-raised px-4 max-[360px]:px-3 text-sm font-medium text-fg transition hover:bg-border active:scale-[0.99]"
        >
          Try again
        </button>
      </div>
    );
  }
  return (
    <div
      role="alert"
      className="flex flex-col items-center gap-2 rounded-control border border-dashed border-border px-4 py-8 text-center"
    >
      <div className="text-warning">
        <CloudOff className="size-5" aria-hidden="true" />
      </div>
      <p className="text-sm font-medium text-fg">{title}</p>
      <p className="max-w-xs text-sm text-fg-muted">{describeLoadError(error)}</p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-1 inline-flex min-h-12 items-center justify-center rounded-control border border-border-strong bg-surface-raised px-4 text-sm font-medium text-fg transition hover:bg-border active:scale-[0.99]"
      >
        Try again
      </button>
    </div>
  );
}
