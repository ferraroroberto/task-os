/* task-os — the filter sheet's one multi-pick dropdown: status, person and
 * labels are each one of these. Closed it looks like the sheet's selects and
 * holds the picked values as removable chips, or its resting words. Open it is
 * a list of ticks floating over the rows below, so nothing under the pointer
 * moves when it closes, with a search box once the list is long. A tick or a
 * chip applies at once, and the list stays open for the next one.
 */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { labelDot } from '../labels/chip.js';

/** A list longer than this gets a search box. */
export const LONG_LIST = 8;

/** The All row's value and chip id; no option carries it. */
const ALL = 'all';

function finePointer() { return window.matchMedia('(pointer: fine)').matches; }

/** One picked value: the fleet chip with its × on a button that removes it. */
function chipButton(value, option, onRemove) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'filter-pill';
  b.dataset.value = value;
  b.dataset.track = 'filters.chip';
  b.setAttribute('aria-label', 'Remove ' + option.label);
  b.title = 'Remove ' + option.label;
  const chip = document.createElement('span');
  chip.className = 'chip';
  if (option.dot) chip.appendChild(labelDot(option.dot));
  const text = document.createElement('span');
  text.className = 'chip-label';
  text.textContent = option.label;
  chip.appendChild(text);
  chip.insertAdjacentHTML('beforeend', icon('x'));
  b.appendChild(chip);
  b.addEventListener('click', function () { onRemove(value); });
  return b;
}

/** One entry of the open list: a tick, the label's dot where it has one, the name. */
function tickRow(name, option, checked, onTick) {
  const row = document.createElement('label');
  row.className = 'filter-check';
  row.dataset.value = option.value;
  const cb = document.createElement('input');
  cb.dataset.track = 'filters.option';
  cb.type = 'checkbox';
  cb.className = 'check';
  cb.name = name;
  cb.value = option.value;
  cb.checked = checked;
  cb.addEventListener('change', function () { onTick(option.value, cb.checked); });
  row.appendChild(cb);
  if (option.dot) row.appendChild(labelDot(option.dot));
  row.appendChild(document.createTextNode(option.label));
  return row;
}

function searchBox(noun, count) {
  const input = document.createElement('input');
  input.type = 'search';
  input.className = 'input-native filter-pick-search';
  input.dataset.track = 'filters.search';
  input.placeholder = 'Search ' + count + ' ' + noun;
  input.setAttribute('aria-label', 'Search ' + noun);
  input.autocomplete = 'off';
  return input;
}

/** The picked values in the list's own order (the order the URL has always
 *  written), then any the list does not know, so none is dropped unseen. */
export function inListOrder(options, values) {
  const known = options.map(function (o) { return o.value; });
  return known.filter(function (v) { return values.indexOf(v) >= 0; })
    .concat(values.filter(function (v) { return known.indexOf(v) < 0; }));
}

/** Do `values` hold every option? */
function holdsAll(options, values) {
  return options.every(function (x) { return values.indexOf(x.value) >= 0; });
}

/** The open list's rows: one tick per option shown, the All row ahead of them. */
function listRows(o, shown, isTicked, tick, tickAll) {
  const rows = shown.map(function (x) { return tickRow(o.name, x, isTicked(x.value), tick); });
  if (o.all) rows.unshift(tickRow(o.name + '-all', { value: ALL, label: o.all.label }, isTicked(ALL), tickAll));
  return rows;
}

/** One row moved others: set the ticks in place, so the focus stays put. */
function syncTicks(list, isTicked) {
  list.querySelectorAll('input').forEach(function (cb) { cb.checked = isTicked(cb.value); });
}

/** The closed control and the hidden list: the nodes `multiPick` wires up. */
function skeleton(o) {
  const root = document.createElement('div');
  root.className = 'filter-pick';
  root.dataset.name = o.name;
  const field = document.createElement('div');
  field.className = 'filter-pick-field';
  const chips = document.createElement('div');
  chips.className = 'filter-pick-chips';
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'filter-pick-open';
  toggle.dataset.track = 'filters.dropdown';
  toggle.setAttribute('aria-expanded', 'false');
  toggle.setAttribute('aria-controls', 'filterPick-' + o.name);
  field.append(chips, toggle);
  field.insertAdjacentHTML('beforeend', icon('chevron-down', 'settings-row-chevron'));
  const panel = document.createElement('div');
  panel.className = 'filter-pick-panel';
  panel.id = 'filterPick-' + o.name;
  panel.dataset.surface = 'strip.filter-picker';
  panel.hidden = true;
  const search = o.search ? searchBox(o.search.noun, o.options.length) : null;
  const note = document.createElement('p');
  note.className = 'filter-pick-note muted';
  note.setAttribute('aria-live', 'polite');
  const list = document.createElement('div');
  list.className = 'filter-pick-list';
  list.setAttribute('role', 'group');
  list.setAttribute('aria-label', o.label);
  if (search) panel.appendChild(search);
  panel.append(note, list);
  root.append(field, panel);
  return { root: root, field: field, chips: chips, toggle: toggle, panel: panel, search: search, note: note, list: list };
}

/** Open / shut, and every way out of an open list: the button again, a click
 *  elsewhere, Tab past it, Escape (which must not close the sheet with it). */
function wireOpening(ui, onOpen) {
  function outside(ev) {
    if (!ui.root.isConnected || !ui.root.contains(ev.target)) close();
  }
  function tabbedAway(ev) {
    if (ev.key === 'Tab' && !ui.root.contains(document.activeElement)) close();
  }
  // heard on the document: WebKit leaves the focus on the dialog after a click
  // on a button or a tick, so the key never passes through this control
  function escape(ev) {
    if (ev.key !== 'Escape') return;
    const dialog = ui.root.closest('dialog');
    if (!ui.root.isConnected || (dialog && !dialog.open)) { close(); return; }
    ev.preventDefault();
    ev.stopPropagation();
    close();
    ui.toggle.focus();
  }
  function close() {
    ui.panel.hidden = true;
    ui.toggle.setAttribute('aria-expanded', 'false');
    document.removeEventListener('click', outside, true);
    document.removeEventListener('keydown', escape, true);
    document.removeEventListener('keyup', tabbedAway, true);
  }
  function open() {
    if (ui.search) ui.search.value = '';
    onOpen();
    ui.panel.hidden = false;
    ui.toggle.setAttribute('aria-expanded', 'true');
    document.addEventListener('click', outside, true);
    document.addEventListener('keydown', escape, true);
    document.addEventListener('keyup', tabbedAway, true);
    // a keyboard that opens over a phone's list hides what it offers
    if (ui.search && finePointer()) ui.search.focus({ preventScroll: true });
    ui.panel.scrollIntoView({ block: 'nearest' });
  }
  // the whole closed control opens it (its chevron too); a chip only removes
  ui.field.addEventListener('click', function (ev) {
    if (ev.target.closest('.filter-pill')) return;
    if (ui.panel.hidden) open(); else close();
  });
}

/**
 * @param {object} o
 * @param {string} o.name      the control's name, on the ticks and the root
 * @param {string} o.label     the row's label, in the button's accessible name
 * @param {string} o.resting   what the closed control says with nothing picked
 * @param {Array<{value: string, label: string, dot?: object}>} o.options  the
 *        whole list, in the order picked values are reported
 * @param {string[]} o.selected
 * @param {{label: string, reset: string[], narrowing: string[]}} [o.all]  a
 *        first row that ticks every option, drawn as one chip while they all
 *        are; un-ticking it picks `reset`, and un-ticking any one option then
 *        drops `narrowing` with it (those would narrow what is left)
 * @param {(value: string) => string} [o.unknown]  the chip's words for a
 *        picked value the list does not hold
 * @param {{noun: string, match: (query: string, picked: string[]) => Array,
 *          empty: (query: string) => string, recentLabel?: string,
 *          excludesPicked?: boolean}} [o.search]  a long list's search box:
 *        `match` answers what to draw, `empty` why nothing is
 * @param {(next: string[], added: string|null) => void} o.onChange
 * @returns {HTMLElement}
 */
export function multiPick(o) {
  let picked = inListOrder(o.options, o.selected.map(String));
  const ui = skeleton(o);

  function optionOf(value) {
    return o.options.find(function (x) { return x.value === value; })
      || { value: value, label: o.unknown ? o.unknown(value) : value };
  }

  function isAll() { return !!o.all && holdsAll(o.options, picked); }

  function isTicked(value) { return value === ALL ? isAll() : picked.indexOf(value) >= 0; }

  function chips() {
    if (!isAll()) return picked.map(function (v) { return chipButton(v, optionOf(v), remove); });
    return [chipButton(ALL, o.all, function () { replace(o.all.reset); })];
  }

  function drawField() {
    ui.chips.replaceChildren.apply(ui.chips, chips());
    const words = isAll() ? [o.all.label] : picked.map(function (v) { return optionOf(v).label; });
    // only the button's words change: it is never rebuilt, so it keeps the focus
    ui.toggle.textContent = picked.length ? '' : o.resting;
    ui.toggle.setAttribute('aria-label', o.label + ': ' + (words.length ? words.join(', ') : o.resting));
  }

  function drawList() {
    const query = ui.search ? ui.search.value.trim() : '';
    const shown = o.search ? o.search.match(query, picked) : o.options;
    ui.list.replaceChildren.apply(ui.list, listRows(o, shown, isTicked, tick, tickAll));
    let note = '';
    if (o.search && !shown.length) note = o.search.empty(query);
    else if (o.search && !query) note = o.search.recentLabel || '';
    ui.note.textContent = note;
    ui.note.hidden = !note;
  }

  function apply(next, added) {
    picked = inListOrder(o.options, next);
    drawField();
    // more chips make the control taller and push the open list down: keep it in view
    if (!ui.panel.hidden) ui.panel.scrollIntoView({ block: 'nearest' });
    o.onChange(picked.slice(), added);
  }

  function tickAll(_, on) {
    apply(on ? o.options.map(function (x) { return x.value; }) : o.all.reset, null);
    syncTicks(ui.list, isTicked);
  }

  function replace(next) {
    apply(next, null);
    if (!ui.panel.hidden) drawList();
    ui.toggle.focus();
  }

  function tick(value, on) {
    const leaving = !on && isAll() ? o.all.narrowing.concat([value]) : [value];
    apply(on ? picked.concat([value]) : picked.filter(function (v) { return leaving.indexOf(v) < 0; }), on ? value : null);
    if (o.all) syncTicks(ui.list, isTicked);
    // a list that leaves the picked out redraws; the tapped tick is gone with it
    if (o.search && o.search.excludesPicked) {
      drawList();
      if (finePointer()) ui.search.focus();
    }
  }

  function remove(value) {
    replace(picked.filter(function (v) { return v !== value; }));
  }

  drawField();
  wireOpening(ui, drawList);
  if (ui.search) {
    ui.search.addEventListener('input', function () {
      drawList();
      ui.panel.scrollIntoView({ block: 'nearest' });
    });
  }
  return ui.root;
}
