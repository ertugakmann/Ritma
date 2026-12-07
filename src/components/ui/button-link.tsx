import Link from "next/link";
import type { ComponentPropsWithoutRef } from "react";
import { cn } from "@/lib/cn";

type Variant = "primary" | "secondary";

const variants: Record<Variant, string> = {
  primary:
    "bg-accent text-accent-fg hover:brightness-110 active:brightness-95 font-semibold",
  secondary:
    "border border-border-strong bg-surface-raised text-fg hover:bg-border font-medium",
};

interface ButtonLinkProps extends ComponentPropsWithoutRef<typeof Link> {
  variant?: Variant;
}

/** A navigation link styled as a button, with a 48px minimum touch target. */
export function ButtonLink({
  variant = "primary",
  className,
  ...props
}: ButtonLinkProps) {
  return (
    <Link
      className={cn(
        "inline-flex min-h-12 items-center justify-center gap-2 rounded-control px-5 text-base transition active:scale-[0.99]",
        variants[variant],
        className,
      )}
      {...props}
    />
  );
}
