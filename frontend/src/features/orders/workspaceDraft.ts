/**
 * Recovery of an unfinished sales-workspace conversation (B043 / T031 §8).
 *
 * The draft lives in the tab's sessionStorage (it survives a refresh and the browser's own
 * session restore after a crash, and is gone when the tab is closed), under a key of the signed-in
 * employee. It is never shown to another account: a draft of another user found in the tab is
 * removed, a draft older than DRAFT_MAX_AGE_MS is discarded, and signing out removes every draft.
 * The draft keeps its request key, so saving a recovered draft whose save already reached the
 * server returns that saved record instead of creating a second one. Nothing is sent anywhere.
 */
const PREFIX = "ftec.salesWorkspace.draft.";
const VERSION = 1;
/** A conversation not resumed within a working day is stale. */
export const DRAFT_MAX_AGE_MS = 12 * 60 * 60 * 1000;

export interface StoredDraft<T> {
  v: typeof VERSION;
  userId: string;
  savedAt: number;
  requestKey: string;
  draft: T;
}

function store(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

function keys(storage: Storage): string[] {
  const found: string[] = [];
  for (let i = 0; i < storage.length; i += 1) {
    const key = storage.key(i);
    if (key?.startsWith(PREFIX)) found.push(key);
  }
  return found;
}

export function saveDraft<T>(userId: string, requestKey: string, draft: T, now = Date.now()) {
  const entry: StoredDraft<T> = { v: VERSION, userId, savedAt: now, requestKey, draft };
  try {
    store()?.setItem(PREFIX + userId, JSON.stringify(entry));
  } catch {
    // Storage full or disabled: recovery is a convenience, the leave warning still applies.
  }
}

/** The employee's own recoverable draft, or null. Drafts of other accounts are removed. */
export function readDraft<T extends object>(
  userId: string,
  now = Date.now(),
): StoredDraft<T> | null {
  const storage = store();
  if (!storage || !userId) return null;
  for (const key of keys(storage)) {
    if (key !== PREFIX + userId) storage.removeItem(key);
  }
  const raw = storage.getItem(PREFIX + userId);
  if (!raw) return null;
  try {
    const entry = JSON.parse(raw) as Partial<StoredDraft<T>>;
    const valid =
      entry.v === VERSION &&
      entry.userId === userId &&
      typeof entry.savedAt === "number" &&
      typeof entry.requestKey === "string" &&
      entry.requestKey.length > 0 &&
      typeof entry.draft === "object" &&
      entry.draft !== null &&
      now - entry.savedAt >= 0 &&
      now - entry.savedAt <= DRAFT_MAX_AGE_MS;
    if (valid) return entry as StoredDraft<T>;
  } catch {
    // Unreadable: discarded below.
  }
  storage.removeItem(PREFIX + userId);
  return null;
}

export function clearDraft(userId: string | null | undefined) {
  if (!userId) return;
  try {
    store()?.removeItem(PREFIX + userId);
  } catch {
    // Nothing to clear.
  }
}

/** Every workspace draft in this tab (on sign-out). */
export function clearAllDrafts() {
  const storage = store();
  if (!storage) return;
  for (const key of keys(storage)) storage.removeItem(key);
}
