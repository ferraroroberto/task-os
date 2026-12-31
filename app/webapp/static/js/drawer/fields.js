/* task-os — the drawer's single-field editors.
 *
 * Every builder takes the drawer's `ctx` (see drawer.js) first: `ctx.patch`
 * is the one write path, `ctx.opts` the caller's hooks.
 */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { duePicker } from '../quickadd/dueinput.js';
import { intervalUnit } from '../quickadd/recurrence.js';
import { readNumberRow, showNumberRow } from '../../_vendored/controls/row-control/number-row.js';
import { DUE_OPTIONS, dateChips, keyHint } from '../ui/snooze.js';
import { Status } from '../tasks/status.js';
import { commitKeys, inputRow, rowChevron, rowHead } from './rows.js';

/** The statuses a task is moved between by hand, with the key each answers
 *  to while the task is open. Inbox is where a task waits to be filed, not a
 *  state to pick, so it has no segment (the head tags an Inbox task, and the
 *  `1` key still sends one back); Cancelled is rare and has no key, so a stray
 *  key never closes a task. */
const STATUS_SEGMENTS = [
  [Status.TODO, 'To do', '2'],
  [Status.STANDBY, 'Standby', '3'],
  [Status.CANCELLED, 'Cancelled', null],
  [Status.DONE, 'Done', 'X'],
];

/** Status as the vendored segmented control: the raised segment is the
 *  state, one tap moves it. Done closes the drawer (ctx.setStatus). */
export function statusSegment(ctx, t) {
  const group = document.createElement('div');
  group.className = 'segmented segmented--verbs drawer-status';
  group.setAttribute('role', 'group');
  group.setAttribute('aria-label', 'Status');
  group.dataset.field = 'status';
  STATUS_SEGMENTS.forEach(function (s) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'segmented-item';
    b.dataset.track = 'drawer.status';
    b.dataset.status = s[0];
    b.setAttribute('aria-pressed', String(t.status === s[0]));
    if (s[0] === Status.DONE) b.innerHTML = icon('check');
    b.appendChild(document.createTextNode(s[1]));
    if (s[2]) {
      b.setAttribute('aria-keyshortcuts', s[2]);
      b.appendChild(keyHint(s[2]));
    }
    b.addEventListener('click', function () { ctx.setStatus(s[0]); });
    group.appendChild(b);
  });
  return group;
}

/** Due's one-tap moves: the date chips the row's date menu shows too, each
 *  over the day it lands on, the task's own day marked. */
export function dueBlock(ctx, t) {
  const wrap = document.createElement('div');
  wrap.className = 'drawer-due';
  const label = document.createElement('div');
  label.className = 'drawer-label';
  label.textContent = 'Due';
  const chips = dateChips(DUE_OPTIONS, {
    onPick: function (phrase) { ctx.patch({ due: phrase }); },
    current: t.due,
    pickLabel: 'Pick a due date',
    keys: true,
  });
  chips.grid.setAttribute('aria-label', 'Move the due date');
  wrap.append(label, chips.grid, chips.picker);
  return wrap;
}

/** The longest interval the server takes (src/core/dates.py MAX_INTERVAL). */
const MAX_INTERVAL = 999;

/** How many cadences a recurrence waits between occurrences: "Every 7 weeks",
 *  between Repeat and On so the three read as one sentence.
 *
 *  Empty (or 1) is every cadence and PATCHes null; the unit follows the
 *  cadence. Text with a digit keypad (`inputmode`), because `type=number`'s
 *  desktop spinner and wheel-scrolling change the value by accident. A value
 *  out of range stays put with the reason under the row, unsaved.
 */
export function intervalRow(ctx, t) {
  const row = document.createElement('label');
  row.className = 'settings-row row-control prop-row prop-sub';
  rowHead(row, null, 'Every');
  const number = document.createElement('span');
  number.className = 'settings-row-number';
  const input = document.createElement('input');
  input.type = 'text';
  input.inputMode = 'numeric';
  input.pattern = '[0-9]*';
  input.className = 'settings-row-input';
  input.dataset.field = 'recurrence_interval';
  input.dataset.min = '1';
  input.dataset.max = String(MAX_INTERVAL);
  input.setAttribute('aria-label', 'Repeat every');
  input.setAttribute('aria-describedby', 'drawerIntervalError');
  const stored = String(t.recurrence_interval || 1);
  input.value = stored;
  const unit = document.createElement('span');
  unit.className = 'settings-row-unit';
  unit.textContent = intervalUnit(t.recurrence);
  number.append(input, unit);
  const error = document.createElement('span');
  error.className = 'row-control-error';
  error.id = 'drawerIntervalError';
  error.setAttribute('role', 'alert');
  error.hidden = true;
  input.addEventListener('focus', function () { input.select(); });
  input.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter') { ev.preventDefault(); input.blur(); }
    if (ev.key === 'Escape') { showNumberRow(input, stored); input.blur(); }
  });
  input.addEventListener('blur', function () {
    if (input.value.trim() === '') input.value = '1';
    const n = readNumberRow(input);
    if (n === undefined || String(n) === stored) return;
    ctx.patch({ recurrence_interval: n === 1 ? null : n });
  });
  row.append(number, error);
  return row;
}

/** The fixed day a recurrence lands on, Repeat's second half: a native select
 *  over the whole row, because the monthly vocabulary is long enough to need
 *  its `<optgroup>`s. */
export function anchorRow(ctx, t, groups) {
  const row = document.createElement('label');
  row.className = 'settings-row row-control prop-row prop-sub';
  rowHead(row, null, 'On');
  const sel = document.createElement('select');
  sel.dataset.track = 'drawer.recurrence-anchor';
  sel.className = 'settings-row-select';
  sel.dataset.field = 'recurrence_anchor';
  sel.setAttribute('aria-label', 'Repeat on');
  groups.forEach(function (group) {
    const target = group.label ? document.createElement('optgroup') : sel;
    if (group.label) target.label = group.label;
    group.options.forEach(function (pair) {
      const o = document.createElement('option');
      o.value = pair[0];
      o.textContent = pair[1];
      if (pair[0] === (t.recurrence_anchor || '')) o.selected = true;
      target.appendChild(o);
    });
    if (group.label) sel.appendChild(target);
  });
  sel.addEventListener('change', function () {
    ctx.patch({ recurrence_anchor: sel.value === '' ? null : sel.value });
  });
  row.appendChild(sel);
  rowChevron(row);
  return row;
}

export function textRow(ctx, glyph, label, name, value, placeholder) {
  const { row, input } = inputRow({ glyph: glyph, label: label, value: value, placeholder: placeholder, className: 'field-' + name });
  input.dataset.field = name;
  commitKeys(input, value || '');
  input.addEventListener('blur', function () {
    const v = input.value.trim();
    if (v === (value || '')) return;
    ctx.patch(Object.fromEntries([[name, v === '' ? null : v]]));
  });
  return row;
}

/** A date row: a click or tap anywhere on it opens the native picker, and the
 *  keyboard still types a date into it (`tomorrow`, `fri`, `in 2 weeks`, ISO).
 *  The calendar is `duePicker()`'s, the app's one way to open it.
 * @param {object} ctx
 * @param {object} t
 * @param {string} field   the task field this edits ('starts')
 * @param {string} label   the row's label
 * @param {string} caption optional suffix on the label ("· in 3d")
 */
export function dateRow(ctx, t, field, label, caption) {
  const value = t[field] || '';
  // a div: a label would also send its click to the text input
  const { row, input } = inputRow({
    tag: 'div', glyph: 'calendar-days', label: label + (value && caption ? ' · ' + caption : ''), name: label,
    value: value, placeholder: 'No date', className: 'row-control-dated field-' + field,
  });
  input.dataset.field = field;
  function commit(v) {
    if (v === value) return;
    ctx.patch(Object.fromEntries([[field, v === '' ? null : v]]));
  }
  commitKeys(input, value);
  input.addEventListener('blur', function () { commit(input.value.trim()); });
  const pick = duePicker({
    className: 'icon-button',
    track: 'drawer.date-pick',
    value: value,
    ariaLabel: 'Pick a ' + label.toLowerCase() + ' date',
    onPick: commit,
  });
  pick.picker.classList.add('row-control-date');
  row.addEventListener('click', function (ev) {
    if (ev.target !== pick.picker && !pick.button.contains(ev.target)) pick.button.click();
  });
  row.append(pick.button, pick.picker);
  return row;
}

/** A member id as the name the members list gives it — the id itself once
 *  that member is gone (an old activity row, a task never reassigned). */
export function memberName(ctx, id) {
  const m = (ctx.opts.members() || []).find(function (x) { return x.id === id; });
  return m ? m.name : (id || '—');
}
