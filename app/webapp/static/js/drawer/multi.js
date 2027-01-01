/* task-os — the drawer over several ticked tasks: "Multiple items". It shows
 * what they share, says "Multiple …" where they differ, and every edit, comment
 * and link goes to all of them. The title and the description stay per task:
 * one text written over several would destroy what each one holds.
 *
 * It is drawn with the single drawer's own row controls, from a `ctx` the
 * caller builds (js/app/multidrawer.js owns the writes). */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { createRowMenu } from '../../_vendored/controls/row-menu/row-menu.js';
import { PRIORITIES } from '../shared/format.js';
import { labelChip } from '../labels/chip.js';
import * as labelStore from '../labels/store.js';
import { RECURRENCES } from '../quickadd/recurrence.js';
import { dueBlock, statusSegment, textRow } from './fields.js';
import { openParentPicker } from './parentpick.js';
import { formButton } from './dom.js';
import { commitKeys, inputRow, rowChevron, rowGroup, rowHead, rowValue, submitRow } from './rows.js';

const PICK = 'settings-row row-control prop-row prop-pick';

const multiMenu = createRowMenu({ className: 'prop-menu' });

/** The value every task holds, or `mixed`. */
export function shared(tasks, field) {
  const first = tasks[0][field] == null ? null : tasks[0][field];
  const same = tasks.every(function (t) { return (t[field] == null ? null : t[field]) === first; });
  return same ? { mixed: false, value: first } : { mixed: true, value: null };
}

function head(ctx) {
  const wrap = document.createDocumentFragment();
  const bar = document.createElement('div');
  bar.className = 'drawer-head';
  const count = document.createElement('span');
  count.className = 'multi-count';
  count.textContent = ctx.tasks.length + ' selected';
  const close = document.createElement('button');
  close.type = 'button';
  close.dataset.track = 'drawer.multi-close';
  close.className = 'icon-button drawer-close';
  close.setAttribute('aria-label', 'Leave select mode');
  close.title = 'Leave select mode (Esc)';
  close.innerHTML = icon('x');
  close.addEventListener('click', ctx.onClose);
  bar.append(count, close);
  const row = document.createElement('div');
  row.className = 'drawer-title-row';
  const title = document.createElement('h2');
  title.className = 'drawer-title';
  title.textContent = 'Multiple items';
  row.appendChild(title);
  wrap.append(bar, row);
  return wrap;
}

/** A row opening a menu of values; nothing is checked while the tasks differ. */
function menuRow(ctx, spec, o) {
  const now = shared(ctx.tasks, spec.field);
  const text = now.mixed ? 'Multiple ' + spec.plural : spec.name(now.value);
  const row = document.createElement('button');
  row.type = 'button';
  row.className = PICK;
  row.dataset.field = spec.field;
  row.dataset.track = o.track;
  rowHead(row, spec.glyph, spec.label);
  rowValue(row, text);
  rowChevron(row);
  row.setAttribute('aria-label', spec.label + ': ' + text);
  multiMenu.attach('multi-' + spec.field, row, spec.values.map(function (x) {
    const on = !now.mixed && String(x == null ? '' : x) === String(now.value == null ? '' : now.value);
    return {
      label: spec.name(x),
      glyph: on ? 'circle-check' : 'circle',
      dataset: { value: x == null ? '' : String(x), track: 'drawer.multi-option' },
      onTap: function () { if (!on) ctx.patch(Object.fromEntries([[spec.field, x]])); },
    };
  }), { header: spec.label });
  return row;
}

/** A typed date for all of them, with its clear button while any has one. */
function dateRow(ctx, field, label, plural) {
  const now = shared(ctx.tasks, field);
  const value = now.value || '';
  const { row, input } = inputRow({
    tag: 'div', glyph: 'calendar-days', label: label, value: value,
    placeholder: now.mixed ? 'Multiple ' + plural : 'No date · type fri, tomorrow', className: 'prop-row field-' + field,
  });
  input.dataset.field = field;
  commitKeys(input, value);
  input.addEventListener('blur', function () {
    const v = input.value.trim();
    if (v !== value) ctx.patch(Object.fromEntries([[field, v === '' ? null : v]]));
  });
  if (now.mixed || value) {
    const clear = document.createElement('button');
    clear.type = 'button';
    clear.dataset.track = 'drawer.multi-date-clear';
    clear.className = 'icon-button prop-clear';
    clear.setAttribute('aria-label', 'Clear ' + label.toLowerCase() + ' on all');
    clear.title = 'No date on all';
    clear.innerHTML = icon('x');
    clear.addEventListener('click', function () { ctx.patch(Object.fromEntries([[field, null]])); });
    row.appendChild(clear);
  }
  return row;
}

function labelsRow(ctx) {
  const sets = ctx.tasks.map(function (t) { return labelStore.ofTask(t); });
  const key = function (set) { return set.map(function (l) { return l.id; }).join(','); };
  const mixed = sets.some(function (s) { return key(s) !== key(sets[0]); });
  const row = document.createElement('button');
  row.type = 'button';
  row.className = PICK;
  row.dataset.field = 'labels';
  row.dataset.track = 'drawer.multi-labels';
  rowHead(row, 'tag', 'Labels');
  const val = rowValue(row, null, 'label-vals');
  if (mixed) val.textContent = 'Multiple labels';
  else if (!sets[0].length) val.textContent = 'None';
  else sets[0].forEach(function (l) { val.appendChild(labelChip(l)); });
  rowChevron(row);
  row.addEventListener('click', ctx.onLabels);
  return row;
}

function parentRow(ctx) {
  const now = shared(ctx.tasks, 'parent_id');
  const target = now.mixed ? null : ctx.targets.find(function (p) { return p.id === now.value; });
  const text = now.mixed ? 'Multiple parents'
    : now.value == null ? 'Top level' : (target ? target.title : '#' + now.value);
  const row = document.createElement('button');
  row.type = 'button';
  row.className = PICK;
  row.dataset.field = 'parent';
  row.dataset.track = 'drawer.multi-parent';
  rowHead(row, 'corner-down-right', 'Parent');
  rowValue(row, text);
  rowChevron(row);
  row.addEventListener('click', function () {
    const subject = { title: ctx.tasks.length + ' tasks', parent_id: now.mixed ? undefined : now.value };
    openParentPicker(subject, ctx.targets, ctx.move);
  });
  return row;
}

function fields(ctx) {
  const wrap = document.createElement('div');
  wrap.className = 'drawer-props';
  const list = rowGroup('div', 'prop-list');
  list.append(dateRow(ctx, 'due', 'Due', 'dates'), dateRow(ctx, 'starts', 'Starts', 'start dates'));
  if (ctx.members.length > 1) {
    list.appendChild(menuRow(ctx, {
      field: 'owner', glyph: 'user', label: 'Owner', plural: 'owners',
      values: ctx.members.map(function (m) { return m.id; }),
      name: function (id) { const m = ctx.members.find(function (x) { return x.id === id; }); return m ? m.name : String(id); },
    }, { track: 'drawer.multi-owner' }));
  }
  list.appendChild(menuRow(ctx, {
    field: 'person_id', glyph: 'user', label: 'Person', plural: 'people',
    values: [null].concat(ctx.people.map(function (p) { return p.id; })),
    name: function (id) { const p = ctx.people.find(function (x) { return x.id === id; }); return p ? p.name : 'Nobody'; },
  }, { track: 'drawer.multi-person' }));
  list.appendChild(labelsRow(ctx));
  list.appendChild(parentRow(ctx));
  list.appendChild(menuRow(ctx, {
    field: 'recurrence', glyph: 'repeat', label: 'Repeat', plural: 'repeats',
    values: [null].concat(RECURRENCES), name: function (v) { return v || 'never'; },
  }, { track: 'drawer.multi-repeat' }));
  list.appendChild(menuRow(ctx, {
    field: 'priority', glyph: 'activity', label: 'Priority', plural: 'priorities',
    values: PRIORITIES.slice().reverse(),
    name: function (v) { const p = v || 'none'; return p.charAt(0).toUpperCase() + p.slice(1); },
  }, { track: 'drawer.multi-priority' }));
  multiMenu.endRender();
  const folder = shared(ctx.tasks, 'folder_ref');
  list.appendChild(textRow(ctx, 'folder', 'Folder', 'folder_ref', folder.value,
    folder.mixed ? 'Multiple folders' : 'No folder'));
  wrap.append(list, linkForm(ctx));
  return wrap;
}

/** What is typed in `input` survives a repaint. */
function keepDraft(ctx, name, input) {
  input.value = ctx.draft[name] || '';
  input.addEventListener('input', function () { ctx.draft[name] = input.value; });
  return input;
}

function linkForm(ctx) {
  const form = rowGroup('form', 'link-form multi-link-form');
  const url = inputRow({ glyph: 'link', label: 'Link', name: 'Link to add to all', placeholder: 'https://… or a folder' });
  const label = inputRow({ glyph: 'tag', label: 'Name', name: 'Link name', placeholder: 'optional' });
  keepDraft(ctx, 'url', url.input);
  keepDraft(ctx, 'label', label.input);
  form.append(url.row, label.row, submitRow(form, { glyph: 'plus', label: 'Add link to all', track: 'drawer.multi-link-add' }));
  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    const u = url.input.value.trim();
    if (u) ctx.addLink({ url: u, label: label.input.value.trim() || null });
  });
  return form;
}

function composer(ctx) {
  const wrap = document.createElement('div');
  wrap.className = 'drawer-comments';
  const form = document.createElement('form');
  form.className = 'comment-composer';
  const ta = document.createElement('textarea');
  ta.className = 'input-native comment-input';
  ta.rows = 2;
  ta.placeholder = 'Comment on all ' + ctx.tasks.length + '…';
  ta.setAttribute('aria-label', 'New comment on all selected tasks');
  ta.title = 'Ctrl+Enter to send to every selected task';
  keepDraft(ctx, 'comment', ta);
  const send = formButton(form, 'button-primary comment-send', icon('send-horizontal') + ' Send', { track: 'drawer.multi-comment' });
  send.setAttribute('aria-label', 'Send comment to all');
  form.append(ta, send);
  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    const body = ta.value.trim();
    if (body) ctx.addComment(body);
  });
  ta.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); form.requestSubmit(); }
  });
  wrap.appendChild(form);
  return wrap;
}

/** One paint of the multi drawer into `el`.
 *  @param {object} ctx  tasks, members, people, targets, draft, and the writes
 *         patch · setStatus · move · onLabels · addComment · addLink · onClose */
export function renderMulti(el, ctx) {
  const body = document.createElement('div');
  body.className = 'drawer-body drawer-multi';
  body.dataset.surface = 'drawer.multi';
  const status = shared(ctx.tasks, 'status');
  const segment = statusSegment(ctx, { status: status.value });
  if (status.mixed) segment.setAttribute('aria-label', 'Status: Multiple statuses');
  const due = dueBlock(ctx, { due: shared(ctx.tasks, 'due').value });
  if (status.mixed) due.prepend(mixedNote('Multiple statuses'));
  body.append(segment, due, composer(ctx), fields(ctx));
  el.replaceChildren(head(ctx), body);
  el.classList.remove('has-pinned-composer');
}

function mixedNote(text) {
  const p = document.createElement('p');
  p.className = 'drawer-label multi-mixed';
  p.textContent = text;
  return p;
}
