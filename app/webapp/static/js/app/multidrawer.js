/* task-os — when two or more tasks are ticked on a wide screen, the drawer's
 * panel shows them together (js/drawer/multi.js) and writes to all of them.
 * Unlike the Select bar's actions, a write here keeps the ticks, so several
 * fields can be set one after another. Takes the app composer's `app` first. */

'use strict';

import { failedOf, failureText } from '../actions/actions.js';
import { api } from '../shared/api.js';
import { renderMulti } from '../drawer/multi.js';
import { parentTargets } from '../drawer/parentpick.js';
import * as selection from '../rows/selection.js';
import { toast } from '../ui/toast.js';
import { Status } from '../tasks/status.js';

// The drawer's own desktop breakpoint (styles/drawer.css).
const WIDE = window.matchMedia('(min-width: 1024px)');
// The fields /api/tasks/bulk takes; the rest are written task by task.
const BULK = ['status', 'due', 'starts', 'priority', 'owner'];

let painted = null;   // the signature of what is on screen; null = not showing
let draft = {};       // the unsent comment and link

function ticked(app) {
  if (!WIDE.matches || !selection.isActive() || app.state.settingsOpen || app.state.journal.open || app.prepOpen()) return [];
  const byId = new Map(app.state.items.map(function (t) { return [t.id, t]; }));
  return selection.selectedIds().map(function (id) { return byId.get(id); }).filter(Boolean);
}

/** A text box inside the panel holding something not yet committed. */
function typing(el) {
  const a = document.activeElement;
  return !!a && el.contains(a) && a.matches('input, textarea') && a.value !== a.defaultValue;
}

function leave(app) {
  if (painted == null) return;
  painted = null;
  draft = {};
  const el = app.els.drawer;
  if (!el.querySelector('.drawer-multi')) return;   // a task opened over it owns the panel now
  el.hidden = true;
  el.innerHTML = '';
  delete document.body.dataset.drawer;
  app.restoreDrawer();
}

/** Show, repaint or put away the multi drawer to match the selection. */
export function syncMultiDrawer(app) {
  const tasks = ticked(app);
  if (tasks.length < 2) { leave(app); return; }
  const el = app.els.drawer;
  const signature = JSON.stringify([tasks, app.state.members, app.state.people]);
  if (signature === painted && el.querySelector('.drawer-multi')) return;
  if (painted != null && typing(el)) return;
  if (app.drawer.currentId() != null) app.drawer.close();
  painted = signature;
  renderMulti(el, context(app, tasks));
  el.hidden = false;
  document.body.dataset.drawer = 'open';
}

/** The parents every ticked task may take: none of them, nor anything below one. */
function targetsFor(app, ids) {
  return ids.map(function (id) { return parentTargets(app.state.tree, id); })
    .reduce(function (a, b) {
      const ok = new Set(b.map(function (p) { return p.id; }));
      return a.filter(function (p) { return ok.has(p.id); });
    })
    .filter(function (p) { return ids.indexOf(p.id) < 0; });
}

/** Run `one(id)` for every ticked task, then say how it went and repaint. */
async function writeAll(app, ids, one, done) {
  const el = app.els.drawer;
  el.inert = true;
  const results = [];
  try {
    for (const id of ids) {
      try { await one(id); results.push({ id: id, ok: true }); }
      catch (err) { results.push({ id: id, ok: false, error: { message: err.message || 'failed' } }); }
    }
    report(results, done);
    painted = '';
    await app.refreshAll();
  } finally {
    el.inert = false;
  }
  return !failedOf(results).length;
}

function report(results, done) {
  const failed = failedOf(results);
  const ok = results.length - failed.length;
  if (failed.length) toast(failureText(ok, done, failed), 'error');
  else toast(ok + ' tasks ' + done, 'success');
}

async function patchAll(app, ids, changes) {
  const fields = Object.keys(changes);
  if (!fields.every(function (f) { return BULK.indexOf(f) >= 0; })) {
    await writeAll(app, ids, function (id) { return api('/api/tasks/' + id, { method: 'PATCH', body: changes }); }, 'updated');
    return;
  }
  const el = app.els.drawer;
  el.inert = true;
  try {
    const res = await api('/api/tasks/bulk', { method: 'POST', body: Object.assign({ ids: ids }, changes) });
    report(res.results, 'updated');
  } catch (err) {
    toast(err.message || 'Bulk change failed', 'error');
  } finally {
    el.inert = false;
  }
  painted = '';
  await app.refreshAll();
}

function context(app, tasks) {
  const ids = tasks.map(function (t) { return t.id; });
  const send = async function (path, body, done, names) {
    const ok = await writeAll(app, ids, function (id) {
      return api('/api/tasks/' + id + path, { method: 'POST', body: body });
    }, done);
    // a failure keeps the text, so a retry is one click
    if (!ok) return;
    names.forEach(function (n) { delete draft[n]; });
    painted = '';
    syncMultiDrawer(app);
  };
  return {
    tasks: tasks,
    members: app.state.members || [],
    people: app.state.people || [],
    targets: targetsFor(app, ids),
    draft: draft,
    patch: function (changes) { return patchAll(app, ids, changes); },
    // Done rolls a recurring task forward, as on the single drawer.
    setStatus: function (status) { return patchAll(app, ids, { status: status === Status.DONE ? 'complete' : status }); },
    move: function (parentId) {
      return writeAll(app, ids, function (id) {
        return api('/api/tasks/' + id + '/move', { method: 'POST', body: { parent_id: parentId } });
      }, 'moved');
    },
    onLabels: function () { app.bulkLabels(); },
    addComment: function (body) { return send('/comments', { body: body, origin: 'ui' }, 'commented on', ['comment']); },
    addLink: function (link) { return send('/links', link, 'linked', ['url', 'label']); },
    onClose: function () { selection.setActive(false); },
  };
}
