/* task-os — Settings → Labels: the owner's labels, managed in one sheet.
 *
 * Every label in the owner's order: a grip to drag it (pointer), its colour
 * dot, its name and its open and closed task counts, then a ⋮ with Rename,
 * Colour…, Move up / Move down (the drag's keyboard and switch path), Clear
 * from tasks… and Delete…. New label sits under the list.
 *
 *   Rename        onto another label's name asks to merge the two first
 *   Colour…       the eight-hue palette as swatches; a tap applies it
 *   Clear         takes the label off its tasks and keeps it, for a label that
 *                 marks a recurring review; All (the default) or Closed only
 *   Delete        removes the label from every task and the list
 *
 * Clear and Delete each confirm, naming the count, then toast an Undo that
 * hands the task ids back to `POST /api/labels/restore`. Every write ends in
 * `opts.onLabels()`, which re-reads the label list and the task views.
 */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { createRowMenu } from '../../_vendored/controls/row-menu/row-menu.js';
import { api } from '../shared/api.js';
import { confirmDialog } from '../ui/confirm.js';
import { modalCard, onceClosed } from '../ui/modal.js';
import { promptText } from '../time/time-dialogs.js';
import { showToast } from '../../_vendored/surfaces/toast/toast.js';
import { labelDot } from '../labels/chip.js';
import { el } from '../time/dom.js';
import * as labelStore from '../labels/store.js';

function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }

/** The palette as swatches in the label dialog shell; resolves to the hue picked, or null. */
export function pickColour(label) {
  const dialog = document.getElementById('labelDialog');
  if (!dialog) return Promise.resolve(null);
  return new Promise(function (resolve) {
    let picked = null;
    const shell = modalCard({
      cardClass: 'label-colour-card', title: 'Colour', titleId: 'labelColourTitle',
      closeLabel: 'Cancel', onClose: function () { dialog.close(); },
    });
    shell.card.appendChild(el('p', 'parent-task muted', label.name));
    const row = el('div', 'label-swatches');
    row.setAttribute('role', 'group');
    row.setAttribute('aria-label', 'Colour for ' + label.name);
    labelStore.palette().forEach(function (hue) {
      const b = el('button', 'label-swatch label-dot');
      b.type = 'button';
      b.dataset.colour = hue;
      b.dataset.track = 'settings.label-colour';
      b.setAttribute('aria-label', hue);
      b.setAttribute('aria-pressed', String(hue === label.colour));
      b.addEventListener('click', function () { picked = hue; dialog.close(); });
      row.appendChild(b);
    });
    shell.card.appendChild(row);
    onceClosed(dialog, function () { resolve(picked === label.colour ? null : picked); });
    dialog.replaceChildren(shell.card);
    dialog.showModal();
  });
}

/** Clear's confirm: the one destructive action, its scope a segmented switch in
 *  the body (All by default) that the button's count follows. Resolves to
 *  `{closedOnly}` or null. */
function confirmClear(label) {
  const dialog = document.getElementById('confirmDialog');
  if (!dialog) return Promise.resolve(null);
  const total = (label.open || 0) + (label.closed || 0);
  return new Promise(function (resolve) {
    let answer = null;
    let closedOnly = false;
    const shell = modalCard({
      cardClass: 'confirm-card', title: 'Clear “' + label.name + '”?', titleId: 'confirmTitle',
      closeLabel: 'Cancel', onClose: function () { dialog.close(); },
    });
    const body = el('div', 'confirm-body');
    body.appendChild(el('p', '', 'Removes the label from its tasks. The label stays, ready for the next round.'));
    const go = el('button', 'button-tint danger detail-save-btn');
    go.type = 'button';
    go.dataset.track = 'settings.label-clear-go';
    function paint() { go.textContent = 'Clear from ' + plural(closedOnly ? label.closed : total, 'task', 'tasks'); }
    if (label.open && label.closed) {
      const seg = el('div', 'segmented label-clear-scope');
      seg.setAttribute('role', 'group');
      seg.setAttribute('aria-label', 'Which tasks');
      [[false, 'All · ' + total], [true, 'Closed only · ' + label.closed]].forEach(function (opt) {
        const b = el('button', 'segmented-item', opt[1]);
        b.type = 'button';
        b.dataset.track = 'settings.label-clear-scope';
        b.setAttribute('aria-pressed', String(opt[0] === closedOnly));
        b.addEventListener('click', function () {
          closedOnly = opt[0];
          seg.querySelectorAll('.segmented-item').forEach(function (x) { x.setAttribute('aria-pressed', String(x === b)); });
          paint();
        });
        seg.appendChild(b);
      });
      body.appendChild(seg);
    }
    paint();
    go.addEventListener('click', function () { answer = { closedOnly: closedOnly }; dialog.close(); });
    const actions = el('div', 'detail-actions');
    actions.appendChild(go);
    shell.card.append(body, actions);
    onceClosed(dialog, function () { resolve(answer); });
    dialog.replaceChildren(shell.card);
    dialog.showModal();
    shell.close.focus();   // never the destructive button: Enter must not clear unread
  });
}

// ------------------------------------------------------------ the writes
// Each takes `sheet` (built by mountLabelSettings): its `write` toasts a
// failure and answers null, its `changed` re-reads, redraws and toasts.

async function restore(sheet, body, what) {
  if (await sheet.write('/api/labels/restore', 'POST', body)) sheet.changed('Restored ' + what);
}

async function rename(sheet, l) {
  const name = await promptText({ title: 'Rename label', label: 'Name', value: l.name });
  if (!name) return;
  const twin = labelStore.all().find(function (x) { return x.id !== l.id && x.name.toLowerCase() === name.trim().toLowerCase(); });
  if (twin) {
    const ok = await confirmDialog({
      title: 'Merge into “' + twin.name + '”?',
      lines: ['A label called “' + twin.name + '” already exists. “' + l.name + '” goes, and its '
        + plural(l.open + l.closed, 'task gets', 'tasks get') + ' “' + twin.name + '” instead.'],
      action: 'Merge',
    });
    if (!ok) return;
  }
  const out = await sheet.write('/api/labels/' + l.id, 'PATCH', { name: name });
  if (out) sheet.changed(out.merged_from ? 'Merged into ' + out.name : 'Renamed to ' + out.name);
}

async function recolour(sheet, l) {
  const hue = await pickColour(l);
  if (hue && await sheet.write('/api/labels/' + l.id, 'PATCH', { colour: hue })) sheet.changed(null);
}

async function reorder(sheet, ids) {
  const out = await sheet.write('/api/labels/order', 'PUT', { ids: ids });
  if (out) { labelStore.replace(out.items); sheet.changed(null); }
}

async function move(sheet, l, by) {
  const ids = labelStore.all().map(function (x) { return x.id; });
  const at = ids.indexOf(l.id);
  const to = at + by;
  if (at < 0 || to < 0 || to >= ids.length) return;
  ids.splice(to, 0, ids.splice(at, 1)[0]);
  await reorder(sheet, ids);
}

async function clear(sheet, l) {
  const total = (l.open || 0) + (l.closed || 0);
  if (!total) { sheet.toast('No task carries “' + l.name + '”'); return; }
  const pick = await confirmClear(l);
  if (!pick) return;
  const out = await sheet.write('/api/labels/' + l.id + '/clear', 'POST', { closed_only: pick.closedOnly });
  if (!out) return;
  sheet.changed('Removed “' + l.name + '” from ' + plural(out.task_ids.length, 'task', 'tasks'), function () {
    return restore(sheet, { label_id: l.id, task_ids: out.task_ids }, '“' + l.name + '”');
  });
}

async function remove(sheet, l) {
  const total = (l.open || 0) + (l.closed || 0);
  const ok = await confirmDialog({
    title: 'Delete “' + l.name + '”?',
    lines: [total ? 'Removes it from ' + plural(total, 'task', 'tasks') + '. The tasks stay as they are.' : 'No task carries it.'],
    action: 'Delete',
  });
  if (!ok) return;
  const out = await sheet.write('/api/labels/' + l.id, 'DELETE');
  if (!out) return;
  const gone = out.label;
  sheet.changed('Deleted “' + l.name + '”', function () {
    return restore(sheet, { name: gone.name, colour: gone.colour, position: gone.position, task_ids: out.task_ids }, '“' + gone.name + '”');
  });
}

function menuItems(sheet, l, i, count) {
  return [
    // the label's prep board: Settings gives way to it (app.js routes #prep/<id>)
    { label: 'Prep board', glyph: 'layout-grid', onTap: function () { location.hash = '#prep/' + l.id; } },
    { label: 'Rename', glyph: 'pencil', onTap: function () { rename(sheet, l); } },
    { label: 'Colour…', glyph: 'palette', onTap: function () { recolour(sheet, l); } },
    { label: 'Move up', glyph: 'arrow-up', hidden: i === 0, onTap: function () { move(sheet, l, -1); } },
    { label: 'Move down', glyph: 'arrow-down', hidden: i === count - 1, onTap: function () { move(sheet, l, 1); } },
    { label: 'Clear from tasks…', glyph: 'eraser', onTap: function () { clear(sheet, l); } },
    { label: 'Delete…', glyph: 'trash-2', danger: true, onTap: function () { remove(sheet, l); } },
  ];
}

// -------------------------------------------------------------- the list
function clearDropMarks(ul) {
  ul.querySelectorAll('.is-drop-before, .is-drop-after').forEach(function (x) { x.classList.remove('is-drop-before', 'is-drop-after'); });
}

/** Drag by the grip: a line marks where the row lands (the pointer against each
 *  row's midpoint), and the release hands the whole new order to `onOrder` once. */
function wireDrag(ul, onOrder) {
  let drag = null;
  ul.addEventListener('pointerdown', function (ev) {
    const grip = ev.target.closest('.label-grip');
    if (!grip) return;
    ev.preventDefault();
    grip.setPointerCapture(ev.pointerId);
    drag = { li: grip.closest('li'), target: null, after: false };
    drag.li.classList.add('is-dragging');
  });
  ul.addEventListener('pointermove', function (ev) {
    if (!drag) return;
    clearDropMarks(ul);
    const rows = Array.from(ul.children).filter(function (x) { return x !== drag.li; });
    const over = rows.find(function (r) { return ev.clientY < r.getBoundingClientRect().bottom; }) || rows[rows.length - 1];
    if (!over) return;
    const box = over.getBoundingClientRect();
    drag.target = over;
    drag.after = ev.clientY > box.top + box.height / 2;
    over.classList.add(drag.after ? 'is-drop-after' : 'is-drop-before');
  });
  function end() {
    if (!drag) return;
    const d = drag;
    drag = null;
    d.li.classList.remove('is-dragging');
    clearDropMarks(ul);
    if (!d.target) return;
    const id = Number(d.li.dataset.id);
    const ids = Array.from(ul.children).map(function (x) { return Number(x.dataset.id); }).filter(function (x) { return x !== id; });
    ids.splice(ids.indexOf(Number(d.target.dataset.id)) + (d.after ? 1 : 0), 0, id);
    const before = labelStore.all().map(function (x) { return x.id; });
    if (ids.join(',') !== before.join(',')) onOrder(ids);
  }
  ul.addEventListener('pointerup', end);
  ul.addEventListener('pointercancel', end);
}

/** One label's row: grip, dot, name over its counts, then its ⋮. */
function labelRow(l) {
  const li = el('li', 'action-row');
  li.dataset.id = String(l.id);
  const main = el('div', 'action-row-main');
  const grip = el('span', 'label-grip');
  grip.innerHTML = icon('grip-vertical');
  grip.title = 'Drag to reorder';
  main.append(el('span', 'action-row-title', l.name),
    el('span', 'action-row-meta', l.open + ' open · ' + l.closed + ' closed'));
  const k = el('button', 'icon-button action-row-kebab');
  k.type = 'button';
  k.dataset.track = 'settings.label-menu';
  k.setAttribute('aria-label', 'Label actions: ' + l.name);
  k.setAttribute('aria-haspopup', 'menu');
  k.setAttribute('aria-expanded', 'false');
  k.innerHTML = icon('ellipsis-vertical');
  li.append(grip, labelDot(l), main, k);
  return { li: li, kebab: k };
}

function newLabelButton(sheet) {
  const add = el('button', 'button-surface label-new');
  add.type = 'button';
  add.dataset.track = 'settings.label-new';
  add.innerHTML = icon('plus');
  add.appendChild(document.createTextNode('New label'));
  add.addEventListener('click', async function () {
    const name = await promptText({ title: 'New label', label: 'Name', action: 'Add' });
    if (name && await sheet.write('/api/labels', 'POST', { name: name })) sheet.changed('Added ' + name.trim());
  });
  return add;
}

/**
 * @param {object} ctx  the Settings composer's ctx; `ctx.opts.onLabels()` re-reads after a write
 * @returns {{render: () => void, refreshValue: () => void}}
 */
export function mountLabelSettings(ctx) {
  const host = document.getElementById('labelsHost');
  const value = document.getElementById('labelsValue');
  const menu = createRowMenu({ className: 'label-admin-menu' });
  // The sheet is a modal in the top layer, so the page's toast would sit under
  // it: the sheet raises its own, the vendored in-dialog toast.
  const toastHost = document.getElementById('settingsSheetToast');
  const sheet = {
    toast: function (message, kind, action) { showToast(message, kind, { host: toastHost, action: action }); },
    write: async function (path, method, body) {
      try {
        return await api(path, { method: method, body: body });
      } catch (err) {
        sheet.toast(err.message || 'Could not change the label', 'error');
        return null;
      }
    },
    changed: async function (done, undo) {
      await ctx.opts.onLabels();
      render();
      if (done) sheet.toast(done, 'success', undo ? { label: 'Undo', onClick: undo } : undefined);
    },
  };

  function refreshValue() {
    if (value) value.textContent = plural(labelStore.all().length, 'label', 'labels');
  }

  function render() {
    refreshValue();
    if (!host) return;
    const labels = labelStore.all();
    const parts = [el('p', 'card-meta', 'Drag a label to set the order its chips, the picker and the filter use. '
      + 'Clear removes a label from its tasks and keeps the label for next time.')];
    if (labels.length) {
      const card = el('section', 'card action-list');
      const ul = el('ul', 'action-rows label-rows');
      labels.forEach(function (l, i) {
        const row = labelRow(l);
        // the vendored menu builds its own element: the surface id goes on what attach returns
        menu.attach('label-' + l.id, row.kebab, menuItems(sheet, l, i, labels.length)).dataset.surface = 'settings.label-menu';
        ul.appendChild(row.li);
      });
      wireDrag(ul, function (ids) { reorder(sheet, ids); });
      card.appendChild(ul);
      parts.push(card);
    } else {
      parts.push(el('p', 'label-empty', 'No labels yet. A label groups tasks however you like: a recurring review, a new project.'));
    }
    parts.push(newLabelButton(sheet));
    host.replaceChildren.apply(host, parts);
    menu.endRender();
  }

  return { render: render, refreshValue: refreshValue };
}
