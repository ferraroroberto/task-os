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

/** A reload or Back/Forward puts the page where the person already was, so only a
 *  fresh navigation (a pasted or followed link) is a landing. */
function isFreshNavigation() {
  const nav = typeof performance !== 'undefined' && performance.getEntriesByType
    ? performance.getEntriesByType('navigation')[0] : null;
  return !nav || nav.type === 'navigate';
}

/** True when this page load is a task link followed from elsewhere, not a filtered
 *  view that happens to have a task open, and not a reload of one. */
export function isTaskLink(loc) {
  return /^#task\/\d+$/.test(loc.hash) && !loc.search && isFreshNavigation();
}

/** Bring task `id`'s row in `host` into view and tint it, when the list shows it.
 *  The drawer is the landing; this keeps the row findable behind it. */
export function showLinkedRow(host, id) {
  const row = host.querySelector('.trow[data-id="' + id + '"]');
  if (!row) return;
  row.classList.add('is-linked');
  row.scrollIntoView({ block: 'center' });
}
