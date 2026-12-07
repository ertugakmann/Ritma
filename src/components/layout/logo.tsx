import Link from "next/link";

/** Three bars of differing height: a rhythm mark. Mirrors the app icons. */
function LogoMark() {
  return (
    <svg viewBox="0 0 24 24" className="size-7" aria-hidden="true">
      <rect width="24" height="24" rx="6" className="fill-surface-raised" />
      <rect x="5.5" y="10" width="3" height="8" rx="1.5" className="fill-accent" />
      <rect x="10.5" y="6" width="3" height="12" rx="1.5" className="fill-accent" />
      <rect x="15.5" y="8.5" width="3" height="9.5" rx="1.5" className="fill-accent" />
    </svg>
  );
}

export function Logo() {
  return (
    <Link
      href="/"
      className="flex items-center gap-2.5 rounded-control text-base font-semibold tracking-tight"
      aria-label="Ritma home"
    >
      <LogoMark />
      Ritma
    </Link>
  );
}
