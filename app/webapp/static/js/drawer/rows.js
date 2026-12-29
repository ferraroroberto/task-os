/* task-os — the drawer's row builders. Every field in the drawer is one
 * borderless row of the shared row control (styles/row-control.css): a glyph
 * and a label, then the value; the whole row is the target. */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { keyHint } from '../ui/snooze.js';
import { formButton } from './dom.js';

const ROW = 'settings-row row-control';

/** The box around a run of rows. */
export function rowGroup(tag, className) {
  const g = document.createElement(tag);
  g.className = 'row-control-group' + (className ? ' ' + className : '');
  return g;
}

/** A row's leading glyph and name. */
export function rowHead(row, glyph, label, key) {
  if (glyph) row.insertAdjacentHTML('beforeend', icon(glyph, 'settings-row-icon'));
  const l = document.createElement('span');
  l.className = 'settings-row-label';
  l.textContent = label;
  if (key) l.append(' ', keyHint(key));
  row.appendChild(l);
}

/** The muted value at a row's end. */
export function rowValue(row, text, className) {
  const v = document.createElement('span');
  v.className = 'settings-row-value prop-val' + (className ? ' ' + className : '');
  if (text != null) v.textContent = text;
  row.appendChild(v);
  return v;
}

/** The chevron of a row that opens a choice. */
export function rowChevron(row) {
  row.insertAdjacentHTML('beforeend', icon('chevron-down', 'settings-row-chevron'));
}

/** Enter commits by leaving the field; Escape puts `value` back first. */
export function commitKeys(input, value) {
  input.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter') { ev.preventDefault(); input.blur(); }
    if (ev.key === 'Escape') { input.value = value; input.blur(); }
  });
}

/** A row holding a typed value; a click anywhere on it puts the cursor in the
 *  input. The caller adds the input's own events.
 *  @param {{glyph?: string, label: string, name?: string, value?: string,
 *           placeholder?: string, className?: string, tag?: string}} o
 *  @returns {{row: HTMLElement, input: HTMLInputElement}} */
export function inputRow(o) {
  const row = document.createElement(o.tag || 'label');
  row.className = ROW + (o.className ? ' ' + o.className : '');
  rowHead(row, o.glyph, o.label);
  const input = document.createElement('input');
  input.type = 'text';
  input.className = 'row-control-input';
  input.value = o.value || '';
  input.placeholder = o.placeholder || '';
  input.setAttribute('aria-label', o.name || o.label);
  row.appendChild(input);
  return { row: row, input: input };
}

/** "+ Add …" typed in place: Enter hands over the text, trimmed.
 *  @param {{label: string, className: string, track: string, onAdd: (text: string) => void}} o */
export function addInputRow(o) {
  const row = document.createElement('label');
  row.className = ROW + ' row-control-add ' + o.className;
  row.innerHTML = icon('plus', 'settings-row-icon');
  const input = document.createElement('input');
  input.type = 'text';
  input.className = 'row-control-input';
  input.placeholder = o.label;
  input.enterKeyHint = 'done';
  input.dataset.track = o.track;
  input.setAttribute('aria-label', o.label);
  input.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Enter') return;
    ev.preventDefault();
    const v = input.value.trim();
    if (v) o.onAdd(v);
  });
  row.appendChild(input);
  return row;
}

function verbHtml(glyph, label) {
  return icon(glyph, 'settings-row-icon') + '<span class="settings-row-label">' + label + '</span>';
}

/** "+ Add …" that opens a picker.
 *  @param {{label: string, track: string, onTap: () => void}} o */
export function addButtonRow(o) {
  const b = document.createElement('button');
  b.type = 'button';
  b.dataset.track = o.track;
  b.className = ROW + ' row-control-add';
  b.innerHTML = verbHtml('plus', o.label);
  b.addEventListener('click', o.onTap);
  return b;
}

/** The last row of a form of rows: it submits the form, as Enter does.
 *  @param {{glyph: string, label: string, track: string}} o */
export function submitRow(form, o) {
  return formButton(form, ROW + ' row-control-add', verbHtml(o.glyph, o.label), o);
}
