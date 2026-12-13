/* task-os — the mark on the open task's rows.
 *
 * Every list row that opens a task says which one (`data-opens`); the rows of
 * the task the drawer shows carry `is-open` and `aria-current`, whatever the
 * pointer and the focus do. One id, held here: the drawer moves it, and a row
 * built by a later render reads it on the way in, so no view has to remember
 * to re-mark its list.
 */

'use strict';

let openId = null;

function paint(row) {
  const on = Number(row.dataset.opens) === openId;
  row.classList.toggle('is-open', on);
  if (on) row.setAttribute('aria-current', 'true'); else row.removeAttribute('aria-current');
}

/** Register `row` as one that opens task `id`, marked if that task is open. */
export function opensTask(row, id) {
  row.dataset.opens = String(id);
  paint(row);
}

/** The drawer shows task `id` now; null when it is closed. */
export function setOpenTask(id) {
  openId = id;
  document.querySelectorAll('[data-opens]').forEach(function (row) {
    paint(row);
    // a followed link's (or a new task's) tint yields to the next task opened,
    // or two rows would read as current
    if (id != null && !row.classList.contains('is-open')) row.classList.remove('is-linked', 'is-new');
  });
}
