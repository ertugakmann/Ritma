"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/cn";
import { isActivePath, navItems } from "@/lib/navigation";

export function SidebarNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Primary">
      <ul className="flex flex-col gap-1">
        {navItems.map(({ href, label, icon: Icon }) => {
          const active = isActivePath(pathname, href);
          return (
            <li key={href}>
              <Link
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex min-h-10 items-center gap-3 rounded-control px-3 text-sm font-medium transition-colors",
                  active
                    ? "bg-surface-raised text-fg"
                    : "text-fg-muted hover:bg-surface hover:text-fg",
                )}
              >
                <Icon
                  className={cn("size-[18px]", active && "text-accent")}
                  aria-hidden="true"
                />
                {label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
