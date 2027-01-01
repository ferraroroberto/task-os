/* task-os — the one catch-up read when the tab comes back. A change made
 * elsewhere (another device or tab, the CLI, a capture) reaches an open view on
 * the return to it: no timer, one read per return, nothing while hidden. A read
 * that failed leaves `lastReadAt` at 0, so the next return retries it. The read
 * also waits while a row rests open on a swipe action, so it is not rebuilt. */

'use strict';

import { swipeInProgress } from '../../_vendored/controls/action-row/swipe.js';
import { singleFlight } from '../../_vendored/data/poll/poll.js';

/** A read this recent is not worth repeating. */
const FRESH_MS = 3000;

/**
 * @param {() => Promise<*>} read  the re-read of what is on screen
 * @param {() => number} lastReadAt  when the last one succeeded, on performance.now(); 0 if it did not
 */
export function watchReturn(read, lastReadAt) {
  const once = singleFlight(read);
  document.addEventListener('visibilitychange', function () {
    if (document.hidden || swipeInProgress(document.body)) return;
    const at = lastReadAt();
    if (!at || performance.now() - at >= FRESH_MS) once();
  });
}
