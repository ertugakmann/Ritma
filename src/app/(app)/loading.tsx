function SkeletonCard({ className }: { className?: string }) {
  return (
    <div
      className={`animate-pulse-soft rounded-card border border-border bg-surface ${className ?? ""}`}
    />
  );
}

export default function Loading() {
  return (
    <div role="status" aria-label="Loading" className="grid gap-4 lg:grid-cols-5 lg:gap-5">
      <SkeletonCard className="h-44 lg:col-span-5" />
      <SkeletonCard className="h-96 lg:col-span-3" />
      <SkeletonCard className="h-96 lg:col-span-2" />
    </div>
  );
}
