/* task-os — the due-date picker, in one place.
 *
 * `duePicker()` is the calendar button + the hidden `<input type="date">` it
 * opens. Four callers wear it: the bulk-action bar's strip square, the
 * snooze menu's "Pick a date…", the task row's due chip —
 * because clicking a date should open a calendar, not a text box you then
 * type into — and the drawer's Due and
 * Starts fields, beside their text box. Typing a phrase (`tomorrow`, `fri`,
 * `in 2 weeks`) is still how the drawer and quick-add take a date;
 * `src/dates.py` owns that vocabulary server-side either way.
 *
 * The reason the picker is a shared function is the coarse-pointer branch
 * touch/WebKit reports `showPicker()` as a callable function and
 * calling it throws nothing — it just opens nothing — so the exception-based
 * fallback never runs there. Coarse pointers therefore skip straight to the
 * fallback (reveal the native date input and click it), which does open the
 * picker. Copy that logic per call site and one of the copies will drift.
 */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';

/**
 * The calendar button + the hidden date input it opens.
 * @param {{value?: string, ariaLabel?: string, title?: string, className?: string,
 *          track: string, onPick: (iso: string) => void}} opts
 * @returns {{button: HTMLButtonElement, picker: HTMLInputElement, nodes: Array<HTMLElement>}}
 */
export function duePicker(opts) {
  const o = opts || {};
  const button = document.createElement('button');
  button.type = 'button';
  button.dataset.track = o.track;
  // `className` is the WHOLE class list, not a modifier stacked on a default:
  // the default is the one icon button, the snooze menu's is a
  // labelled menu option, and letting both stacks land on one element just
  // makes their rules fight.
  button.className = o.className || 'icon-button';
  button.title = o.title || 'Pick a date';
  button.setAttribute('aria-label', o.ariaLabel || 'Pick a due date');
  button.innerHTML = icon('calendar-days');

  const picker = document.createElement('input');
  picker.type = 'date';
  picker.className = 'due-date';
  picker.tabIndex = -1;
  picker.setAttribute('aria-hidden', 'true');
  picker.value = o.value || '';

  button.addEventListener('click', function (ev) {
    ev.preventDefault();
    const coarse = window.matchMedia('(pointer: coarse)').matches;
    if (!coarse) {
      try { if (typeof picker.showPicker === 'function') { picker.showPicker(); return; } } catch (_) { /* fall through */ }
    }
    picker.classList.add('is-visible');
    picker.focus();
    picker.click();
  });
  picker.addEventListener('change', function () { o.onPick(picker.value); });

  return { button: button, picker: picker, nodes: [button, picker] };
}
