/* task-os — a task row's touch gestures: swipe it, or hold it.
 *
 * Swipe right and swipe left each run one row action (by default: complete,
 * and change the date). The gesture is a shortcut, never the only way: the
 * same actions are in the row's ⋯ menu, on the keys and in the palette
 * (WCAG 2.5.1). Only a touch swipes — the mouse never does, because
 * drag-and-drop owns mouse drags — and only an open task's row in a vertical
 * list: the phone Board's columns are a sideways carousel already.
 *
 * Two halves. The top of the file is a pure classifier with no DOM, loaded
 * bare under node by the unit tests: when does a touch become a swipe, which
 * way, does its release commit, and is it a long-press. The bottom binds it to a row with Pointer
 * Events and `touch-action: pan-y` (styles/rows.css), so the browser keeps the
 * vertical scroll and this code only ever sees sideways travel — no touchmove
 * listener, no preventDefault on a scroll.
 *
 *   slop        nothing happens for the first 10 px (app-launcher's
 *               long-press-hint MOVE_SLOP_PX)
 *   lock        then it locks sideways when |dx| > 1.5·|dy|, else yields to
 *               the scroll for good; once locked it never unlocks
 *   commit      on release, |dx| ≥ max(96 px, 35 % of the row), or a flick of
 *               ≥ 0.6 px/ms that already travelled 48 px the same way
 *   edges       a touch starting within 20 px of either screen edge is never
 *               tracked: that zone is iOS's edge-back / edge-forward gesture
 *   hold        500 ms without moving past the slop is a long-press: it ends
 *               the swipe and, on a coarse pointer in a view that can
 *               multi-select, enters Select mode with the row ticked
 *
 * One action per side, no second action at a longer distance. Crossing the
 * threshold arms the reveal (its label turns to "Release to …"); backing off
 * disarms it. iOS Safari has no Vibration API, so there is no haptic.
 */

'use strict';

export const SLOP_PX = 10;
export const LOCK_RATIO = 1.5;
export const COMMIT_PX = 96;
export const COMMIT_FRACTION = 0.35;
export const FLICK_PX_PER_MS = 0.6;
export const FLICK_MIN_PX = 48;
export const EDGE_PX = 20;
export const HOLD_MS = 500;

// Both mirror `transition: transform 200ms ease-out` on `.trow.is-settling` /
// `.is-leaving` in styles/rows.css: the slide-out waits the transition, the settle
// clean-up waits it plus a 20 ms margin. Change one side, change the other.
const SLIDE_MS = 200;
const SETTLE_MS = 220;

/** May a touch that starts at `x` be tracked at all? */
export function startAllowed(x, viewportWidth) {
  return x >= EDGE_PX && x <= viewportWidth - EDGE_PX;
}

/** 'pending' inside the slop, then 'x' (a swipe) or 'y' (the scroll's). */
export function lockDirection(dx, dy) {
  if (Math.hypot(dx, dy) < SLOP_PX) return 'pending';
  return Math.abs(dx) > LOCK_RATIO * Math.abs(dy) ? 'x' : 'y';
}

/** A touch that has lasted `elapsedMs` at (dx, dy) from where it started:
 *  'cancelled' once it left the slop, else 'waiting' until it is 'held'. */
export function holdVerdict(elapsedMs, dx, dy) {
  if (lockDirection(dx, dy) !== 'pending') return 'cancelled';
  return elapsedMs < HOLD_MS ? 'waiting' : 'held';
}

/** How far a release has to travel on a row this wide. */
export function commitDistance(rowWidth) {
  return Math.max(COMMIT_PX, COMMIT_FRACTION * rowWidth);
}

/** Is a swipe this far armed (would a release commit, flick aside)? */
export function isArmed(dx, rowWidth) {
  return Math.abs(dx) >= commitDistance(rowWidth);
}

/**
 * Which side a release commits, if any.
 * @param {number} dx          travel at release, px (+ = right)
 * @param {number} rowWidth    px
 * @param {number} velocity    px/ms at release (+ = right)
 * @returns {'right'|'left'|null}
 */
export function releaseSide(dx, rowWidth, velocity) {
  const side = dx > 0 ? 'right' : 'left';
  if (dx === 0) return null;
  if (isArmed(dx, rowWidth)) return side;
  const flick = Math.abs(velocity) >= FLICK_PX_PER_MS && Math.abs(dx) >= FLICK_MIN_PX
    && Math.sign(velocity) === Math.sign(dx);
  return flick ? side : null;
}

// ------------------------------------------------------------- binding
let live = null;   // the one row being touched; a second pointer is ignored

/** A row's own controls, links and third line keep the browser's behaviour. */
const OWN_CONTROLS = 'a, input, button.trow-kebab, button.trow-done, button.trow-move, .trow-extra';

/** The strip behind a swiping row that names the side's action. */
function revealEl() {
  const reveal = document.createElement('span');
  reveal.className = 'trow-reveal';
  reveal.setAttribute('aria-hidden', 'true');
  return reveal;
}

/** The reveal of one row: `paint(dx)` draws the side being swiped, `take()`
 *  hands the strip over for removal. */
function revealPainter(li, swipe) {
  let reveal = null;
  let side = null;
  return {
    paint: function (dx) {
      const s = dx > 0 ? 'right' : 'left';
      const act = swipe.action(s);
      if (!reveal) reveal = li.appendChild(revealEl());
      if (side !== s) {
        side = s;
        reveal.dataset.side = s;
        reveal.innerHTML = act ? swipe.icon(act.icon) : '';
        const label = document.createElement('span');
        label.className = 'trow-reveal-label';
        reveal.appendChild(label);
      }
      const armed = !!act && isArmed(dx, li.offsetWidth);
      reveal.classList.toggle('is-armed', armed);
      reveal.lastChild.textContent = !act ? '' : (armed ? 'Release: ' + act.label : act.label);
    },
    take: function () {
      const r = reveal;
      reveal = null;
      side = null;
      return r;
    },
  };
}

function setSwipeX(li, px) { li.style.setProperty('--swipe-x', px + 'px'); }

/** A swipe must not also be the tap that opens the row — but only this
 *  gesture's click, if the browser sends one at all: a later tap is a tap. */
function swallowNextClick(li) {
  const swallow = function (e) { e.stopPropagation(); e.preventDefault(); };
  li.addEventListener('click', swallow, { capture: true, once: true });
  setTimeout(function () { li.removeEventListener('click', swallow, { capture: true }); }, 400);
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

/** A right commit: the row slides out, then `commit()` runs, then `settled()`
 *  once its promise settles. */
function slideOut(li, commit, settled) {
  li.classList.remove('is-swiping');
  li.classList.add('is-leaving');
  setSwipeX(li, li.offsetWidth);
  setTimeout(function () { Promise.resolve(commit()).finally(settled); }, SLIDE_MS);
}

/** Run what the release of a sideways-locked touch commits, if anything. */
function commitSwipe(li, swipe, dx, velocity, reset) {
  const s = releaseSide(dx, li.offsetWidth, velocity);
  const act = s ? swipe.action(s) : null;
  swallowNextClick(li);
  if (!act) { reset(true); return; }
  if (s === 'right') {
    slideOut(li, function () { return swipe.onCommit('right'); }, function () {
      if (li.isConnected) { li.classList.remove('is-leaving'); reset(true); }
      else if (live === li) live = null;
    });
    return;
  }
  reset(true);
  swipe.onCommit('left');
}

/**
 * Bind one row's touch gestures, on one set of pointer listeners.
 * @param {HTMLElement} li
 * @param {{swipe?: {action: (side:'right'|'left') => ({label:string, icon:string}|null),
 *                   onCommit: (side:'right'|'left') => any,
 *                   icon: (name:string) => string},
 *          onHold?: () => void}} opts
 *        `swipe` makes the row swipeable: `action(side)` names what a side does
 *        (null = that side does nothing); `onCommit` runs it — a right commit
 *        after the row has slid out, a left one after it has sprung back. A
 *        right commit whose promise settles with the row still on the page (the
 *        write was refused, or the task stays — a recurring roll re-renders it)
 *        springs the row back.
 *        `onHold` runs on a long-press, on a coarse pointer only.
 */
export function bindRowTouch(li, opts) {
  const swipe = opts.swipe;
  if (swipe) li.classList.add('is-swipeable');
  const reveal = swipe ? revealPainter(li, swipe) : null;
  let start = null;      // {x, y, id, dx, dy}
  let dir = 'pending';
  let last = null;       // {x, t} — for the release velocity
  let hold = null;

  function reset(animate) {
    clearTimeout(hold);
    if (live === li) live = null;
    li.classList.remove('is-swiping');
    li.classList.toggle('is-settling', !!animate);
    setSwipeX(li, 0);
    const r = reveal && reveal.take();
    start = null;
    dir = 'pending';
    const done = function () {
      li.classList.remove('is-settling');
      if (r && r.parentNode) r.parentNode.removeChild(r);
    };
    if (animate) setTimeout(done, SETTLE_MS); else done();
  }

  function held() {
    if (!start || holdVerdict(HOLD_MS, start.dx, start.dy) !== 'held') return;
    reset(false);
    if (!opts.onHold || !li.isConnected || !window.matchMedia('(pointer: coarse)').matches) return;
    swallowReleaseClick();
    opts.onHold();
  }

  li.addEventListener('pointerdown', function (ev) {
    if (ev.pointerType !== 'touch' || !ev.isPrimary || live) return;
    if (!startAllowed(ev.clientX, window.innerWidth)) return;
    if (ev.target.closest(OWN_CONTROLS)) return;
    live = li;
    start = { x: ev.clientX, y: ev.clientY, id: ev.pointerId, dx: 0, dy: 0 };
    last = { x: ev.clientX, t: ev.timeStamp, vx: 0 };
    dir = 'pending';
    hold = setTimeout(held, HOLD_MS);
  });

  li.addEventListener('pointermove', function (ev) {
    if (!start || ev.pointerId !== start.id) return;
    const dx = start.dx = ev.clientX - start.x;
    const dy = start.dy = ev.clientY - start.y;
    if (dir === 'pending') {
      dir = lockDirection(dx, dy);
      if (dir === 'pending') return;
      if (dir === 'y' || !swipe) { reset(false); return; }
      clearTimeout(hold);
      li.classList.add('is-swiping');
      try { li.setPointerCapture(ev.pointerId); } catch (_) { /* a synthetic pointer */ }
    }
    const dt = ev.timeStamp - last.t;
    if (dt > 0) last = { x: ev.clientX, t: ev.timeStamp, vx: (ev.clientX - last.x) / dt };
    setSwipeX(li, dx);
    reveal.paint(dx);
  });

  li.addEventListener('pointerup', function (ev) {
    if (!start || ev.pointerId !== start.id) return;
    if (dir !== 'x') { reset(false); return; }
    commitSwipe(li, swipe, ev.clientX - start.x, last.vx, reset);
  });
  li.addEventListener('pointercancel', function (ev) {
    if (start && ev.pointerId === start.id) reset(true);
  });
}
