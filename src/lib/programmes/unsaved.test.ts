import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { leavingPath } from "./unsaved.ts";
import type { ClickInfo } from "./unsaved.ts";

const here = { origin: "http://localhost:3000", pathname: "/programmes/4", search: "" };
const plain: ClickInfo = { button: 0, metaKey: false, ctrlKey: false, shiftKey: false, altKey: false, defaultPrevented: false };
const link = (href: string, over: Partial<{ target: string; download: boolean }> = {}) => ({ href, target: "", download: false, ...over });

describe("leavingPath", () => {
  it("returns the in-app path of a plain click on another page", () => {
    assert.equal(leavingPath(plain, link("http://localhost:3000/progress"), here), "/progress");
    assert.equal(leavingPath(plain, link("http://localhost:3000/programmes?x=1#top"), here), "/programmes?x=1#top");
  });

  it("ignores modified clicks and other buttons (they open elsewhere)", () => {
    for (const over of [{ metaKey: true }, { ctrlKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }, { button: 2 }]) {
      assert.equal(leavingPath({ ...plain, ...over }, link("http://localhost:3000/progress"), here), null);
    }
  });

  it("ignores a click something else already handled", () => {
    assert.equal(leavingPath({ ...plain, defaultPrevented: true }, link("http://localhost:3000/progress"), here), null);
  });

  it("ignores links that open in another tab, download, or go to another site", () => {
    assert.equal(leavingPath(plain, link("http://localhost:3000/progress", { target: "_blank" }), here), null);
    assert.equal(leavingPath(plain, link("http://localhost:3000/file.csv", { download: true }), here), null);
    assert.equal(leavingPath(plain, link("https://example.com/"), here), null);
  });

  it("treats _self like no target", () => {
    assert.equal(leavingPath(plain, link("http://localhost:3000/progress", { target: "_self" }), here), "/progress");
  });

  it("ignores a link to the page the editor is already on, including a #hash", () => {
    assert.equal(leavingPath(plain, link("http://localhost:3000/programmes/4"), here), null);
    assert.equal(leavingPath(plain, link("http://localhost:3000/programmes/4#main"), here), null);
  });

  it("does not throw on a malformed href", () => {
    assert.equal(leavingPath(plain, link("not a url"), here), null);
  });
});
