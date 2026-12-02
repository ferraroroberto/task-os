/* task-os — the last good boot read, kept on this device.
 *
 * A relaunch spends most of its time waiting for the boot reads (the open
 * tree, the shared list, today's calendar) while the page itself is ready in
 * well under a quarter second. So the reads are saved here after every
 * successful load and drawn first on the next open; the network's answer then
 * replaces them through the one render path, so nothing here ever decides what
 * is true.
 *
 * A saved read is used only when it answers the question the page is asking
 * now: the same build (the `?v=` fleet hash stamped on this module's own URL, so
 * a changed row shape is never drawn by new code), the same day (Today's
 * horizons and "done today" are relative to it) and the same list request.
 * Signing out, or a 401, deletes it — a device someone else signs in on never
 * paints the previous person's tasks.
 *
 * Pure functions over a Storage handed in, so the unit tier can drive them
 * under node; app.js owns when they run.
 */

'use strict';

export const SNAPSHOT_KEY = 'task-os.snapshot';

// A large install's list could crowd the device's quota (~5 MB of UTF-16): past
// this many characters the read is simply not kept, and the next open waits for
// the network as it always did.
const MAX_CHARS = 1500000;

const FIELDS = ['key', 'stamp', 'viewer', 'members', 'onPc', 'people', 'projects', 'tree', 'items', 'total', 'calendar'];

/** The build this module was served from: the `v` stamp on its URL, '' unstamped. */
export function buildStamp(url) {
  try { return new URL(url).searchParams.get('v') || ''; } catch (_) { return ''; }
}

/** What the saved lists answer: the day and the exact `/api/tasks` parameters. */
export function snapshotKey(params, day) {
  return JSON.stringify([day, params]);
}

/** Keep one read. `data` carries the state's fields; returns whether it was kept. */
export function saveSnapshot(storage, stamp, key, data) {
  if (!storage) return false;
  try {
    const text = JSON.stringify(Object.assign({}, data, { key: key, stamp: stamp }));
    if (text.length > MAX_CHARS) { storage.removeItem(SNAPSHOT_KEY); return false; }
    storage.setItem(SNAPSHOT_KEY, text);
    return true;
  } catch (_) {
    // over quota or private mode: drop a stale copy rather than keep one that no longer matches
    try { storage.removeItem(SNAPSHOT_KEY); } catch (__) { /* nothing to do */ }
    return false;
  }
}

/** The saved read for this build, or null: absent, unparsable, another build, or malformed. */
export function readSnapshot(storage, stamp) {
  if (!storage) return null;
  let snap;
  try { snap = JSON.parse(storage.getItem(SNAPSHOT_KEY) || 'null'); } catch (_) { return null; }
  if (!snap || typeof snap !== 'object' || snap.stamp !== stamp) return null;
  if (!FIELDS.every(function (f) { return f in snap; })) return null;
  if (!Array.isArray(snap.items) || !Array.isArray(snap.tree) || !Array.isArray(snap.projects)
    || !Array.isArray(snap.members) || !Array.isArray(snap.people) || !(snap.total > 0)) return null;
  return snap;
}

export function clearSnapshot(storage) {
  try { if (storage) storage.removeItem(SNAPSHOT_KEY); } catch (_) { /* private mode */ }
}
