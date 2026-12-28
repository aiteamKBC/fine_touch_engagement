/** Draft recovery store of the sales workspace (B043 / T031): owner, age and sign-out rules. */
import { beforeEach, describe, expect, it } from "vitest";

import {
  clearAllDrafts,
  clearDraft,
  DRAFT_MAX_AGE_MS,
  readDraft,
  saveDraft,
} from "./workspaceDraft";

const NOW = 1_800_000_000_000;

beforeEach(() => window.sessionStorage.clear());

describe("workspace draft store", () => {
  it("returns the employee's own draft with its request key", () => {
    saveDraft("u-1", "key-1", { notes: "dark wood" }, NOW);
    expect(readDraft<{ notes: string }>("u-1", NOW + 1000)).toMatchObject({
      userId: "u-1",
      requestKey: "key-1",
      draft: { notes: "dark wood" },
    });
    expect(window.localStorage.length).toBe(0);
  });

  it("removes drafts of other accounts when read", () => {
    saveDraft("u-2", "key-2", { notes: "other" }, NOW);
    expect(readDraft("u-1", NOW)).toBeNull();
    expect(window.sessionStorage.length).toBe(0);
  });

  it("discards stale, future-dated, tampered and unreadable drafts", () => {
    saveDraft("u-1", "key-1", { notes: "old" }, NOW);
    expect(readDraft("u-1", NOW + DRAFT_MAX_AGE_MS + 1)).toBeNull();
    saveDraft("u-1", "key-1", { notes: "future" }, NOW + 60_000);
    expect(readDraft("u-1", NOW)).toBeNull();
    window.sessionStorage.setItem(
      "ftec.salesWorkspace.draft.u-1",
      JSON.stringify({ v: 1, userId: "u-2", savedAt: NOW, requestKey: "k", draft: {} }),
    );
    expect(readDraft("u-1", NOW)).toBeNull();
    window.sessionStorage.setItem("ftec.salesWorkspace.draft.u-1", "{not json");
    expect(readDraft("u-1", NOW)).toBeNull();
    expect(window.sessionStorage.length).toBe(0);
  });

  it("clears one draft, or every draft on sign-out", () => {
    saveDraft("u-1", "k1", {}, NOW);
    clearDraft("u-1");
    expect(readDraft("u-1", NOW)).toBeNull();
    saveDraft("u-1", "k1", {}, NOW);
    saveDraft("u-2", "k2", {}, NOW);
    window.sessionStorage.setItem("unrelated", "kept");
    clearAllDrafts();
    expect(window.sessionStorage.length).toBe(1);
    expect(window.sessionStorage.getItem("unrelated")).toBe("kept");
  });
});
