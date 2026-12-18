/* task-os — the prep's run sheet on the phone: one ordered list split by
 * section headers (Not sorted while it holds a task, then the buckets). No
 * drag: a tap opens a task's row in place, with its prep note, up / down
 * arrows and Move to…. An arrow past a section header changes the task's
 * bucket — up from a section's first task lands at the end of the section
 * above, down from its last at the start of the one below. */

'use strict';

import { bucketKebab, columnTasks, dot, el, iconButton, noteBox, prepHead, taskMeta } from './parts.js';

function place(ctx, taskId, bucketId, index) {
  ctx.write(ctx.base + '/place', 'PUT', { task_id: taskId, bucket_id: bucketId, index: index });
}

/** The sections in list order: Not sorted (only while it holds a task), then every bucket. */
function sections(ctx) {
  const out = [];
  if (columnTasks(ctx, null).length) out.push(null);
  ctx.data.buckets.forEach(function (b) { out.push(b.id); });
  return out;
}

/** Move a task one step up (-1) or down (1) through the sections. */
function step(ctx, t, by) {
  const secs = sections(ctx);
  const s = secs.indexOf(t.bucket_id);
  const col = columnTasks(ctx, t.bucket_id);
  const at = col.findIndex(function (x) { return x.id === t.id; });
  const to = at + by;
  if (to >= 0 && to < col.length) { place(ctx, t.id, t.bucket_id, to); return; }
  const next = secs[s + by];
  if (next === undefined) return;
  place(ctx, t.id, next, by < 0 ? null : 0);
}

function moveTo(ctx, t) {
  const sel = el('select', 'select-native prep-move-to');
  sel.setAttribute('aria-label', 'Move to');
  sel.dataset.track = 'prep.move-to';
  sel.dataset.focusKey = 'move-' + t.id;
  const lead = el('option', '', 'Move to…');
  lead.value = '';
  sel.appendChild(lead);
  [{ id: null, name: 'Not sorted' }].concat(ctx.data.buckets).forEach(function (b) {
    if (b.id === t.bucket_id) return;
    const o = el('option', '', b.name);
    o.value = b.id == null ? 'none' : String(b.id);
    sel.appendChild(o);
  });
  sel.addEventListener('change', function () {
    if (!sel.value) return;
    place(ctx, t.id, sel.value === 'none' ? null : Number(sel.value), null);
  });
  return sel;
}

function taskRow(ctx, t, first, last) {
  const li = el('li', 'prep-sheet-task');
  const open = ctx.openId === t.id;
  const head = el('button', 'prep-sheet-task-head');
  head.type = 'button';
  head.dataset.track = 'prep.sheet-task';
  head.dataset.focusKey = 'row-' + t.id;
  head.setAttribute('aria-expanded', String(open));
  head.append(el('span', 'prep-card-title', t.title), taskMeta(t));
  head.addEventListener('click', function () { ctx.openId = open ? null : t.id; ctx.redraw(); });
  li.appendChild(head);
  if (!open) return li;
  const panel = el('div', 'prep-sheet-panel');
  panel.appendChild(noteBox(ctx, {
    value: t.note, placeholder: 'Prep note', label: 'Prep note for ' + t.title,
    track: 'prep.task-note', key: 'task-note-' + t.id, rows: 2,
    path: ctx.base + '/tasks/' + t.id, body: function (text) { return { note: text }; },
  }));
  const tools = el('div', 'prep-sheet-tools');
  const up = iconButton({ glyph: 'arrow-up', label: 'Move up', track: 'prep.move-up' });
  up.dataset.focusKey = 'up-' + t.id;
  up.disabled = first;
  up.addEventListener('click', function () { step(ctx, t, -1); });
  const down = iconButton({ glyph: 'arrow-down', label: 'Move down', track: 'prep.move-down' });
  down.dataset.focusKey = 'down-' + t.id;
  down.disabled = last;
  down.addEventListener('click', function () { step(ctx, t, 1); });
  tools.append(up, down, moveTo(ctx, t));
  panel.appendChild(tools);
  li.appendChild(panel);
  return li;
}

function sectionHead(ctx, bucketId, count) {
  const i = ctx.data.buckets.findIndex(function (b) { return b.id === bucketId; });
  const b = i >= 0 ? ctx.data.buckets[i] : null;
  const head = el('li', 'prep-sheet-section');
  const title = el('h2', 'prep-column-title');
  if (b) title.appendChild(dot(b.colour));
  title.appendChild(el('span', 'prep-column-name', b ? b.name : 'Not sorted'));
  head.append(title, el('span', 'prep-column-count', String(count)));
  if (b) head.appendChild(bucketKebab(ctx, b, i, 'column'));
  return head;
}

export function renderSheet(ctx) {
  const root = el('div', 'prep-sheet');
  root.dataset.surface = 'prep.sheet';
  const list = el('ol', 'card prep-sheet-list');
  const secs = sections(ctx);
  secs.forEach(function (bid, s) {
    const tasks = columnTasks(ctx, bid);
    list.appendChild(sectionHead(ctx, bid, tasks.length));
    if (!tasks.length) list.appendChild(el('li', 'prep-column-empty', 'Nothing here yet: Move to… a task'));
    // an arrow stops only at the very top and bottom: past a header it changes the section
    tasks.forEach(function (t, i) {
      list.appendChild(taskRow(ctx, t, s === 0 && i === 0, s === secs.length - 1 && i === tasks.length - 1));
    });
  });
  if (!secs.length) list.appendChild(el('li', 'prep-column-empty', 'No open task carries “' + ctx.data.label.name + '”'));
  root.append(prepHead(ctx, 'Add section'), list);
  ctx.host.replaceChildren(root);
}
