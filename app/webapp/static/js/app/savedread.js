/* task-os — when the saved boot read is kept and when it is drawn.
 *
 * The storage rules themselves are js/app/snapshot.js; this part is the glue to
 * the app's state. Each function takes the app composer's `app` first.
 */

'use strict';

import { listParams } from '../filters/filters.js';
import { todayISO } from '../shared/format.js';
import { flattenOpen } from '../drawer/parentpick.js';
import { buildStamp, readSnapshot, saveSnapshot, snapshotKey } from './snapshot.js';

const BUILD = buildStamp(import.meta.url);
// A burst of edits (each one refreshes) writes the read once.
const KEEP_DELAY_MS = 400;

let keepTimer = null;

/** The device's storage, or null where reading it throws (private mode). */
function storage() {
  try { return window.localStorage; } catch (_) { return null; }
}

/** What the saved read answers: today and the list request the page makes now. */
function keyNow(app) {
  return snapshotKey(listParams(app.state.filters, app.whoseOwner()), todayISO());
}

/** Keep the lists just drawn for the next open. */
export function persistSnapshot(app) {
  const state = app.state;
  if (!state.total || keepTimer) return;
  keepTimer = setTimeout(function () {
    keepTimer = null;
    if (!state.total) return;
    saveSnapshot(storage(), BUILD, keyNow(app), {
      viewer: state.viewer, members: state.members, onPc: state.onPc, people: state.people,
      projects: state.projects, tree: state.tree, items: state.items, total: state.total, calendar: state.calendar,
    });
  }, KEEP_DELAY_MS);
}

/** Draw the last good read before the network answers; the live read replaces it.
 *  Used only when it answers this page's own request (same build, day and list
 *  parameters) — otherwise the page waits for the network as before. */
export function paintSnapshot(app) {
  const state = app.state;
  const snap = readSnapshot(storage(), BUILD);
  if (!snap) return;
  const before = { members: state.members, viewer: state.viewer, onPc: state.onPc };
  // whose tasks "mine" means is part of the request, so the saved viewer is tried first
  state.members = snap.members;
  state.viewer = snap.viewer;
  state.onPc = snap.onPc === true;
  if (keyNow(app) !== snap.key) { Object.assign(state, before); return; }
  state.people = snap.people;
  state.projects = snap.projects;
  state.tree = snap.tree;
  state.taskIndex = flattenOpen(state.tree);
  state.items = snap.items;
  state.total = snap.total;
  state.calendar = snap.calendar;
  app.renderAll();
}
