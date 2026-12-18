/* task-os — the prep's walk-through: one bucket at a time. The buckets stay
 * on screen as a bar (each with its covered count; a tap jumps to it); under
 * it the bucket's note and its tasks in order, each with a *covered* tick and
 * its prep note. A task's title opens it in the app's own drawer, docked on
 * the right on a wide screen. Previous / Next step through; the last step
 * ends with *Clear this prep*, behind a confirm. Not sorted is a last step
 * of its own while it holds a task. */

'use strict';

import { icon } from '../../_vendored/icons/icons.js';
import { confirmDialog } from '../../confirm.js';
import { toast } from '../../toast.js';
import { columnTasks, dot, el, noteBox, taskMeta, textButton } from './parts.js';

function steps(ctx) {
  const out = ctx.data.buckets.slice();
  if (columnTasks(ctx, null).length) out.push({ id: null, name: 'Not sorted', colour: 'grey', note: null });
  return out;
}

function covered(tasks) { return tasks.filter(function (t) { return t.covered; }).length; }

function rail(ctx, all) {
  const bar = el('nav', 'prep-rail');
  bar.setAttribute('aria-label', 'Buckets');
  const list = el('ol', 'prep-rail-list');
  all.forEach(function (b, i) {
    const tasks = columnTasks(ctx, b.id);
    const li = el('li');
    const btn = el('button', 'prep-rail-step');
    btn.type = 'button';
    btn.dataset.track = 'prep.walk-step';
    btn.dataset.focusKey = 'step-' + i;
    if (i === ctx.step) btn.setAttribute('aria-current', 'step');
    const done = tasks.length && covered(tasks) === tasks.length;
    if (done) btn.dataset.done = 'true';
    btn.append(dot(b.colour), el('span', 'prep-rail-name', b.name),
      el('span', 'prep-rail-count', covered(tasks) + '/' + tasks.length));
    btn.addEventListener('click', function () { ctx.step = i; ctx.redraw(); });
    li.appendChild(btn);
    list.appendChild(li);
  });
  bar.appendChild(list);
  return bar;
}

function taskItem(ctx, t) {
  const li = el('li', 'prep-walk-task');
  li.dataset.covered = String(t.covered);
  const tick = el('button', 'icon-button prep-tick');
  tick.type = 'button';
  tick.dataset.track = 'prep.covered';
  tick.dataset.focusKey = 'tick-' + t.id;
  tick.setAttribute('aria-pressed', String(t.covered));
  tick.setAttribute('aria-label', 'Covered: ' + t.title);
  tick.title = t.covered ? 'Covered' : 'Mark covered';
  tick.innerHTML = icon(t.covered ? 'square-check' : 'square');
  tick.addEventListener('click', function () { ctx.write(ctx.base + '/tasks/' + t.id, 'PATCH', { covered: !t.covered }); });
  const body = el('div', 'prep-walk-body');
  const open = el('button', 'prep-walk-title');
  open.type = 'button';
  open.dataset.track = 'prep.open-task';
  open.textContent = t.title;
  open.addEventListener('click', function () { ctx.opts.onOpenTask(t.id); });
  body.append(open, taskMeta(t), noteBox(ctx, {
    value: t.note, placeholder: 'Prep note', label: 'Prep note for ' + t.title,
    track: 'prep.task-note', key: 'task-note-' + t.id, rows: 1,
    path: ctx.base + '/tasks/' + t.id, body: function (text) { return { note: text }; },
  }));
  li.append(tick, body);
  return li;
}

async function clearPrep(ctx) {
  const name = ctx.data.label.name;
  const ok = await confirmDialog({
    title: 'Clear this prep?',
    lines: ['Removes the buckets, their order, the notes and the covered ticks prepared for “' + name + '”.',
      'The tasks and their label stay as they are.'],
    action: 'Clear prep',
  });
  if (!ok) return;
  if (await ctx.write(ctx.base, 'DELETE', undefined, { quiet: true })) {
    toast('Cleared the prep for “' + name + '”', 'success');
    location.hash = '#prep/' + ctx.data.label.id;
  }
}

function footer(ctx, all) {
  const foot = el('div', 'prep-walk-foot');
  const prev = textButton({ cls: 'button-surface', glyph: 'chevron-left', text: 'Previous', track: 'prep.walk-prev' });
  prev.dataset.focusKey = 'walk-prev';
  prev.disabled = ctx.step === 0;
  prev.addEventListener('click', function () { ctx.step -= 1; ctx.redraw(); });
  foot.appendChild(prev);
  if (ctx.step < all.length - 1) {
    const next = textButton({ cls: 'button-primary', text: 'Next: ' + all[ctx.step + 1].name, track: 'prep.walk-next' });
    next.dataset.focusKey = 'walk-next';
    next.insertAdjacentHTML('beforeend', icon('chevron-right'));
    next.addEventListener('click', function () { ctx.step += 1; ctx.redraw(); window.scrollTo(0, 0); });
    foot.appendChild(next);
  } else {
    const clear = textButton({ cls: 'button-tint danger', glyph: 'eraser', text: 'Clear this prep', track: 'prep.clear' });
    clear.addEventListener('click', function () { clearPrep(ctx); });
    foot.appendChild(clear);
  }
  return foot;
}

export function renderWalk(ctx) {
  const root = el('div', 'prep-walk');
  root.dataset.surface = 'prep.walk';
  const back = textButton({ cls: 'button-ghost prep-back', glyph: 'chevron-left', text: 'Back to the board', track: 'prep.walk-back' });
  back.addEventListener('click', function () { location.hash = '#prep/' + ctx.data.label.id; });
  const all = steps(ctx);
  if (!all.length) {
    root.append(back, el('p', 'prep-column-empty', 'Add a bucket on the board first, then walk through it here.'));
    ctx.host.replaceChildren(root);
    return;
  }
  ctx.step = Math.max(0, Math.min(ctx.step, all.length - 1));
  const b = all[ctx.step];
  const tasks = columnTasks(ctx, b.id);
  const sec = el('section', 'card prep-walk-card');
  const h = el('h2', 'prep-walk-heading');
  h.append(dot(b.colour), el('span', '', b.name));
  sec.append(h, el('p', 'card-meta', 'Bucket ' + (ctx.step + 1) + ' of ' + all.length + ' · '
    + covered(tasks) + ' of ' + tasks.length + ' covered'));
  if (b.id != null) {
    sec.appendChild(noteBox(ctx, {
      value: b.note, placeholder: 'Notes for this bucket', label: 'Notes for ' + b.name,
      track: 'prep.bucket-note', key: 'bucket-note-' + b.id, rows: 2,
      path: ctx.base + '/buckets/' + b.id, body: function (text) { return { note: text }; },
    }));
  }
  const list = el('ol', 'prep-walk-list');
  tasks.forEach(function (t) { list.appendChild(taskItem(ctx, t)); });
  if (!tasks.length) list.appendChild(el('li', 'prep-column-empty', 'No task in this bucket.'));
  sec.appendChild(list);
  root.append(back, rail(ctx, all), sec, footer(ctx, all));
  ctx.host.replaceChildren(root);
}
