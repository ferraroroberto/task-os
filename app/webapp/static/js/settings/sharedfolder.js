/* task-os — Settings → Shared folder: the group that is there only while the opt-in
 * block (src/features.py `team_sync`) is on.
 *
 *   Folder and sync   the shared folder, this copy's name and how often to check;
 *                     what the last sync did; Sync now; how sync works, with
 *                     what the folder holds and each other copy's last sync.
 *   Conflicts         what two people set at once and what a deletion met. The list
 *                     only reports: every copy already agrees, and a choice is an
 *                     ordinary edit.
 *
 * While the block is on, a visible page asks for a sync when it opens and every
 * `check_seconds` after; a change from elsewhere then reloads the task lists
 * (`opts.onSynced`). While it is off nothing here runs or asks the server anything.
 * The helpers take `view`: the elements, the last answer and the caller's `opts`. */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { startPoll } from '../../_vendored/data/poll/poll.js';
import { bindNumberRow, showNumberRow } from '../../_vendored/controls/row-control/number-row.js';
import { api } from '../shared/api.js';
import { confirmDialog } from '../ui/confirm.js';
import { fmtTsShort, statusPart } from '../shared/format.js';
import { toast } from '../ui/toast.js';

const PATH = '/api/team-sync';
//: The pause between two reads while a sync asked for by hand is still going.
const WATCH_MS = 2000;
const TONES = { connected: 'ok', unreachable: 'warn', unknown: 'warn' };

const SYNC_HTML = `
  <p class="card-meta">Share tasks, people, comments and links with everyone who uses the same folder, such as one on a network drive. The time tracker, email archiving, issues and settings stay on this computer.</p>
  <p class="card-meta">Joining keeps the tasks you have here and adds them to everyone's.</p>
  <div class="row-control-group" data-row-surface="settings">
    <label class="settings-row row-control"><span class="settings-row-label">Shared folder</span>
      <input data-track="settings.shared-folder" id="sharedFolderPath" class="row-control-input" type="text" autocomplete="off" spellcheck="false" placeholder="\\\\server\\share\\folder">
      <svg class="icon settings-row-chevron" aria-hidden="true" focusable="false"><use href="#i-pencil"></use></svg></label>
    <label class="settings-row row-control"><span class="settings-row-label">Your name</span>
      <input data-track="settings.shared-name" id="sharedFolderName" class="row-control-input" type="text" autocomplete="off" maxlength="60">
      <svg class="icon settings-row-chevron" aria-hidden="true" focusable="false"><use href="#i-pencil"></use></svg></label>
  </div>
  <p class="card-meta">The same setting as You are, under This install: a name that is not a member yet is added to Team members. To fix a spelling, rename there.</p>
  <div id="sharedFolderMismatch" role="status" hidden></div>
  <div class="row-control-group" data-row-surface="settings">
    <label class="settings-row row-control"><span class="settings-row-label">Check every</span>
      <span class="settings-row-number">
        <input data-track="settings.shared-interval" id="sharedFolderEvery" class="settings-row-input" type="text" inputmode="numeric" pattern="[0-9]*" data-min="30" data-max="3600" aria-describedby="sharedFolderEveryError">
        <span class="settings-row-unit">seconds</span>
      </span>
      <svg class="icon settings-row-chevron" aria-hidden="true" focusable="false"><use href="#i-pencil"></use></svg>
      <span class="row-control-error" id="sharedFolderEveryError" role="alert" hidden></span></label>
  </div>
  <dl class="status-rows" id="sharedFolderStatus" aria-live="polite">
    <div class="status-row"><dt>Folder</dt><dd id="sharedFolderState" class="muted">Loading…</dd></div>
    <div class="status-row"><dt>Last read</dt><dd id="sharedFolderPull" class="muted">–</dd></div>
    <div class="status-row"><dt>Last sent</dt><dd id="sharedFolderPush" class="muted">–</dd></div>
    <div class="status-row"><dt>Not sent yet</dt><dd id="sharedFolderPending" class="muted">–</dd></div>
  </dl>
  <div class="card-actions">
    <button type="button" id="sharedFolderSync" data-track="shared-folder.sync" class="button-surface"></button>
  </div>
  <h4 class="row-actions-sub">How sync works</h4>
  <p class="card-meta">Your database on this computer is the real copy. The shared folder only carries changes: while it cannot be reached you go on working, and your changes wait here.</p>
  <p class="card-meta">Each sync writes your changes to the folder as a batch, a small file, and adds the others' batches to your database at once. Snapshots let a new computer, or one that was away for long, catch up.</p>
  <p class="card-meta">Each computer removes its own old batches: only once everyone has read them, its newest snapshot holds them and they are more than <span id="sharedFolderKeep">30</span> days old. A computer that has not synced for long holds back what it has not read; retire one that is gone for good, below, and it holds back nothing until it syncs again. The folder usually stays at a few megabytes per person.</p>
  <dl class="status-rows" id="sharedFolderCounts">
    <div class="status-row"><dt>In the folder</dt><dd id="sharedFolderSize" class="muted">–</dd></div>
    <div class="status-row"><dt>Oldest batch</dt><dd id="sharedFolderOldest" class="muted">–</dd></div>
  </dl>
  <h4 class="row-actions-sub">Last sync of the others</h4>
  <dl class="status-rows" id="sharedFolderOthers"></dl>`;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** One row of the group, in the settings-group's own shape. */
function rowEl(key, label, glyph, valueId) {
  const row = el('button', 'settings-row');
  row.type = 'button';
  // dynamic-id-exempt: key is one of this group's two sheet names
  row.dataset.track = 'settings-link.' + key;
  row.dataset.settingsSheet = key;
  row.setAttribute('aria-haspopup', 'dialog');
  const value = el('span', 'settings-row-value');
  value.id = valueId;
  row.innerHTML = icon(glyph, 'settings-row-icon');
  row.append(el('span', 'settings-row-label', label), value);
  row.insertAdjacentHTML('beforeend', icon('chevron-right', 'settings-row-chevron'));
  return row;
}

function sheetSection(key) {
  const section = el('section', 'settings-sheet-section');
  section.dataset.sheet = key;
  section.hidden = true;
  return section;
}

// ------------------------------------------------------------- drawing
/** A value as the list shows it: a cleared field says so. */
function shown(value) {
  return value === null || value === '' ? 'nothing' : String(value);
}

function choiceButton(view, entry, choice, label, aria) {
  const b = el('button', choice === 'leave' ? 'button-ghost' : 'button-surface', label);
  b.type = 'button';
  // dynamic-id-exempt: mine, theirs or leave
  b.dataset.track = 'shared-folder.choose-' + choice;
  b.setAttribute('aria-label', aria);
  b.addEventListener('click', async function () {
    try {
      render(view, await api(PATH + '/conflicts/' + entry.id, { method: 'POST', body: { choice: choice } }));
      view.opts.onSynced();
    } catch (err) { toast(err.message || 'Could not save the choice', 'error'); }
  });
  return b;
}

/** One entry: which task and field, both values, and the choices. */
function conflictRow(view, entry) {
  const li = el('li', 'action-row shared-conflict');
  const text = el('div', 'action-row-text');
  const title = entry.title || 'A task that is gone';
  const other = entry.peer || 'someone';
  text.append(el('span', 'action-row-title', title));
  const detail = entry.kind === 'delete' ? (entry.mine === 'deleted' ? 'You deleted it while ' + other + ' changed it. It was kept.' : other + ' deleted it while you changed it. It was kept.')
    : entry.kind === 'cycle' ? 'Two moves met and would put a task inside itself. This one is not applied: under ' + shown(entry.theirs) + '.'
      : entry.field.replace('_', ' ') + ': you set ' + shown(entry.mine) + ', ' + other + ' set ' + shown(entry.theirs) + '.';
  text.append(el('span', 'action-row-meta', detail));
  const actions = el('div', 'card-actions');
  if (entry.kind === 'delete') {
    actions.append(choiceButton(view, entry, entry.mine === 'kept' ? 'mine' : 'theirs', 'Keep it', 'Keep ' + title),
      choiceButton(view, entry, entry.mine === 'deleted' ? 'mine' : 'theirs', 'Delete it', 'Delete ' + title + ' for everyone'));
  } else {
    actions.append(choiceButton(view, entry, 'mine', 'Keep mine', 'Keep my value on ' + title),
      choiceButton(view, entry, 'theirs', 'Take theirs', 'Take the other value on ' + title),
      choiceButton(view, entry, 'leave', 'Leave as is', 'Leave ' + title + ' as it is'));
  }
  li.append(text, actions);
  return li;
}

function renderConflicts(view, entries) {
  view.els.conflictsMeta.textContent = entries.length ? String(entries.length) : 'none';
  if (entries.length) view.els.conflictsMeta.dataset.tone = 'attention';
  else delete view.els.conflictsMeta.dataset.tone;
  const parts = [el('p', 'card-meta', entries.length
    ? 'Two people set the same thing at once. Everyone already has the same value; choose the other one here to change it for everyone.'
    : 'Nothing to look at. When two people change the same thing at once, it is listed here.')];
  if (entries.length) {
    const ul = el('ul', 'action-rows');
    ul.setAttribute('aria-label', 'Conflicts');
    entries.forEach(function (entry) { ul.append(conflictRow(view, entry)); });
    const card = el('section', 'card action-list');
    card.append(ul);
    parts.push(card);
  }
  view.els.conflicts.replaceChildren.apply(view.els.conflicts, parts);
}

/** Two names for one person, from before they were one setting: which one is meant is the user's to say. */
function renderMismatch(view, found) {
  const host = view.els.mismatch;
  host.hidden = !found;
  if (!found) { host.replaceChildren(); return; }
  if (host.dataset.names === found.shared + '|' + found.you && host.childElementCount) return;
  host.dataset.names = found.shared + '|' + found.you;
  const actions = el('div', 'card-actions');
  [found.shared, found.you].forEach(function (name, at) {
    const b = el('button', 'button-surface', 'I am ' + name);
    b.type = 'button';
    // dynamic-id-exempt: shared or you, the two sides
    b.dataset.track = 'shared-folder.i-am-' + (at ? 'you' : 'shared');
    b.addEventListener('click', function () { view.saveName(name); });
    actions.append(b);
  });
  host.replaceChildren(el('p', 'card-meta', 'The others know this copy as ' + found.shared
    + ', but here You are ' + found.you + ', so Mine shows the tasks of ' + found.you + '. Which one are you?'), actions);
}

/** The status rows, each fact in its own words: an unknown state is never shown as connected. */
function render(view, st) {
  const els = view.els;
  if (!st) {
    [els.state, els.pull, els.push, els.pending].forEach(function (dd) { dd.textContent = 'unknown'; });
    els.meta.textContent = 'unknown';
    els.meta.dataset.tone = 'attention';
    renderMismatch(view, null);
    renderFolder(view, null, null);
    return;
  }
  if (view.changes !== null && st.changes !== view.changes) view.opts.onSynced();
  view.changes = st.changes;
  [['folder', els.path], ['name', els.name], ['check_seconds', els.every]].forEach(function (pair) {
    if (document.activeElement === pair[1]) return;
    if (pair[1] === els.every) showNumberRow(els.every, st[pair[0]]);
    else pair[1].value = st[pair[0]];
  });
  renderMismatch(view, st.mismatch);
  const word = st.unavailable ? 'not set up' : st.state;
  els.meta.textContent = st.mismatch ? 'who are you?' : word;
  if (word === 'connected' && !st.mismatch) delete els.meta.dataset.tone;
  else els.meta.dataset.tone = 'attention';
  els.state.replaceChildren(statusPart(st.unavailable ? 'off' : TONES[st.state], word));
  const why = st.unavailable || st.problem;
  if (why) els.state.append(' — ' + why);
  els.pull.textContent = st.last_pull ? fmtTsShort(st.last_pull) : 'never';
  els.push.textContent = st.last_push ? fmtTsShort(st.last_push) : 'never';
  els.pending.textContent = st.pending === null ? 'unknown' : st.pending === 1 ? '1 change' : st.pending + ' changes';
  els.sync.disabled = !!st.unavailable;
  els.keep.textContent = String(st.keep_days);
  renderFolder(view, st.counted, st.others);
  renderConflicts(view, st.conflicts);
  if (view.every !== st.check_seconds) startChecking(view, st.check_seconds);
}

/** A size in the largest unit that keeps it readable. */
function sizeText(bytes) {
  if (bytes < 1000000) return Math.max(1, Math.round(bytes / 1000)) + ' KB';
  return (bytes / 1000000).toFixed(1) + ' MB';
}

function statusRow(label, value) {
  const row = el('div', 'status-row');
  row.append(el('dt', '', label), el('dd', 'muted', value));
  return row;
}

/** What the folder holds and when each other copy last synced; a count that was not made is never a zero. */
function renderFolder(view, counted, others) {
  const els = view.els;
  els.size.textContent = !counted ? 'unknown'
    : (counted.batches === 1 ? '1 batch' : counted.batches + ' batches') + ', ' + sizeText(counted.size)
      + ' in all (counted ' + fmtTsShort(counted.counted_at) + ')';
  els.oldest.textContent = !counted ? 'unknown' : counted.oldest ? 'from ' + fmtTsShort(counted.oldest) : 'none';
  els.others.replaceChildren.apply(els.others, !others ? [statusRow('Others', 'unknown')]
    : !others.length ? [statusRow('Others', 'nobody else yet')]
      : others.map(function (o) { return otherRow(view, o); }));
}

/** One other copy: when it last synced, and Retire for one that is gone for good. */
function otherRow(view, other) {
  const row = el('div', 'status-row shared-other');
  const dd = el('dd', 'muted');
  const seen = other.seen ? fmtTsShort(other.seen) : 'unknown';
  dd.append(el('span', 'shared-other-seen', other.retired ? seen + ' · retired' : seen));
  if (!other.retired) {
    const b = el('button', 'button-ghost', 'Retire');
    b.type = 'button';
    b.dataset.track = 'shared-folder.retire';
    b.setAttribute('aria-label', 'Retire ' + other.name);
    b.addEventListener('click', function () { retireCopy(view, other, b); });
    dd.append(b);
  }
  row.append(el('dt', '', other.name), dd);
  return row;
}

async function retireCopy(view, other, button) {
  const yes = await confirmDialog({
    title: 'Retire ' + other.name + '?',
    lines: ['Old batches are then removed without waiting for this copy to read them. Do this only for a copy that is gone for good, such as an old computer or a reinstall.',
      'If it syncs again it counts again, and it catches up from a snapshot.'],
    action: 'Retire',
  });
  if (!yes) return;
  button.disabled = true;
  try {
    render(view, await api(PATH + '/copies/' + encodeURIComponent(other.peer) + '/retire', { method: 'POST', body: {} }));
    toast(other.name + ' retired', 'success');
  } catch (err) {
    button.disabled = false;
    toast(err.message || 'Could not retire it', 'error');
  }
}

// ------------------------------------------------------------- asking
async function ask(view, path, opts) {
  try {
    render(view, await api(path, opts));
    return true;
  } catch (err) {
    render(view, null);
    throw err;
  }
}

/** Check every `seconds` while the page is visible and the block is on. */
function startChecking(view, seconds) {
  if (view.poll) view.poll.stop();
  view.every = seconds;
  view.poll = startPoll(function () { return ask(view, PATH + '/run', { method: 'POST', body: {} }); },
    seconds * 1000, { activeWhile: function () { return view.on; } });
}

/** Ask for a sync and, while it is still going (a slow share), read again a few times. */
async function syncAndWatch(view) {
  let st = await api(PATH + '/run', { method: 'POST', body: {} });
  render(view, st);
  for (let left = 5; st.running && left > 0; left -= 1) {
    await new Promise(function (done) { setTimeout(done, WATCH_MS); });
    st = await api(PATH);
    render(view, st);
  }
}

function wire(view) {
  const els = view.els;
  async function save(body, input) {
    try {
      await ask(view, PATH, { method: 'PUT', body: body });
      toast('Saved', 'success');
      return true;
    } catch (err) {
      toast(err.message || 'Could not save', 'error');
      ask(view, PATH).catch(function () {});
      input.focus();
      return false;
    }
  }
  // The name is who You are: the members, the You are row and Mine follow it.
  view.saveName = async function (name) {
    if (await save({ name: name }, els.name)) {
      await Promise.all([view.opts.onMembers(), view.refreshMembers()]);
    }
  };
  els.path.addEventListener('change', function () { save({ folder: els.path.value }, els.path); });
  els.name.addEventListener('change', function () { view.saveName(els.name.value); });
  bindNumberRow(els.every, function (seconds) { save({ check_seconds: seconds }, els.every); });
  els.sync.addEventListener('click', async function () {
    els.sync.disabled = true;
    try {
      await syncAndWatch(view);
    } catch (err) { toast(err.message || 'Sync failed', 'error'); }
    els.sync.disabled = false;
  });
}

/** Build the group and its two sheets; the first `setOn` shows or removes it. Call it after the sheet is filled and
 *  before the sheets are wired. `setOn(on)` follows the block's switch. */
export function mountSharedFolder(ctx) {
  const heading = el('h3', 'settings-group-label', 'Shared folder');
  heading.id = 'settingsGroupShared';
  const list = el('section', 'card settings-group');
  list.setAttribute('aria-labelledby', heading.id);
  list.append(rowEl('sharedfolder', 'Folder and sync', 'folder', 'sharedFolderMeta'),
    rowEl('sharedconflicts', 'Conflicts', 'list-checks', 'sharedConflictsMeta'));
  heading.hidden = list.hidden = true;
  document.getElementById('settingsGroupInstall').before(heading, list);
  const sync = sheetSection('sharedfolder');
  sync.dataset.surface = 'settings.shared-folder';
  sync.innerHTML = SYNC_HTML;
  const conflicts = sheetSection('sharedconflicts');
  conflicts.dataset.surface = 'settings.shared-conflicts';
  const body = ctx.els.sheet.querySelector('.settings-sheet-body');
  body.append(sync, conflicts);
  const byId = function (id) { return document.getElementById(id); };
  const view = {
    opts: ctx.opts, refreshMembers: function () { return ctx.members.refresh(); }, saveName: null, on: null, poll: null, every: 0, changes: null,
    els: {
      path: byId('sharedFolderPath'), name: byId('sharedFolderName'), mismatch: byId('sharedFolderMismatch'), every: byId('sharedFolderEvery'),
      state: byId('sharedFolderState'), pull: byId('sharedFolderPull'), push: byId('sharedFolderPush'),
      pending: byId('sharedFolderPending'), sync: byId('sharedFolderSync'),
      keep: byId('sharedFolderKeep'), size: byId('sharedFolderSize'), oldest: byId('sharedFolderOldest'),
      others: byId('sharedFolderOthers'),
      meta: byId('sharedFolderMeta'), conflictsMeta: byId('sharedConflictsMeta'), conflicts: conflicts,
    },
  };
  view.els.sync.innerHTML = icon('refresh-cw') + ' Sync now';
  wire(view);
  return {
    refresh: function () { if (view.on) ask(view, PATH).catch(function () {}); },
    setOn: function (on) {
      if (on === view.on) return;
      view.on = on;
      heading.hidden = list.hidden = !on;
      // Off leaves nothing of it on the page; the rows keep their wiring for a switch back on.
      if (!on) {
        heading.remove();
        list.remove();
        if (view.poll) view.poll.stop();
        view.poll = null;
        view.every = 0;
        view.changes = null;
        return;
      }
      document.getElementById('settingsGroupFeatures').before(heading, list);
      ask(view, PATH + '/run', { method: 'POST', body: {} }).catch(function () {});
    },
  };
}
