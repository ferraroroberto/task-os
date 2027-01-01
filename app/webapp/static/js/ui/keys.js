/* task-os — single-key row actions, one-level undo, and the shortcuts sheet.
 *
 * Triage speed without a mouse: with a row focused (Board · Today · the
 * Search tab's task hits) one key does the thing —
 *
 *   e  complete   1-3 status   t/w due tomorrow / next week
 *   d  move       p   priority cycle          z undo     ? this list
 *
 * and, with a task open in the drawer, the row keys act on that task (1-3,
 * t, w, p), `e` opens its folder — the key folder-explorer uses for the same
 * thing — and the drawer's own keys (x done, d a picked date, c comment, l
 * links) go to it through `drawerKey`.
 *
 * and with tasks ticked (Select mode) the same key does it to the whole
 * selection.
 *
 * The actions themselves, their one write path and the undo live in
 * actions.js, which the row's own controls read too. This file owns
 * what is keyboard-only: which row a key means, putting focus back after the
 * write, the date popover a key opens, the shortcuts sheet, and the palette
 * entries (`commands()`, which is how the keys are *visible* rather than
 * folklore) — a key added to the table shows up in all three or in none.
 */

'use strict';

import { ACTIONS } from '../actions/actions.js';
import { modalCard } from './modal.js';
import * as selection from '../rows/selection.js';
import { closeDatePicker, isDatePickerOpen } from './snooze.js';
import { askActionArg } from '../actions/ask.js';
import { toast } from './toast.js';

/** A task row in a view whose rows are action targets. */
const ROW = '.trow[data-id]';
/** Focus inside one of these belongs to the widget, not to the keymap. */
const OWNS_ITS_KEYS = '.snooze-pop, .row-menu, .folder-picker, .toast, .bulk-bar, .drawer-multi';

/** The row actions a key runs on the task open in the drawer: status (1-3),
 *  the two due moves and the priority cycle. E opens the folder there, and D
 *  the drawer's own calendar, so complete and change-date stay row-only. */
const OPEN_TASK_ACTIONS = {
  'status-inbox': 1, 'status-todo': 1, 'status-standby': 1,
  'due-tomorrow': 1, 'due-next-week': 1, priority: 1, labels: 1,
};


/** The keys that are not row actions — shown in the sheet, handled elsewhere. */
const GETTING_AROUND = [
  ['Tab', 'move between rows'],
  ['Enter', 'open the focused task'],
  ['Space', 'tick the row while Select mode is on'],
  ['Ctrl Click', 'tick or untick a row (Cmd click on a Mac)'],
  ['Shift Click', 'tick every row from the last one picked'],
  ['Ctrl K', 'the command palette (Cmd K on a Mac)'],
  ['Esc', 'close the drawer, then leave Select mode'],
];

/** The keys with a task open in the drawer, for the sheet: the row keys act
 *  on that task, plus the drawer's own. */
const OPEN_TASK_KEYS = [
  ['1 2 3', 'Status: inbox, todo, standby', null],
  ['X', 'Done', 'closes the task, with Undo'],
  ['T W', 'Due tomorrow, due next week', null],
  ['D', 'Pick a due date', null],
  ['P', 'Cycle priority', null],
  ['G', 'Labels', 'add or remove labels'],
  ['C', 'Write a comment', null],
  ['E', 'Open the folder', 'on a focused row E completes it instead'],
  ['L', 'Edit the folder and links', null],
];

// ------------------------------------------------------------ targets
function rowOf(el) {
  const row = el && el.closest ? el.closest(ROW) : null;
  return row || null;
}

function paneIdOf(row) {
  const pane = row.closest('.pane');
  return pane ? pane.id : null;
}

/** Where focus should land again once the views have been rebuilt. */
function focusRecord(row) {
  if (!row) return null;
  const paneId = paneIdOf(row);
  if (!paneId) return null;
  const rows = Array.from(document.getElementById(paneId).querySelectorAll(ROW));
  return { paneId: paneId, id: Number(row.dataset.id), index: Math.max(0, rows.indexOf(row)) };
}

/** The same task after a re-render, else whatever took its place — so `e`
 *  three times in a row walks a column instead of dropping focus on <body>. */
function restoreFocus(rec) {
  if (!rec) return;
  const pane = document.getElementById(rec.paneId);
  if (!pane || pane.hidden) return;
  const rows = Array.from(pane.querySelectorAll(ROW));
  if (!rows.length) return;
  const same = rows.find(function (r) { return Number(r.dataset.id) === rec.id; });
  const row = same || rows[Math.min(rec.index, rows.length - 1)];
  const el = row.querySelector('.trow-main');
  if (!el) return;
  el.tabIndex = 0;
  el.focus({ preventScroll: true });
  el.scrollIntoView({ block: 'nearest' });
}

/** The runner's options for a write whose focus belongs back on `rec`. */
function refocus(rec) {
  return { afterRefresh: function () { restoreFocus(rec); } };
}

/** The row the palette should act on: the live focus, else the last one. */
function rememberedRow(lastRowId) {
  const live = rowOf(document.activeElement);
  if (live) return live;
  if (lastRowId == null) return null;
  const all = document.querySelectorAll('.trow[data-id="' + lastRowId + '"]');
  return Array.from(all).find(function (r) { return r.offsetParent !== null; }) || null;
}

/** `{ids, row}` — the selection when there is one, else the focused row.
 *
 *  A keyed action leaves the ticks alone (the bulk bar clears them, because
 *  there the value control was the whole gesture): keys are meant to come in
 *  runs — a status, then a due date, then a priority — over one picked set. */
function targetOf(source, lastRowId) {
  if (selection.isActive() && selection.size()) {
    return { ids: selection.selectedIds(), row: rememberedRow(lastRowId) };
  }
  const row = source === 'key' ? rowOf(document.activeElement) : rememberedRow(lastRowId);
  if (!row) return null;
  return { ids: [Number(row.dataset.id)], row: row };
}

// --------------------------------------------------------- help sheet
function keyRow(keyText, label, hint) {
  const row = document.createElement('div');
  row.className = 'keys-row';
  const combo = document.createElement('span');
  combo.className = 'keys-combo';
  keyText.split(' ').forEach(function (k) {
    const kbd = document.createElement('kbd');
    kbd.textContent = k;
    combo.appendChild(kbd);
  });
  row.appendChild(combo);
  const main = document.createElement('div');
  main.className = 'keys-main';
  const l = document.createElement('div');
  l.className = 'keys-label';
  l.textContent = label;
  main.appendChild(l);
  if (hint) {
    const h = document.createElement('div');
    h.className = 'keys-hint muted';
    h.textContent = hint;
    main.appendChild(h);
  }
  row.appendChild(main);
  return row;
}

function buildHelp(helpDialog) {
  const card = modalCard({
    cardClass: 'keys-card', title: 'Keyboard shortcuts', titleId: 'keysHelpTitle',
    closeLabel: 'Close', onClose: function () { helpDialog.close(); },
  }).card;

  const lead = document.createElement('p');
  lead.className = 'keys-lead muted';
  lead.textContent = 'With a row focused these act on that task; with tasks ticked they act on the whole selection.';
  card.appendChild(lead);

  const acts = document.createElement('div');
  acts.className = 'keys-rows';
  ACTIONS.forEach(function (a) { if (a.kbd) acts.appendChild(keyRow(a.kbd, a.label, a.hint)); });
  acts.appendChild(keyRow('.', 'The row menu (⋯)', 'every action for the focused row; also the menu key or Shift F10'));
  acts.appendChild(keyRow('Z', 'Undo the last change', 'one level, while its toast is up'));
  acts.appendChild(keyRow('?', 'This list', null));
  card.appendChild(acts);

  const inTask = document.createElement('h3');
  inTask.className = 'keys-sub';
  inTask.textContent = 'With a task open';
  card.appendChild(inTask);
  const open = document.createElement('div');
  open.className = 'keys-rows';
  OPEN_TASK_KEYS.forEach(function (p) { open.appendChild(keyRow(p[0], p[1], p[2])); });
  card.appendChild(open);

  const nav = document.createElement('h3');
  nav.className = 'keys-sub';
  nav.textContent = 'Getting around';
  card.appendChild(nav);
  const around = document.createElement('div');
  around.className = 'keys-rows';
  GETTING_AROUND.forEach(function (p) { around.appendChild(keyRow(p[0], p[1], null)); });
  card.appendChild(around);

  helpDialog.replaceChildren(card);
}

/** `.` opens the focused row's ⋯ menu — its kebab's own toggle, so the
 *  keyboard gets exactly the menu a tap gets (the menu key and Shift F10
 *  arrive as a contextmenu event on the row, which rows.js routes the same
 *  way). A row without a kebab has no menu; the key then does nothing. */
function openRowMenu(ev) {
  const row = rowOf(document.activeElement);
  const kebab = row ? row.querySelector('.trow-kebab') : null;
  if (!kebab) return;
  ev.preventDefault();
  kebab.click();
}

function isTyping(el) {
  if (!el || !el.closest) return false;
  return !!el.closest('input, textarea, select, [contenteditable="true"]');
}

/** The palette entries for the row actions, undo and this sheet, each
 *  hinting what it would act on (`tgt`, or nothing focused). */
function keyCommands(tgt, actions, perform, runUndo, openHelp) {
  const n = tgt ? tgt.ids.length : 0;
  const title = tgt && tgt.row ? tgt.row.querySelector('.trow-title') : null;
  const where = !tgt ? 'focus a row first'
    : (n > 1 ? n + ' selected' : (title ? title.textContent : '#' + tgt.ids[0]));
  return ACTIONS.map(function (a) {
    return {
      id: 'key-' + a.id,
      label: a.label,
      hint: where + (a.hint ? ' · ' + a.hint : ''),
      icon: a.icon,
      kbd: a.kbd,
      run: function () { perform(a, 'palette'); },
    };
  }).concat([{
    id: 'key-undo',
    label: 'Undo the last change',
    hint: actions.undoLabel() || 'nothing to undo',
    icon: 'rotate-ccw',
    kbd: 'Z',
    run: runUndo,
  }, {
    id: 'key-help',
    label: 'Keyboard shortcuts',
    hint: 'every key and what it does',
    icon: 'keyboard',
    kbd: '?',
    run: openHelp,
  }]);
}

// ---------------------------------------------------------- open task
let openResolving = false;   // an open-task key's task is being looked up; a held key must not double-post

/** A key while a task is open in the drawer: `e` its folder, the drawer's
 *  own keys, then the row keys that write, as the row's action with its Undo
 *  (the runner's refresh repaints the drawer). */
async function openTaskKey(ev, handlers) {
  const k = ev.key.toLowerCase();
  if (k === 'e') { ev.preventDefault(); handlers.openFolder(); return; }
  if (handlers.drawerKey(k)) { ev.preventDefault(); return; }
  const action = ACTIONS.find(function (a) { return a.key === k && OPEN_TASK_ACTIONS[a.id]; });
  if (!action) return;
  ev.preventDefault();
  const id = handlers.openTaskId();
  if (id == null || openResolving || handlers.actions.isBusy()) return;
  openResolving = true;
  let task;
  try {
    task = await handlers.resolveTask(id);
  } finally {
    openResolving = false;
  }
  if (!task) {
    toast('That task is no longer on the list', 'error');
    return;
  }
  if (action.menu) {
    askActionArg(action, [task], document.activeElement, function (arg) { handlers.actions.run(action, [task], arg); });
    return;
  }
  await handlers.actions.run(action, [task]);
}

// ---------------------------------------------------------------- mount
/**
 * @param {HTMLDialogElement} helpDialog   the (empty) shortcuts sheet shell
 * @param {{actions: ReturnType<import('../actions/actions.js').createActions>,
 *          resolveTask: (id:number) => Promise<object|null>,
 *          isBlocked: () => boolean,
 *          openFolder: () => void,
 *          openTaskId: () => (number|null),
 *          drawerKey: (key:string) => boolean}} handlers
 *        `actions` is the app's one runner (actions.js); `isBlocked` is true
 *        while the keys belong to the task open in the drawer (`openTaskId`);
 *        `openFolder` opens its folder (the `e` key there); `drawerKey`
 *        hands the drawer its own keys and says whether it took one.
 * @returns {{commands: () => Array<object>, openHelp: () => void}}
 */
export function mountKeys(helpDialog, handlers) {
  const actions = handlers.actions;
  let resolving = false;    // a key's tasks are being looked up; a held key must not double-post
  let lastRowId = null;     // the row that had focus before the palette took it

  function target(source) { return targetOf(source, lastRowId); }

  function runUndo() {
    return actions.undo(refocus(focusRecord(rowOf(document.activeElement))));
  }

  // ---------------------------------------------------------- date picker
  /** The date picker beside whatever is focused (snooze.js) — the tabs whose
   *  rows carry no date control get the same options. */
  function askDate(action, tasks, rec, anchor) {
    askActionArg(action, tasks, anchor, function (arg) {
      actions.run(action, tasks, arg, refocus(rec));
    });
  }

  // ------------------------------------------------------------ perform
  async function perform(action, source) {
    if (resolving || isDatePickerOpen() || actions.isBusy()) return;
    const tgt = target(source);
    if (!tgt) {
      toast('Focus a task row first — Tab moves between rows, ? lists the keys', 'error');
      return;
    }
    const rec = focusRecord(tgt.row);
    resolving = true;
    let tasks;
    try {
      const resolved = await Promise.all(tgt.ids.map(function (id) { return handlers.resolveTask(id); }));
      tasks = resolved.filter(Boolean);
    } finally {
      resolving = false;
    }
    if (!tasks.length) {
      toast('That task is no longer on the list', 'error');
      return;
    }
    // While the picker is up, it is what blocks a second action.
    if (action.menu) {
      askDate(action, tasks, rec, tgt.row || document.querySelector('.bulk-bar:not([hidden])'));
      return;
    }
    await actions.run(action, tasks, undefined, refocus(rec));
  }

  function openHelp() {
    if (helpDialog.open) return;
    if (!helpDialog.firstElementChild) buildHelp(helpDialog);
    helpDialog.showModal();
  }

  // ------------------------------------------------------------- wiring
  document.addEventListener('focusin', function (ev) {
    const row = rowOf(ev.target);
    if (row) lastRowId = Number(row.dataset.id);
  });

  document.addEventListener('keydown', function (ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (ev.key === 'Escape') {
      // Escape closes the date picker and stops there: app.js's Escape would
      // otherwise also leave Select mode, throwing away the very selection
      // this menu was about to move. This listener is registered *before*
      // that one (see boot()), which is what lets it stop the chain.
      if (isDatePickerOpen()) { closeDatePicker(); ev.stopImmediatePropagation(); }
      return;
    }
    if (isTyping(ev.target)) return;
    if (ev.target.closest && ev.target.closest(OWNS_ITS_KEYS)) return;
    if (helpDialog.open) return;
    if (document.querySelector('dialog[open]')) return;   // the palette, quick-add
    if (ev.key === '?') { ev.preventDefault(); openHelp(); return; }
    if (ev.key === 'z' || ev.key === 'Z') { ev.preventDefault(); runUndo(); return; }
    if (handlers.isBlocked()) { openTaskKey(ev, handlers); return; }   // the keys act on the open task
    if (ev.key === '.') { openRowMenu(ev); return; }
    const action = ACTIONS.find(function (a) { return a.key === ev.key.toLowerCase(); });
    if (!action) return;
    ev.preventDefault();
    perform(action, 'key');
  });

  return {
    openHelp: openHelp,
    /** Is there a row focused / ticked — i.e. would a key do anything now? */
    hasTarget: function () { return !!target('palette'); },
    /**
     * The same actions as palette commands, each carrying its key — the
     * palette is where a shortcut is *discovered* (the sheet is the reference
     * card). Built per palette open, so the hint names what it will act on.
     */
    commands: function () { return keyCommands(target('palette'), actions, perform, runUndo, openHelp); },
  };
}
