/* task-os — the Modified window's dates: the filter sheet's *modified* and
 * *untouched > N days* picks as the ISO dates the list API takes. filters.js
 * re-exports them, so callers keep importing them from there. */

'use strict';

import { addDays, todayISO } from '../shared/format.js';

/** `updated` window → the ISO date the list API's `updated_since` takes. */
export function updatedSince(window, now) {
  if (!window || window.indexOf('stale') === 0) return '';
  const days = window === 'today' ? 0 : (window === 'week' ? 7 : 30);
  return addDays(now || todayISO(), -days);
}

/** `stale*` window → the ISO boundary `updated_before` takes: untouched > N
 * days = last touched strictly before today − N (a task touched exactly N
 * days ago is not YET stale).
 * @param {string} [now]  an ISO *date* (``YYYY-MM-DD``, not a datetime; tests) */
export function updatedBefore(window, now) {
  if (!window || window.indexOf('stale') !== 0) return '';
  return addDays(now || todayISO(), -Number(window.slice(5)));
}
