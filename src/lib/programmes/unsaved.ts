/**
 * Deciding whether a click should be held back while the editor has unsaved changes. Pure, so it
 * can be tested without a browser: the component passes in what it read from the DOM event.
 */

export interface ClickInfo {
  /** 0 = the main (left) button. */
  button: number;
  metaKey: boolean;
  ctrlKey: boolean;
  shiftKey: boolean;
  altKey: boolean;
  defaultPrevented: boolean;
}

export interface AnchorInfo {
  /** The resolved absolute URL (anchor.href). */
  href: string;
  target: string;
  download: boolean;
}

export interface LocationInfo {
  origin: string;
  pathname: string;
  search: string;
}

/**
 * The in-app path ("/progress?x=1#top") a plain click on this link would navigate to, or null when
 * the click is not a navigation that would leave the editor: another mouse button or a modified
 * click (new tab), a link that opens elsewhere or downloads, another site, or the same page.
 */
export function leavingPath(click: ClickInfo, anchor: AnchorInfo, here: LocationInfo): string | null {
  if (click.defaultPrevented || click.button !== 0) return null;
  if (click.metaKey || click.ctrlKey || click.shiftKey || click.altKey) return null;
  if (anchor.download || (anchor.target !== "" && anchor.target !== "_self")) return null;
  let url: URL;
  try {
    url = new URL(anchor.href);
  } catch {
    return null;
  }
  if (url.origin !== here.origin) return null;
  if (url.pathname === here.pathname && url.search === here.search) return null; // same page (maybe a #hash)
  return `${url.pathname}${url.search}${url.hash}`;
}
