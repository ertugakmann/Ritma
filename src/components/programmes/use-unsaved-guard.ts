"use client";

import { useRouter } from "next/navigation";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { leavingPath } from "@/lib/programmes/unsaved";

/** What the user was about to do when the guard held them back. */
export type PendingLeave = { kind: "link"; path: string } | { kind: "back" };

/**
 * Warns before unsaved changes are thrown away while `dirty` is true.
 *
 * - Closing or reloading the tab: the browser's own "leave site?" prompt.
 * - A click on any in-app link: held back; `pending` says where it was going.
 * - The browser's Back button: while dirty, one extra history entry (same URL) is kept on top, so
 *   Back only pops that entry and the page stays put; `pending` is then `{ kind: "back" }`.
 *   When the changes are saved or discarded the extra entry is removed again.
 *
 * The screen shows its own question and then calls `leave()` or `stay()`.
 */
export function useUnsavedChangesGuard(dirty: boolean) {
  const router = useRouter();
  const [pending, setPending] = useState<PendingLeave | null>(null);
  /** True while the extra history entry is on top of the real one. */
  const extraEntry = useRef(false);
  const unmounting = useRef(false);

  useLayoutEffect(() => {
    unmounting.current = false;
    return () => {
      unmounting.current = true;
    };
  }, []);

  useEffect(() => {
    if (!dirty) return;

    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = ""; // some browsers only prompt when this is set
    };
    const onClick = (event: MouseEvent) => {
      const anchor = event.target instanceof Element ? event.target.closest("a[href]") : null;
      if (!(anchor instanceof HTMLAnchorElement)) return;
      const path = leavingPath(
        event,
        { href: anchor.href, target: anchor.target, download: anchor.hasAttribute("download") },
        { origin: window.location.origin, pathname: window.location.pathname, search: window.location.search },
      );
      if (path === null) return;
      // Capture phase on the document: runs before the link's own handler, which never sees the click.
      event.preventDefault();
      event.stopPropagation();
      setPending({ kind: "link", path });
    };
    const onPopState = () => {
      if (!extraEntry.current) return; // not ours (e.g. the pop that removes the extra entry)
      extraEntry.current = false; // Back just consumed it: we are on the real entry again
      setPending({ kind: "back" });
    };

    // Same URL and same state object, so the router sees nothing change.
    window.history.pushState(window.history.state, "", window.location.href);
    extraEntry.current = true;
    window.addEventListener("beforeunload", onBeforeUnload);
    document.addEventListener("click", onClick, true);
    window.addEventListener("popstate", onPopState);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      document.removeEventListener("click", onClick, true);
      window.removeEventListener("popstate", onPopState);
      // Saved or discarded while the page stays: take the extra entry off so Back works as usual.
      if (extraEntry.current && !unmounting.current) {
        extraEntry.current = false;
        window.history.back();
      }
    };
  }, [dirty]);

  return {
    pending,
    /** Goes where the held-back action was going, discarding the changes. */
    leave() {
      const current = pending;
      setPending(null);
      if (current === null) return;
      if (current.kind === "back") {
        window.history.back(); // the extra entry is already gone, so this is the real Back
        return;
      }
      if (extraEntry.current) {
        // Remove the extra entry first, so history does not keep the same page twice, then go on.
        extraEntry.current = false;
        const go = () => {
          window.removeEventListener("popstate", go);
          router.push(current.path);
        };
        window.addEventListener("popstate", go);
        window.history.back();
        return;
      }
      router.push(current.path);
    },
    /** Stays on the page. */
    stay() {
      if (pending?.kind === "back" && !extraEntry.current) {
        window.history.pushState(window.history.state, "", window.location.href);
        extraEntry.current = true;
      }
      setPending(null);
    },
  };
}
