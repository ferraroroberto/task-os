/* task-os — what the prep's three renderings share: the DOM helpers, a
 * note box that saves when left, the head of the board and the run sheet
 * (the session note, "N of M placed", Add and Walk through), and the bucket
 * menu. Each takes the prep view's `ctx` first (js/prep/view.js). */

'use strict';

import { icon } from '../../_vendored/icons/icons.js';
import { relDue } from '../../format.js';
import { promptText } from '../../time-dialogs.js';
import { pickColour } from '../settings/labels.js';
import { el } from '../time/dom.js';

export { el };

/** A glyph-only button: `{glyph, label, track}` (a declared usage-track builder). */
export function iconButton(o) {
  const b = el('button', 'icon-button');
  b.type = 'button';
  b.innerHTML = icon(o.glyph);
  b.setAttribute('aria-label', o.label);
  b.title = o.label;
  b.dataset.track = o.track;
  return b;
}

/** A labelled button: `{cls, glyph?, text, track}` (a declared usage-track builder). */
export function textButton(o) {
  const b = el('button', o.cls);
  b.type = 'button';
  if (o.glyph) b.innerHTML = icon(o.glyph);
  b.appendChild(document.createTextNode(o.text));
  b.dataset.track = o.track;
  return b;
}

export function dot(colour) {
  const d = el('span', 'label-dot');
  d.dataset.colour = colour;
  d.setAttribute('aria-hidden', 'true');
  return d;
}

/** A task's quiet line: its due (in the row's due tones) and its project. */
export function taskMeta(t) {
  const meta = el('span', 'prep-task-meta');
  if (t.due) {
    const due = relDue(t.due);
    // the shared tone map (components.css): overdue in attention, today in the accent
    meta.appendChild(el('span', 'prep-due' + (due.tone ? ' due-' + due.tone : ''), due.text));
  }
  if (t.root && t.root.title) meta.appendChild(el('span', 'prep-project', t.root.title));
  return meta;
}

/** A textarea that saves on leaving it when its text changed (a declared usage-track builder:
 *  `o.track` names the field). The save does
 *  not redraw: focus has already moved on, and the answer is kept quietly. */
export function noteBox(ctx, o) {
  const box = el('textarea', 'input-native prep-note');
  box.rows = o.rows || 2;
  box.value = o.value || '';
  box.placeholder = o.placeholder;
  box.setAttribute('aria-label', o.label);
  box.dataset.track = o.track;
  box.dataset.focusKey = o.key;
  box.maxLength = 4000;
  let saved = box.value;
  box.addEventListener('change', async function () {
    const text = box.value.trim();
    if (text === saved.trim()) return;
    if (await ctx.write(o.path, 'PATCH', o.body(text), { quiet: true })) saved = text;
  });
  return box;
}

/** The session note, the placed count and the two actions over the board and the run sheet. */
export function prepHead(ctx, addLabel) {
  const d = ctx.data;
  const head = el('div', 'prep-head');
  const note = noteBox(ctx, {
    value: d.note, placeholder: 'Session note: what this review is for, who joins',
    label: 'Session note', track: 'prep.session-note', key: 'session-note', rows: 2,
    path: ctx.base, body: function (text) { return { note: text }; },
  });
  const bar = el('div', 'prep-head-bar');
  const count = el('p', 'prep-count', d.placed + ' of ' + d.total + ' placed');
  count.setAttribute('aria-live', 'polite');
  const add = textButton({ cls: 'button-surface prep-add', glyph: 'plus', text: addLabel, track: 'prep.add-bucket' });
  add.addEventListener('click', function () { addBucket(ctx, addLabel); });
  const walk = textButton({ cls: 'button-primary prep-walk-start', glyph: 'play', text: 'Walk through', track: 'prep.walk-start' });
  walk.disabled = !d.total;
  walk.addEventListener('click', function () { location.hash = '#prep/' + d.label.id + '/walk'; });
  bar.append(count, add, walk);
  head.append(note, bar);
  return head;
}

async function addBucket(ctx, what) {
  const name = await promptText({ title: what, label: 'Name', action: 'Add' });
  if (name) await ctx.write(ctx.base + '/buckets', 'POST', { name: name });
}

/** Move bucket `id` by `by` places in the bucket order. */
export function moveBucket(ctx, id, by) {
  const ids = ctx.data.buckets.map(function (b) { return b.id; });
  const at = ids.indexOf(id);
  const to = at + by;
  if (at < 0 || to < 0 || to >= ids.length) return;
  ids.splice(to, 0, ids.splice(at, 1)[0]);
  ctx.write(ctx.base + '/buckets/order', 'PUT', { ids: ids });
}

/** The ⋮ of one bucket. `axis` names the moves: left / right on the board, up / down on the run sheet. */
export function bucketMenuItems(ctx, b, i, axis) {
  const n = ctx.data.buckets.length;
  const path = ctx.base + '/buckets/' + b.id;
  const back = axis === 'row' ? ['Move left', 'chevron-left', 'Move right', 'chevron-right'] : ['Move up', 'arrow-up', 'Move down', 'arrow-down'];
  return [
    { label: 'Rename', glyph: 'pencil', onTap: async function () {
      const name = await promptText({ title: 'Rename bucket', label: 'Name', value: b.name });
      if (name) ctx.write(path, 'PATCH', { name: name });
    } },
    { label: 'Colour…', glyph: 'palette', onTap: async function () {
      const hue = await pickColour(b);
      if (hue) ctx.write(path, 'PATCH', { colour: hue });
    } },
    { label: back[0], glyph: back[1], hidden: i === 0, onTap: function () { moveBucket(ctx, b.id, -1); } },
    { label: back[2], glyph: back[3], hidden: i === n - 1, onTap: function () { moveBucket(ctx, b.id, 1); } },
    { label: 'Remove', glyph: 'trash-2', danger: true, onTap: function () { ctx.write(path, 'DELETE'); } },
  ];
}

/** A bucket's ⋮ button, its menu attached through the view's one controller. */
export function bucketKebab(ctx, b, i, axis) {
  const k = iconButton({ glyph: 'ellipsis-vertical', label: 'Bucket actions: ' + b.name, track: 'prep.bucket-menu' });
  k.classList.add('action-row-kebab');
  k.setAttribute('aria-haspopup', 'menu');
  k.setAttribute('aria-expanded', 'false');
  ctx.menu.attach('bucket-' + b.id, k, bucketMenuItems(ctx, b, i, axis)).dataset.surface = 'prep.bucket-menu';
  return k;
}

/** The tasks of one column (a bucket id, or null for Not sorted), in order. */
export function columnTasks(ctx, bucketId) {
  return ctx.data.tasks.filter(function (t) { return t.bucket_id === bucketId; });
}
