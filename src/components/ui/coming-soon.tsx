import { Hammer } from "lucide-react";
import { Badge } from "./badge";
import { Card } from "./card";
import { PageHeading } from "./page-heading";

/** Shared body for sections that exist in navigation but are not built yet. */
export function ComingSoon({
  title,
  description,
}: {
  title: string;
  description: string;
}) {
  return (
    <>
      <PageHeading title={title} badge={<Badge>Planned</Badge>} />
      <Card aria-label={`${title} — not built yet`}>
        <div className="flex flex-col items-center gap-3 py-10 text-center">
          <Hammer className="size-6 text-fg-subtle" aria-hidden="true" />
          <p className="max-w-sm text-sm text-fg-muted">{description}</p>
        </div>
      </Card>
    </>
  );
}
