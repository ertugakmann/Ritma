import type { ComponentPropsWithRef } from "react";
import { cn } from "@/lib/cn";

type Variant = "primary" | "secondary" | "danger";

const variants: Record<Variant, string> = {
  primary: "bg-accent text-accent-fg hover:brightness-110 active:brightness-95 font-semibold",
  secondary: "border border-border-strong bg-surface-raised text-fg hover:bg-border font-medium",
  danger: "border border-danger/40 bg-danger-soft text-danger hover:bg-danger/20 font-medium",
};

interface ButtonProps extends ComponentPropsWithRef<"button"> {
  variant?: Variant;
  /** "sm" is still a 40px target; the default is 48px like ButtonLink. */
  size?: "md" | "sm";
}

/**
 * A button styled like ButtonLink. Disabled ones keep their layout and ignore clicks. Use
 * `aria-disabled` rather than `disabled` for a button that must keep keyboard focus while busy:
 * a disabled button loses focus, an aria-disabled one does not (its handler must then ignore the press).
 */
export function Button({ variant = "primary", size = "md", className, type = "button", ...props }: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-control text-base transition active:scale-[0.99] disabled:pointer-events-none disabled:opacity-50 aria-disabled:pointer-events-none aria-disabled:opacity-50",
        size === "md" ? "min-h-12 px-5" : "min-h-10 px-3.5 text-sm",
        variants[variant],
        className,
      )}
      {...props}
    />
  );
}
