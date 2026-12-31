/* task-os — a form field as one borderless row of the shared row control
 * (controls/row-control): the builders the dialogs, the sheets and the Time
 * forms share. The drawer's rows, with their glyphs, are js/drawer/rows.js. */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { bindDateRow } from '../../_vendored/controls/row-control/date-row.js';
import { bindNumberRow } from '../../_vendored/controls/row-control/number-row.js';

const ROW = 'settings-row row-control';

/** The hairline box around a run of rows.
 *  @param {'edit'|'settings'} surface */
export function fieldGroup(surface, ...rows) {
  const g = document.createElement('div');
  g.className = 'row-control-group';
  g.dataset.rowSurface = surface;
  g.append(...rows);
  return g;
}

function labelled(tag, className, label, id) {
  const row = document.createElement(tag);
  row.className = className;
  const span = document.createElement('span');
  span.className = 'settings-row-label';
  span.textContent = label;
  if (id) span.id = id;
  row.appendChild(span);
  return row;
}

/** A label beside a `<select>` or a typed input, which takes the row's look. */
export function fieldRow(label, control, id) {
  const row = labelled('label', ROW, label, id);
  if (control.tagName === 'SELECT') {
    control.classList.remove('select-native');
    control.classList.add('settings-row-select');
    row.appendChild(control);
    row.insertAdjacentHTML('beforeend', icon('chevron-down', 'settings-row-chevron'));
  } else {
    control.classList.remove('input-native');
    control.classList.add('row-control-input');
    row.appendChild(control);
  }
  return row;
}

/** A label beside something that is not a field (a segmented control, a pick
 *  list with its own button): the same row, no field look of its own. */
export function plainRow(label, control, id) {
  const row = labelled('div', 'settings-row', label, id);
  row.appendChild(control);
  return row;
}

/** A day: typed, or picked from the native calendar a tap on the row opens.
 *  A pick fires `input` on the text field, like typing does.
 *  @param {{value?: string, name?: string, track: string, max?: string,
 *           className?: string}} o
 *  @returns {{row: HTMLElement, input: HTMLInputElement}} */
export function dayRow(label, o) {
  // a div: a label would also send the row's click to the text input
  const row = labelled('div', ROW + ' row-control-dated', label);
  const input = document.createElement('input');
  input.type = 'text';
  input.className = 'row-control-input' + (o.className ? ' ' + o.className : '');
  input.value = o.value || '';
  input.placeholder = 'No date';
  input.setAttribute('aria-label', o.name || label);
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'icon-button';
  // dynamic-id-exempt: every caller passes a literal id
  button.dataset.track = o.track;
  button.setAttribute('aria-label', 'Pick a ' + label.toLowerCase() + ' date');
  button.innerHTML = icon('calendar-days');
  const picker = document.createElement('input');
  picker.type = 'date';
  picker.className = 'row-control-date';
  picker.tabIndex = -1;
  picker.setAttribute('aria-hidden', 'true');
  if (o.max) picker.max = o.max;
  row.append(input, button, picker);
  // the calendar opens on the day already in the field
  row.addEventListener('pointerdown', function () { picker.value = input.value; });
  bindDateRow(row, function () { input.dispatchEvent(new Event('input', { bubbles: true })); });
  return { row: row, input: input };
}

/** A whole number with its unit, checked when the field is left.
 *  @param {{id: string, min: number, max: number, value?: string|number,
 *           unit?: string, name?: string, pencil?: boolean, onSave?: (n: number) => void}} o
 *  @returns {{row: HTMLElement, input: HTMLInputElement}} */
export function numberRow(label, o) {
  const row = labelled('label', ROW, label);
  const number = document.createElement('span');
  number.className = 'settings-row-number';
  const input = document.createElement('input');
  input.type = 'text';
  input.inputMode = 'numeric';
  input.pattern = '[0-9]*';
  input.className = 'settings-row-input';
  input.id = o.id;
  input.dataset.min = String(o.min);
  input.dataset.max = String(o.max);
  input.value = o.value == null ? '' : String(o.value);
  input.setAttribute('aria-label', o.name || label);
  input.setAttribute('aria-describedby', o.id + 'Error');
  number.appendChild(input);
  if (o.unit) {
    const unit = document.createElement('span');
    unit.className = 'settings-row-unit';
    unit.textContent = o.unit;
    number.appendChild(unit);
  }
  row.appendChild(number);
  if (o.pencil) row.insertAdjacentHTML('beforeend', icon('pencil', 'settings-row-chevron'));
  const error = document.createElement('span');
  error.className = 'row-control-error';
  error.id = o.id + 'Error';
  error.setAttribute('role', 'alert');
  error.hidden = true;
  row.appendChild(error);
  bindNumberRow(input, o.onSave || function () {});
  return { row: row, input: input };
}

/** One row of the Filters & sort sheet, around whatever its control is: a
 *  select takes the picker row, the multi-pick keeps its own button, and a
 *  segmented control or a button sits in a plain row. */
export function sheetRow(name, label, control) {
  const id = 'filterSheet-' + name;
  const row = control.tagName === 'SELECT' ? fieldRow(label, control, id) : plainRow(label, control, id);
  if (control.classList.contains('filter-pick')) {
    row.classList.add('row-control');
    // the whole row is the target: a tap on the name opens the list too
    row.firstChild.addEventListener('click', function () { control.querySelector('.filter-pick-open').click(); });
  }
  row.classList.add('filter-sheet-row');
  row.dataset.name = name;
  return row;
}
