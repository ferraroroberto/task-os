/* task-os — Settings → Labels (#1020): the owner's labels, managed in one sheet.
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

import { icon } from '../../_vendored/icons/icons.js';
import { createRowMenu } from '../../_vendored/row-menu/row-menu.js';
import { api } from '../../api.js';
import { confirmDialog } from '../../confirm.js';
import { modalCard, onceClosed } from '../../modal.js';
import { promptText } from '../../time-dialogs.js';
import { showToast } from '../../_vendored/toast/toast.js';
import { labelDot } from '../labels/chip.js';
import * as labelStore from '../labels/store.js';

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }

/** The vendored menu builds its own element, so the app stamps the surface id on what `attach` returns. */
function surfaceMenu(ctl) {
  const attach = ctl.attach;
  ctl.attach = function (key, anchor, items, opts) {
    const menu = attach(key, anchor, items, opts);
    menu.dataset.surface = 'settings.label-menu';
    return menu;
  };
  return ctl;
}

/** The palette as swatches in the label dialog shell; resolves to the hue picked, or null. */
function pickColour(label) {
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

/**
 * @param {object} ctx  the Settings composer's ctx; `ctx.opts.onLabels()` re-reads after a write
 * @returns {{render: () => void, refreshValue: () => void}}
 */
export function mountLabelSettings(ctx) {
  const host = document.getElementById('labelsHost');
  const value = document.getElementById('labelsValue');
  const menu = surfaceMenu(createRowMenu({ className: 'label-admin-menu' }));
  // The sheet is a modal in the top layer, so the page's toast would sit under
  // it: the sheet raises its own, the vendored in-dialog toast.
  const toastHost = document.getElementById('settingsSheetToast');
  function toast(message, kind, action) {
    showToast(message, kind, { host: toastHost, action: action });
  }

  function refreshValue() {
    if (value) value.textContent = plural(labelStore.all().length, 'label', 'labels');
  }

  async function changed(done, undo) {
    await ctx.opts.onLabels();
    render();
    if (done) toast(done, 'success', undo ? { label: 'Undo', onClick: undo } : undefined);
  }

  async function write(path, method, body) {
    try {
      return await api(path, { method: method, body: body });
    } catch (err) {
      toast(err.message || 'Could not change the label', 'error');
      return null;
    }
  }

  async function restore(body, what) {
    if (await write('/api/labels/restore', 'POST', body)) changed('Restored ' + what);
  }

  async function rename(l) {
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
    const out = await write('/api/labels/' + l.id, 'PATCH', { name: name });
    if (out) changed(out.merged_from ? 'Merged into ' + out.name : 'Renamed to ' + out.name);
  }

  async function recolour(l) {
    const hue = await pickColour(l);
    if (hue && await write('/api/labels/' + l.id, 'PATCH', { colour: hue })) changed(null);
  }

  async function move(l, by) {
    const ids = labelStore.all().map(function (x) { return x.id; });
    const at = ids.indexOf(l.id);
    const to = at + by;
    if (at < 0 || to < 0 || to >= ids.length) return;
    ids.splice(to, 0, ids.splice(at, 1)[0]);
    await reorder(ids);
  }

  async function reorder(ids) {
    const out = await write('/api/labels/order', 'PUT', { ids: ids });
    if (out) { labelStore.replace(out.items); changed(null); }
  }

  async function clear(l) {
    const total = (l.open || 0) + (l.closed || 0);
    if (!total) { toast('No task carries “' + l.name + '”'); return; }
    const pick = await confirmClear(l);
    if (!pick) return;
    const out = await write('/api/labels/' + l.id + '/clear', 'POST', { closed_only: pick.closedOnly });
    if (!out) return;
    changed('Removed “' + l.name + '” from ' + plural(out.task_ids.length, 'task', 'tasks'), function () {
      return restore({ label_id: l.id, task_ids: out.task_ids }, '“' + l.name + '”');
    });
  }

  async function remove(l) {
    const total = (l.open || 0) + (l.closed || 0);
    const ok = await confirmDialog({
      title: 'Delete “' + l.name + '”?',
      lines: [total ? 'Removes it from ' + plural(total, 'task', 'tasks') + '. The tasks stay as they are.' : 'No task carries it.'],
      action: 'Delete',
    });
    if (!ok) return;
    const out = await write('/api/labels/' + l.id, 'DELETE');
    if (!out) return;
    const gone = out.label;
    changed('Deleted “' + l.name + '”', function () {
      return restore({ name: gone.name, colour: gone.colour, position: gone.position, task_ids: out.task_ids }, '“' + gone.name + '”');
    });
  }

  function items(l, i, count) {
    return [
      { label: 'Rename', glyph: 'pencil', onTap: function () { rename(l); } },
      { label: 'Colour…', glyph: 'palette', onTap: function () { recolour(l); } },
      { label: 'Move up', glyph: 'arrow-up', hidden: i === 0, onTap: function () { move(l, -1); } },
      { label: 'Move down', glyph: 'arrow-down', hidden: i === count - 1, onTap: function () { move(l, 1); } },
      { label: 'Clear from tasks…', glyph: 'eraser', onTap: function () { clear(l); } },
      { label: 'Delete…', glyph: 'trash-2', danger: true, onTap: function () { remove(l); } },
    ];
  }

  /** Drag by the grip: the row follows the pointer's midpoint test, a line
   *  marks where it lands, and the release writes the whole order once. */
  function wireDrag(ul) {
    let drag = null;
    ul.addEventListener('pointerdown', function (ev) {
      const grip = ev.target.closest('.label-grip');
      if (!grip) return;
      const li = grip.closest('li');
      ev.preventDefault();
      grip.setPointerCapture(ev.pointerId);
      drag = { li: li, grip: grip, target: null, after: false };
      li.classList.add('is-dragging');
    });
    ul.addEventListener('pointermove', function (ev) {
      if (!drag) return;
      ul.querySelectorAll('.is-drop-before, .is-drop-after').forEach(function (x) { x.classList.remove('is-drop-before', 'is-drop-after'); });
      const rows = Array.from(ul.children).filter(function (x) { return x !== drag.li; });
      const over = rows.find(function (r) { const b = r.getBoundingClientRect(); return ev.clientY < b.bottom; }) || rows[rows.length - 1];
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
      ul.querySelectorAll('.is-drop-before, .is-drop-after').forEach(function (x) { x.classList.remove('is-drop-before', 'is-drop-after'); });
      if (!d.target) return;
      const ids = Array.from(ul.children).map(function (x) { return Number(x.dataset.id); });
      const from = ids.indexOf(Number(d.li.dataset.id));
      ids.splice(from, 1);
      const to = ids.indexOf(Number(d.target.dataset.id)) + (d.after ? 1 : 0);
      ids.splice(to, 0, Number(d.li.dataset.id));
      const before = labelStore.all().map(function (x) { return x.id; });
      if (ids.join(',') !== before.join(',')) reorder(ids);
    }
    ul.addEventListener('pointerup', end);
    ul.addEventListener('pointercancel', end);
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
        const li = el('li', 'action-row');
        li.dataset.id = String(l.id);
        const main = el('div', 'action-row-main');
        const grip = el('span', 'label-grip');
        grip.innerHTML = icon('grip-vertical');
        grip.title = 'Drag to reorder';
        const text = el('span', 'action-row-text');
        text.append(el('span', 'action-row-title', l.name),
          el('span', 'action-row-meta', l.open + ' open · ' + l.closed + ' closed'));
        main.append(grip, labelDot(l), text);
        const k = el('button', 'icon-button action-row-kebab');
        k.type = 'button';
        k.dataset.track = 'settings.label-menu';
        k.setAttribute('aria-label', 'Label actions: ' + l.name);
        k.setAttribute('aria-haspopup', 'menu');
        k.setAttribute('aria-expanded', 'false');
        k.innerHTML = icon('ellipsis-vertical');
        menu.attach('label-' + l.id, k, items(l, i, labels.length));
        li.append(main, k);
        ul.appendChild(li);
      });
      wireDrag(ul);
      card.appendChild(ul);
      parts.push(card);
    } else {
      parts.push(el('p', 'label-empty', 'No labels yet. A label groups tasks however you like: a recurring review, a new project.'));
    }
    const add = el('button', 'button-surface label-new');
    add.type = 'button';
    add.dataset.track = 'settings.label-new';
    add.innerHTML = icon('plus');
    add.appendChild(document.createTextNode('New label'));
    add.addEventListener('click', async function () {
      const name = await promptText({ title: 'New label', label: 'Name', action: 'Add' });
      if (name && await write('/api/labels', 'POST', { name: name })) changed('Added ' + name.trim());
    });
    parts.push(add);
    host.replaceChildren.apply(host, parts);
    menu.endRender();
  }

  return { render: render, refreshValue: refreshValue };
}
