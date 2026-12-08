import type { Metadata } from "next";
import { ArrowLeft, FlaskConical } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { ButtonLink } from "@/components/ui/button-link";
import { Card } from "@/components/ui/card";
import { PageHeading } from "@/components/ui/page-heading";

export const metadata: Metadata = { title: "Start workout" };

export default function StartWorkoutPlaceholderPage() {
  return (
    <>
      <PageHeading title="Start workout" badge={<Badge tone="warning">Placeholder</Badge>} />
      <Card aria-label="Placeholder notice">
        <div className="flex flex-col items-start gap-4">
          <FlaskConical className="size-6 text-warning" aria-hidden="true" />
          <div className="flex flex-col gap-2">
            <p className="font-medium">Workout sessions aren&apos;t available yet.</p>
            <p className="max-w-prose text-sm text-fg-muted">
              This page stands in for the live workout screen. Nothing has been
              started or recorded. Logging sets and completing sessions arrive in a
              later phase.
            </p>
          </div>
          <ButtonLink href="/" variant="secondary">
            <ArrowLeft className="size-4" aria-hidden="true" />
            Back to dashboard
          </ButtonLink>
        </div>
      </Card>
    </>
  );
}
