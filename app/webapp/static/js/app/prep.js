/* task-os — a label's prep as a pane: routing, open and hide. A pane without
 * a tab, like the Done journal, reached from a list filtered to one label and
 * from Settings → Labels. js/prep/view.js draws it; each function takes the
 * app composer's `app` first.
 *
 *   #prep/<label id>                  the board (the run sheet on a phone)
 *   #prep/<label id>/walk             the walk-through
 *   …/task/<task id>                  either one, with the drawer open on a task
 */

'use strict';

import { mountPrep } from '../prep/view.js';

export const PREP_HASH = /^#prep\/(\d+)(\/walk)?(?:\/task\/\d+)?$/;

let view = null;   // the one mounted prep view, made on first open

function current(app) { return app.state.prep || null; }

export function prepOpen(app) { return current(app) != null; }

/** The hash of the pane over the tabs, if any — what a task opened from it
 *  hangs `/task/<id>` on, and what closing that task goes back to. */
export function paneHash(app) {
  const p = current(app);
  if (p) return '#prep/' + p.labelId + (p.walk ? '/walk' : '');
  return app.state.journal.open ? '#journal' : '';
}

export function taskHash(app, id) {
  const base = app.paneHash();
  return (base ? base + '/' : '#') + 'task/' + id;
}

/** Follow the hash: open the prep it names (or switch board ↔ walk), or
 *  leave an open one when the hash no longer names it. */
export function routePrep(app) {
  const m = PREP_HASH.exec(location.hash || '');
  if (m) { openPrep(app, Number(m[1]), Boolean(m[2])); return; }
  if (!prepOpen(app)) return;
  app.hidePrep();
  if (app.nav) app.nav.setTab(app.state.tab);
}

function openPrep(app, labelId, walk) {
  const was = current(app);
  if (was && was.labelId === labelId && was.walk === walk) return;
  app.hideSettings();
  app.hideJournal();
  if (app.time) app.time.hide();
  if (!view) view = mountPrep(app.els.prepHost, { onOpenTask: app.openTask, onHead: app.setHeadTitle });
  app.state.prep = { labelId: labelId, walk: walk };
  if (!was) {
    if (app.nav) app.nav.setTab(null);
    document.querySelectorAll('main.app > .pane').forEach(function (p) { p.hidden = p !== app.els.panePrep; });
    window.scrollTo(0, 0);
    app.usage.trackView('prep');
    app.dropPreselected();
  }
  app.renderHeadStatus();
  view.show(labelId, walk);
}

export function hidePrep(app) {
  if (!prepOpen(app)) return;
  app.state.prep = null;
  app.els.panePrep.hidden = true;
  if (view) view.hide();
  if (PREP_HASH.test(location.hash)) history.replaceState(null, '', location.pathname + location.search);
}

/** After any write elsewhere (the drawer closing a task, a label taken off):
 *  the prep re-reads, so a task that left the label drops out. */
export function refreshPrep(app) {
  if (prepOpen(app) && view) view.reload();
}
