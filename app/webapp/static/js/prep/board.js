/* task-os — the prep board: Not sorted, then one column per bucket, in a
 * grid that packs onto further rows (four columns to a row at most), so every
 * bucket is on one screen and nothing scrolls sideways.
 *
 * Two ways to place a task, both ending in one `PUT …/place`:
 *   drag      a mouse drags a card; a line marks where it lands (the pointer
 *             against each card's midpoint), and dropping on a column's empty
 *             space puts it at the end
 *   pick      a tap or Enter picks a card up; a tap on another card puts it
 *             before that one, *Place here* at a column's foot puts it at the
 *             end, the card itself or Escape puts it down — how a touch
 *             screen and the keyboard place, with no drag
 */

'use strict';

import { bucketKebab, columnTasks, dot, el, noteBox, prepHead, taskMeta, textButton } from './parts.js';
import { icon } from '../../_vendored/icons/icons.js';

function place(ctx, taskId, bucketId, index) {
  ctx.picked = null;
  ctx.write(ctx.base + '/place', 'PUT', { task_id: taskId, bucket_id: bucketId, index: index });
}

function card(ctx, t, bucketId) {
  const c = el('button', 'prep-card');
  c.type = 'button';
  c.dataset.id = String(t.id);
  c.dataset.focusKey = 'card-' + t.id;
  c.dataset.track = 'prep.card';
  c.draggable = true;
  const picked = ctx.picked === t.id;
  c.setAttribute('aria-pressed', String(picked));
  c.appendChild(el('span', 'prep-card-title', t.title));
  const meta = taskMeta(t);
  if (t.note) {
    const n = el('span', 'prep-card-noted');
    n.innerHTML = icon('message-square');
    n.title = t.note;
    meta.appendChild(n);
  }
  c.appendChild(meta);
  c.setAttribute('aria-label', t.title + (picked ? ', picked up: choose where it goes' : ''));
  c.addEventListener('click', function () {
    if (ctx.picked == null || picked) { ctx.picked = picked ? null : t.id; ctx.redraw(); return; }
    // before this card, counted among the column's other tasks (the picked one may be in it)
    const others = columnTasks(ctx, bucketId).filter(function (x) { return x.id !== ctx.picked; });
    place(ctx, ctx.picked, bucketId, others.findIndex(function (x) { return x.id === t.id; }));
  });
  c.addEventListener('dragstart', function (ev) {
    ctx.picked = null;
    ctx.dragId = t.id;
    ev.dataTransfer.effectAllowed = 'move';
    ev.dataTransfer.setData('text/plain', String(t.id));
    c.classList.add('is-dragging');
  });
  c.addEventListener('dragend', function () { ctx.dragId = null; c.classList.remove('is-dragging'); });
  return c;
}

function clearMarks(board) {
  board.querySelectorAll('.is-drop-before, .is-drop-end').forEach(function (x) { x.classList.remove('is-drop-before', 'is-drop-end'); });
}

/** Where a drop at `y` lands in `list`: the index among the other cards, and the card it goes before. */
function dropSlot(list, y, dragId) {
  const cards = Array.from(list.querySelectorAll('.prep-card')).filter(function (x) { return Number(x.dataset.id) !== dragId; });
  const at = cards.findIndex(function (x) { const r = x.getBoundingClientRect(); return y < r.top + r.height / 2; });
  return at < 0 ? { index: cards.length, before: null } : { index: at, before: cards[at] };
}

function wireDrop(ctx, board, list, bucketId) {
  list.addEventListener('dragover', function (ev) {
    if (ctx.dragId == null) return;
    ev.preventDefault();
    ev.dataTransfer.dropEffect = 'move';
    clearMarks(board);
    const slot = dropSlot(list, ev.clientY, ctx.dragId);
    if (slot.before) slot.before.classList.add('is-drop-before'); else list.classList.add('is-drop-end');
  });
  list.addEventListener('dragleave', function (ev) { if (!list.contains(ev.relatedTarget)) clearMarks(board); });
  list.addEventListener('drop', function (ev) {
    if (ctx.dragId == null) return;
    ev.preventDefault();
    clearMarks(board);
    const id = ctx.dragId;
    ctx.dragId = null;
    place(ctx, id, bucketId, dropSlot(list, ev.clientY, id).index);
  });
}

function column(ctx, board, b, i) {
  const bucketId = b ? b.id : null;
  const tasks = columnTasks(ctx, bucketId);
  const col = el('section', 'card prep-column');
  col.dataset.bucket = b ? String(b.id) : 'none';
  const head = el('div', 'prep-column-head');
  const title = el('h2', 'prep-column-title');
  if (b) title.appendChild(dot(b.colour));
  title.appendChild(el('span', 'prep-column-name', b ? b.name : 'Not sorted'));
  head.append(title, el('span', 'prep-column-count', String(tasks.length)));
  if (b) head.appendChild(bucketKebab(ctx, b, i, 'row'));
  col.setAttribute('aria-label', (b ? b.name : 'Not sorted') + ', ' + tasks.length + (tasks.length === 1 ? ' task' : ' tasks'));
  col.appendChild(head);
  if (b) {
    col.appendChild(noteBox(ctx, {
      value: b.note, placeholder: 'Notes for this bucket', label: 'Notes for ' + b.name,
      track: 'prep.bucket-note', key: 'bucket-note-' + b.id, rows: 2,
      path: ctx.base + '/buckets/' + b.id, body: function (text) { return { note: text }; },
    }));
  }
  const list = el('div', 'prep-column-list');
  tasks.forEach(function (t) { list.appendChild(card(ctx, t, bucketId)); });
  if (!tasks.length) list.appendChild(el('p', 'prep-column-empty', b ? 'Drag tasks here'
    : ctx.data.total ? 'Every task is placed' : 'No open task carries “' + ctx.data.label.name + '”'));
  if (ctx.picked != null && !tasks.some(function (t) { return t.id === ctx.picked; })) {
    const here = textButton({ cls: 'button-ghost prep-place-here', glyph: 'corner-down-right', text: 'Place here', track: 'prep.place-here' });
    here.dataset.focusKey = 'place-' + (b ? b.id : 'none');
    here.addEventListener('click', function () { place(ctx, ctx.picked, bucketId, null); });
    list.appendChild(here);
  }
  wireDrop(ctx, board, list, bucketId);
  col.appendChild(list);
  return col;
}

export function renderBoard(ctx) {
  const root = el('div', 'prep-board');
  root.dataset.surface = 'prep.board';
  root.classList.toggle('is-picking', ctx.picked != null);
  const grid = el('div', 'prep-columns');
  grid.appendChild(column(ctx, root, null, -1));
  ctx.data.buckets.forEach(function (b, i) { grid.appendChild(column(ctx, root, b, i)); });
  root.append(prepHead(ctx, 'Add bucket'), grid);
  ctx.host.replaceChildren(root);
}
