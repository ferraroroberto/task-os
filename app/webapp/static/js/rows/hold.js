/* task-os — a task row's long-press: on a coarse pointer, in a view that can
 * multi-select, it enters Select mode with the row ticked.
 *
 * The swipe is the shared action-row's (_vendored/controls/action-row/swipe.js),
 * which has no long-press. The two share its dead zone, so a finger that has
 * started to swipe or scroll never also holds.
 *
 *   hold   500 ms without leaving the dead zone
 */

'use strict';

import { SWIPE, startsInEdge } from '../../_vendored/controls/action-row/swipe.js';

export const HOLD_MS = 500;

/** A row's own controls, links, third line and swipe panes keep the browser's behaviour. */
const OWN_CONTROLS = 'a, input, button.trow-kebab, button.trow-done, button.trow-move, .trow-extra, .action-row-swipe-pane';

/** A touch that has lasted `elapsedMs` at (dx, dy) from where it started:
 *  'cancelled' once it left the dead zone, else 'waiting' until it is 'held'. */
export function holdVerdict(elapsedMs, dx, dy) {
  if (Math.max(Math.abs(dx), Math.abs(dy)) >= SWIPE.deadZone) return 'cancelled';
  return elapsedMs < HOLD_MS ? 'waiting' : 'held';
}

/** The click that may follow a long-press's release. It is caught on the
 *  window, because the hold rebuilds the rows and the click lands on whatever
 *  is under the finger by then; the next press is a new gesture and ends it. */
function swallowReleaseClick() {
  const swallow = function (e) { e.stopPropagation(); e.preventDefault(); done(); };
  function done() {
    window.removeEventListener('click', swallow, true);
    window.removeEventListener('pointerdown', done, true);
  }
  window.addEventListener('click', swallow, true);
  window.addEventListener('pointerdown', done, true);
}

/**
 * Run `onHold` on a long-press of the row, on a coarse pointer only.
 * @param {HTMLElement} li
 * @param {() => void} onHold
 */
export function bindRowHold(li, onHold) {
  let start = null;   // {x, y, id}
  let timer = null;

  function cancel() {
    clearTimeout(timer);
    start = null;
  }

  function held() {
    start = null;
    if (!li.isConnected || !window.matchMedia('(pointer: coarse)').matches) return;
    swallowReleaseClick();
    onHold();
  }

  li.addEventListener('pointerdown', function (ev) {
    cancel();
    if (ev.pointerType !== 'touch' || !ev.isPrimary || startsInEdge(ev.clientX)) return;
    if (ev.target.closest(OWN_CONTROLS)) return;
    start = { x: ev.clientX, y: ev.clientY, id: ev.pointerId };
    timer = setTimeout(held, HOLD_MS);
  });
  li.addEventListener('pointermove', function (ev) {
    if (!start || ev.pointerId !== start.id) return;
    if (holdVerdict(0, ev.clientX - start.x, ev.clientY - start.y) === 'cancelled') cancel();
  });
  li.addEventListener('pointerup', cancel);
  li.addEventListener('pointercancel', cancel);
}
