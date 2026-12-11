/* task-os — the clean link to one task.
 *
 * A task link is the page's address with only the task's id (`#task/<id>`),
 * so it opens the main view with no filter and no tab carried in a query
 * string. The row menu's Copy link writes it; the boot recognises it.
 */

'use strict';

/** The link to task `id` on the page `loc` (a `Location`). */
export function taskLink(loc, id) {
  return loc.origin + loc.pathname + '#task/' + Number(id);
}

/** True when `loc` is a task link, not a filtered view that happens to have a task open. */
export function isTaskLink(loc) {
  return /^#task\/\d+$/.test(loc.hash) && !loc.search;
}

/** Bring task `id`'s row in `host` into view and tint it, when the list shows it.
 *  The drawer is the landing; this keeps the row findable behind it. */
export function showLinkedRow(host, id) {
  const row = host.querySelector('.trow[data-id="' + id + '"]');
  if (!row) return;
  row.classList.add('is-linked');
  row.scrollIntoView({ block: 'center' });
}
