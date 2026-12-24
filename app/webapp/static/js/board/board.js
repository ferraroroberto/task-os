/* task-os — the Planner tab: a week planner, with the status columns behind a segment.
 *
 * Two modes over the one shared list, picked by the Week · Status segment
 * (the vendored segmented control, in the Filters & sort sheet) and remembered
 * on this device:
 *
 *   Week    the default. Lanes by due date — Today (overdue included, as on
 *           the Today tab) · Tomorrow · This week · This weekend · Next week ·
 *           Later (`weekLanes`), the tasks with no due date closing Later under
 *           a "No date" sub-heading, so six lanes share the window and nothing
 *           scrolls sideways. A week runs Monday to Sunday, and
 *           on a Sunday "this week" is the one tomorrow starts. This week is
 *           there only while days sit between tomorrow and Saturday, This
 *           weekend only while a weekend day comes after tomorrow, so every
 *           date has exactly one lane. Dropping a row on a lane re-dates it to
 *           the lane's first day through the one row action runner — the same
 *           write, toast and Undo as the date sheet's Move — and changes
 *           nothing else. Clearing a date is the Move sheet's "no date".
 *   Status  Inbox · Todo · Standby · Done — the first three are the open
 *           statuses; Done shows the tasks completed on the current local day
 *           (older done tasks never show unless the filter sheet's "done"
 *           status is ticked, which turns the column into plain Done).
 *           Dropping a row on a column changes its status.
 *
 * In both modes an empty lane collapses: on the desktop to its header alone
 * (still a drop target), on the phone out of the way entirely. On a wide
 * screen the lanes sit side by side as flat regions split by a vertical
 * hairline (ported from the fleet launcher's board). On the phone Week mode
 * is one scrolling list of lane sections — no drag there, the row's swipe and
 * menu move a task — and Status mode is a scroll-snap carousel (one column
 * per swipe) under a strip that doubles as column switcher + counts. The
 * lane skeleton of each mode is built once and every refresh only swaps the
 * rows, so the carousel position survives.
 *
 * Rows are the ONE task row (rows.js) — the same row Today and
 * Search render. The list arrives already narrowed to the scope row's
 * Tasks · Issues · All (app.js, js/app/viewrows.js).
 *
 * The Week · Status segment and the AI triage action are rows of the Filters
 * & sort sheet, not a line above the lanes. Triage works on the Inbox column,
 * so its row shows in Status mode while the Inbox has tasks, never in a lane head.
 * The pointer at the Archive tab that used to sit there is gone: the Settings
 * header and the palette's Go to Archive hint carry the last run's count.
 */

'use strict';

import { emptyStateEl } from '../../_vendored/surfaces/empty-state/empty-state.js';
import { HEAD_MAX_PARTS } from '../../_vendored/shell/home-head/home-head.js';
import { icon } from '../../_vendored/shell/icons/icons.js';
import { queryCoversEveryStatus, showsClosed } from '../filters/filters.js';
import { addDays, fmtDay, parseISO, todayISO } from '../shared/format.js';
import { CLOSED, sortBoardItems, taskRow } from '../rows/rows.js';

export const BOARD_COLUMNS = [
  { key: 'inbox', label: 'Inbox', short: 'Inbox' },
  { key: 'todo', label: 'Todo', short: 'Todo' },
  { key: 'standby', label: 'Standby', short: 'Standby' },
  { key: 'done', label: 'Done today', short: 'Done' },
];
/** [mode, the segment's label]; the first is the default. */
export const BOARD_MODES = [['week', 'Week'], ['status', 'Status']];
const MODE_KEY = 'task-os.board.mode';
const PHONE_MQ = '(max-width: 1023px)';
// Every lane key Week mode can draw, in order: the skeleton holds all six
// and `weekLanes` says which of them today's calendar has.
const WEEK_KEYS = ['today', 'tomorrow', 'week', 'weekend', 'next', 'later'];
// The group closing the Later lane: the open tasks with no due date.
const NO_DATE_LABEL = 'No date';

/**
 * Week mode's lanes on `today`, nearest first — exported for tests.
 * Each lane holds the due dates `from`…`to` (inclusive ISO; null = open
 * ended) and `drop` is what a row dropped on it is re-dated to: the lane's
 * first day, Today's for the Today lane. A lane whose range is empty on this weekday is left out, so a date always has
 * exactly one lane.
 * @param {string} [today]  ISO day; the browser's today by default
 * @returns {Array<{key: string, label: string, from: ?string, to: ?string, drop: ?string}>}
 */
export function weekLanes(today) {
  const t = today || todayISO();
  const tomorrow = addDays(t, 1);
  // the week tomorrow belongs to ends on its Sunday (0 = Sunday)
  const sunday = addDays(tomorrow, (7 - parseISO(tomorrow).getDay()) % 7);
  const saturday = addDays(sunday, -1);
  const afterTomorrow = addDays(t, 2);
  const lanes = [
    { key: 'today', label: 'Today', from: null, to: t, drop: t },
    { key: 'tomorrow', label: 'Tomorrow', from: tomorrow, to: tomorrow },
    { key: 'week', label: 'This week', from: afterTomorrow, to: addDays(saturday, -1) },
    { key: 'weekend', label: 'This weekend', from: afterTomorrow > saturday ? afterTomorrow : saturday, to: sunday },
    { key: 'next', label: 'Next week', from: addDays(sunday, 1), to: addDays(sunday, 7) },
    { key: 'later', label: 'Later', from: addDays(sunday, 8), to: null },
  ];
  return lanes.filter(function (l) { return !l.from || !l.to || l.from <= l.to; }).map(function (l) {
    return Object.assign({}, l, { drop: 'drop' in l ? l.drop : l.from });
  });
}

/** The lane key a due date falls in, against `weekLanes(today)`'s answer. No
 *  date falls in Later, whose tail group it is. */
export function laneOf(due, lanes) {
  if (!due) return 'later';
  const lane = lanes.find(function (l) {
    return (!l.from || due >= l.from) && (!l.to || due <= l.to);
  });
  return lane ? lane.key : 'later';
}

/** A lane's dates in words, for its header's tooltip. */
function laneSpan(lane) {
  if (lane.key === 'today') return 'Due today or overdue';
  if (!lane.to) return 'From ' + fmtDay(lane.from) + ', and tasks without a due date';
  return lane.from === lane.to ? fmtDay(lane.from) : fmtDay(lane.from) + ' – ' + fmtDay(lane.to);
}

/**
 * The page header's line on the Board (design.md `page-header`): Inbox
 * arrivals in the accent, then what is overdue in the attention tone and what
 * is due today in the accent — at most two parts, from the very counts the lanes were drawn from.
 * With neither, the plain fact. Exported for tests.
 * @param {{inbox: number, overdue: number, today: number}} counts
 * @returns {Array<{text: string, tone: string}>}  tone: accent | attention | muted
 */
export function boardHeadParts(counts) {
  const parts = [];
  if (counts.inbox) parts.push({ text: counts.inbox + ' in Inbox', tone: 'accent' });
  if (counts.overdue) parts.push({ text: counts.overdue + ' overdue', tone: 'attention' });
  if (counts.today) parts.push({ text: counts.today + ' due today', tone: 'accent' });
  return parts.length ? parts.slice(0, HEAD_MAX_PARTS) : [{ text: 'Nothing due today', tone: 'muted' }];
}

function readMode() {
  let stored = null;
  try { stored = localStorage.getItem(MODE_KEY); } catch (_) { /* private mode */ }
  return BOARD_MODES.some(function (m) { return m[0] === stored; }) ? stored : BOARD_MODES[0][0];
}

/**
 * Build both modes' skeletons once; `render(items, filters)` swaps the rows.
 * @param {{onOpen: (id:number)=>void, onStatus: (id:number, status:string)=>Promise<any>,
 *          onDue: (id:number, due:?string)=>Promise<any>, onTriage: ()=>Promise<any>,
 *          onAdd?: ()=>void, onModeChange?: ()=>void}} handlers
 * @returns {{el: HTMLElement, render: (items: Array<object>, filters: object, opts?: object) =>
 *           {inbox: number, overdue: number, today: number}, show: () => void,
 *           modes: HTMLElement, triage: HTMLElement}}
 *          `modes` (the Week · Status segment) and `triage` (shown in Status
 *          mode while the Inbox holds tasks) are the Board's own controls
 *          for the Filters & sort sheet to hold: built once, moved into
 *          the sheet whenever it opens, and kept painted while it is closed.
 */
export function mountBoard(handlers) {
  const el = document.createElement('div');
  el.className = 'board';
  let mode = readMode();
  let last = null;   // the last render's arguments, to redraw on a mode switch

  const modes = modesSegment();
  modes.addEventListener('click', function (ev) {
    const seg = ev.target.closest('.segmented-item');
    if (!seg || seg.dataset.mode === mode) return;
    mode = seg.dataset.mode;
    try { localStorage.setItem(MODE_KEY, mode); } catch (_) { /* private mode */ }
    if (last) render(last[0], last[1], last[2]);
    if (handlers.onModeChange) handlers.onModeChange();
    requestAnimationFrame(function () { status.place(false); });
  });
  const triage = triageButton(handlers);

  const week = mountLanes('week', WEEK_KEYS.map(function (k) { return { key: k }; }), handlers);
  const status = mountLanes('status', BOARD_COLUMNS, handlers);
  // Status mode on the phone: one count button per column, the carousel's switcher.
  el.append(status.strip, week.columns, status.columns);

  const empty = document.createElement('div');
  empty.className = 'board-empty';
  el.appendChild(empty);

  /**
   * @param {Array<object>} items   the shared filtered list in the scope (done = done today unless the done pill is pressed)
   * @param {object} filters        {status: [...], sort}
   * @param {{selectable?: boolean, isSelected?: (id:number)=>boolean,
   *          ai?: object, triaging?: boolean, suggestions?: object,
   *          assignees?: Object<string,string>}} [opts]  `assignees` (member id → name)
   *          is passed only in the Everyone view; it turns on the assignee pill
   * @returns {{inbox: number, overdue: number, today: number}}  the header line's counts
   */
  function render(items, filters, opts) {
    last = [items, filters, opts];
    const o = opts || {};
    const f = filters || { status: [], sort: 'due' };
    const t = todayISO();
    modes.querySelectorAll('.segmented-item').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.mode === mode));
    });
    el.dataset.mode = mode;
    week.columns.hidden = mode !== 'week';
    status.columns.hidden = mode !== 'status';
    status.strip.hidden = mode !== 'status';

    const all = items || [];
    // What the lanes hold: the open tasks — and, in Status mode, today's done
    // ones too, for the Done column. A ticked status shows what it picked.
    const open = showsClosed(f) ? all : all.filter(function (x) { return !CLOSED[x.status]; });
    const counts = laneCounts(open, t);

    const rowOpts = {
      selectable: !!o.selectable, isSelected: o.isSelected, suggestions: o.suggestions, mode: mode,
      assignees: o.assignees,
    };
    let shown = 0;
    // Only the mode on screen holds rows: a task is one row in the pane, so
    // the keymap, the selection marks and a new task's focus find that one.
    (mode === 'week' ? status : week).clear();
    if (mode === 'week') {
      week.fill(weekEntries(open, t), f.sort, rowOpts);
      shown = open.length;
    } else {
      const cols = statusEntries(all, f);
      status.fill(cols.entries, f.sort, rowOpts);
      shown = cols.shown;
    }

    // Every lane collapsed: one way forward instead of a row of bare headers.
    empty.hidden = shown > 0;
    if (!shown) {
      empty.replaceChildren(emptyStateEl('square-kanban', 'Nothing on the planner', handlers.onAdd ? {
        actionLabel: 'Add a task', onAction: function () { handlers.onAdd(); },
      } : undefined));
    }

    paintTriage(triage, o, mode !== 'status' || counts.inbox === 0);
    if (mode === 'status') status.place(false, true);
    return counts;
  }

  return {
    el: el,
    render: render,
    modes: modes,
    triage: triage,
    // The pane was hidden until now — position the carousel on the remembered
    // column once it has layout (no animation on arrival).
    show: function () { requestAnimationFrame(function () { status.place(false); }); },
  };
}

// --------------------------------------------------------- render parts
/** The Week · Status segment (its buttons; the board wires the click). */
function modesSegment() {
  const modes = document.createElement('div');
  modes.className = 'segmented board-modes';
  modes.setAttribute('role', 'group');
  modes.setAttribute('aria-label', 'Planner layout');
  BOARD_MODES.forEach(function (m) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'segmented-item';
    b.dataset.mode = m[0];
    // dynamic-id-exempt: m[0] is one of the fixed BOARD_MODES keys
    b.dataset.track = 'board.mode.' + m[0];
    b.textContent = m[1];
    modes.appendChild(b);
  });
  return modes;
}

/** Week mode's lane entries: the open tasks by due-date lane, the undated
 *  ones as Later's tail. */
function weekEntries(open, t) {
  const lanes = weekLanes(t);
  const byLane = {};
  const undated = [];
  WEEK_KEYS.forEach(function (k) { byLane[k] = []; });
  open.forEach(function (x) { (x.due ? byLane[laneOf(x.due, lanes)] : undated).push(x); });
  return WEEK_KEYS.map(function (k) {
    const lane = lanes.find(function (l) { return l.key === k; });
    if (!lane) return null;
    const entry = { key: k, label: lane.label, title: laneSpan(lane), drop: lane.drop, rows: byLane[k] };
    if (k === 'later') entry.tail = { label: NO_DATE_LABEL, rows: undated };
    return entry;
  });
}

/** The header's counts over the open tasks drawn. A finished task a query brings in
 *  is never overdue or due today. */
function laneCounts(open, t) {
  const live = open.filter(function (x) { return !CLOSED[x.status]; });
  return {
    inbox: live.filter(function (x) { return x.status === 'inbox'; }).length,
    overdue: live.filter(function (x) { return x.due && x.due < t; }).length,
    today: live.filter(function (x) { return x.due === t; }).length,
  };
}

/** Status mode's columns → `{entries, shown}`: one entry per column (null = a
 *  column the status filter leaves out) and every task with a column. */
function statusEntries(all, f) {
  const picked = f.status;
  const byStatus = {};
  BOARD_COLUMNS.forEach(function (c) { byStatus[c.key] = []; });
  all.forEach(function (x) { if (byStatus[x.status]) byStatus[x.status].push(x); });
  const wantsDone = picked.indexOf('done') >= 0 || queryCoversEveryStatus(f);
  // Only a REAL status pill narrows which columns show — a pseudo-value
  // ticked alone (`deferred`, `blocked`) is not a column key, so
  // treating it as one hid every column instead of leaving all four up and
  // letting the (already server-filtered) items land in their own status.
  const realStatuses = picked.filter(function (s) {
    return BOARD_COLUMNS.some(function (c) { return c.key === s; });
  });
  const entries = BOARD_COLUMNS.map(function (col) {
    if (realStatuses.length && realStatuses.indexOf(col.key) < 0) return null;
    const label = col.key === 'done' && wantsDone ? 'Done' : col.label;
    return { key: col.key, label: label, title: label, drop: col.key, rows: byStatus[col.key] };
  });
  const shown = BOARD_COLUMNS.reduce(function (n, c) { return n + byStatus[c.key].length; }, 0);
  return { entries: entries, shown: shown };
}

/** The Triage button's face for the AI state and a run in flight. */
function paintTriage(triage, o, hidden) {
  const ai = o.ai || {};
  triage.hidden = hidden;
  triage.disabled = !ai.enabled || !!o.triaging;
  triage.dataset.state = o.triaging ? 'loading' : ai.enabled ? 'ready' : 'error';
  triage.title = o.triaging ? 'Generating suggestions…'
    : !ai.enabled ? (ai.reason || 'AI triage unavailable') : 'Stage AI suggestions for every Inbox task';
  triage.querySelector('span').textContent = o.triaging ? 'Triaging…'
    : !ai.enabled ? (ai.configured ? 'AI unavailable' : 'Triage off') : 'Triage Inbox';
}

/** The Triage button alone, on a Planner already drawn: the AI's state can land
 *  after the lanes did, and `inbox` is the count they were drawn with. */
export function paintBoardTriage(board, o, inbox) {
  paintTriage(board.triage, o, board.el.dataset.mode !== 'status' || inbox === 0);
}

// ------------------------------------------------------------------ lanes
/**
 * One mode's lanes: the columns container, the phone strip (Status mode's
 * carousel switcher) and the drop targets, built once.
 * `fill(lanes, sort, rowOpts)` takes one entry per skeleton lane, in order —
 * `{key, label, title, drop, rows, tail?}`, or null for a lane this calendar
 * or the status filter does not have. A `tail` (`{label, rows}`) is a second
 * group closing the lane under its own sub-heading; the lane's count and its
 * emptiness include it.
 */
function mountLanes(kind, skeleton, handlers) {
  const columns = document.createElement('div');
  columns.className = 'board-columns board-' + kind;
  if (kind === 'status') columns.dataset.surface = 'board.status-columns';
  else columns.dataset.surface = 'board.week-lanes';
  const strip = document.createElement('div');
  strip.className = 'board-strip';
  strip.setAttribute('role', 'tablist');
  strip.setAttribute('aria-label', 'Planner columns');
  const parts = {};
  let current = skeleton[1] ? skeleton[1].key : skeleton[0].key;   // Todo, in Status mode
  // Has the carousel actually been placed on `current`, with real layout?
  // The nav fires its onChange (→ `show()`) during boot, before the first list
  // has loaded, so the first attempt can run against a pane that has no layout
  // and no rows: every rect is 0, the scroll clamps to the first column, and
  // the strip is left naming a column the carousel is not on. `place()`
  // re-asserts the position until one attempt sticks.
  let positioned = false;

  skeleton.forEach(function (lane) {
    const part = laneSection(lane);
    wireDropTarget(part.section, kind, handlers);
    columns.appendChild(part.section);
    parts[lane.key] = part;
    if (kind !== 'status') return;
    const b = stripButton(lane);
    b.addEventListener('click', function () { current = lane.key; place(true); });
    strip.appendChild(b);
    Object.assign(part, { strip: b, stripCount: b.querySelector('.board-count') });
  });

  function phone() { return window.matchMedia(PHONE_MQ).matches; }
  /** The lanes on screen: present, and on the phone not collapsed away. */
  function visibleKeys() {
    return skeleton.map(function (l) { return l.key; }).filter(function (k) {
      const s = parts[k].section;
      return !s.hidden && !(phone() && s.classList.contains('is-empty'));
    });
  }
  function syncStrip() {
    if (kind !== 'status') return;
    skeleton.forEach(function (lane) {
      const active = lane.key === current;
      parts[lane.key].strip.classList.toggle('active', active);
      parts[lane.key].strip.setAttribute('aria-selected', active ? 'true' : 'false');
    });
  }
  /** Put the carousel on `current` (Status mode on the phone; elsewhere every
   *  lane is on screen at once). `onlyIfUnplaced` is a refresh: it closes the
   *  boot race and never yanks a carousel the reader has swiped. */
  function place(smooth, onlyIfUnplaced) {
    const keys = visibleKeys();
    if (keys.length && keys.indexOf(current) < 0) current = keys[0];
    if (!phone() || kind !== 'status') {
      positioned = true;
    } else if (!(onlyIfUnplaced && positioned) && parts[current] && keys.length) {
      // Scroll only the carousel container — scrollIntoView would also yank
      // the page vertically (launcher phone-verify lesson).
      const box = columns.getBoundingClientRect();
      // minus the box's own padding: a page snaps to that inset, not to the box's edge
      const inset = parseFloat(getComputedStyle(columns).paddingLeft) || 0;
      const left = parts[current].section.getBoundingClientRect().left - box.left + columns.scrollLeft - inset;
      columns.scrollTo({ left: left, behavior: smooth ? 'smooth' : 'auto' });
      // Only count it as placed when the container could actually scroll —
      // an empty or unlaid-out carousel silently clamps to column one.
      positioned = box.width > 0 && columns.scrollWidth > columns.clientWidth;
    }
    syncStrip();
  }
  function nearestKey() {
    const keys = visibleKeys();
    if (!keys.length) return current;
    const first = parts[keys[0]].section;
    const st = getComputedStyle(columns);
    const w = Math.max(1, first.offsetWidth + parseFloat(st.columnGap || st.gap || '0'));
    return keys[Math.min(keys.length - 1, Math.max(0, Math.round(columns.scrollLeft / w)))];
  }
  let scrollTimer = 0;
  columns.addEventListener('scroll', function () {
    window.clearTimeout(scrollTimer);
    scrollTimer = window.setTimeout(function () { current = nearestKey(); syncStrip(); }, 80);
  }, { passive: true });

  function fill(lanes, sort, rowOpts) {
    lanes.forEach(function (lane, i) {
      const p = parts[skeleton[i].key];
      p.section.hidden = !lane;
      if (p.strip) p.strip.hidden = !lane;
      if (lane) paintLane(p, lane, sort, handlers, rowOpts);
    });
  }

  function clear() {
    skeleton.forEach(function (lane) { parts[lane.key].list.replaceChildren(); });
  }

  return { columns: columns, strip: strip, fill: fill, clear: clear, place: place };
}

/** One lane's column: its heading (name, count; Done links to the journal) and list. */
function laneSection(lane) {
  const section = document.createElement('section');
  section.className = 'board-col';
  section.dataset.col = lane.key;
  const h = document.createElement('h3');
  h.className = 'board-col-title';
  // the overline role on the name alone: the count beside it is a number,
  // never transformed (styles/components.css `.overline`)
  const label = document.createElement('span');
  label.className = 'board-col-label overline';
  const n = document.createElement('span');
  n.className = 'board-col-count section-count';
  n.dataset.col = lane.key;
  h.append(label, n);
  if (lane.key === 'done') {
    // the reading surface behind this column — a link, not a tab
    const link = document.createElement('a');
    link.dataset.track = 'board.journal-link';
    link.className = 'board-col-link';
    link.href = '#journal';
    link.textContent = 'journal';
    link.title = 'Done journal — everything closed, by day';
    h.appendChild(link);
  }
  section.appendChild(h);
  const list = document.createElement('ul');
  list.className = 'trows board-list';
  list.setAttribute('role', 'list');
  list.dataset.col = lane.key;
  section.appendChild(list);
  return { section: section, label: label, count: n, list: list };
}

/** Fill one lane's parts `p` from its entry: heading, count, strip and rows
 *  (a `tail` closes the list under its own sub-heading). */
function paintLane(p, lane, sort, handlers, rowOpts) {
  const rows = sortBoardItems(lane.rows, sort);
  const tail = lane.tail && lane.tail.rows.length ? sortBoardItems(lane.tail.rows, sort) : [];
  const total = rows.length + tail.length;
  p.section.dataset.drop = lane.drop == null ? '' : lane.drop;
  p.section.setAttribute('aria-label', lane.label);
  p.section.classList.toggle('is-empty', total === 0);
  p.label.textContent = lane.label;
  p.label.parentElement.title = lane.title;
  p.count.textContent = String(total);
  p.count.setAttribute('aria-label', total + (total === 1 ? ' task' : ' tasks'));
  if (p.strip) {
    p.strip.classList.toggle('is-empty', total === 0);
    p.strip.title = lane.label;
    p.stripCount.textContent = String(total);
  }
  p.list.replaceChildren();
  rows.forEach(function (t) { p.list.appendChild(buildRow(t, handlers, rowOpts)); });
  if (tail.length) {
    const sub = document.createElement('li');
    sub.className = 'board-list-sub overline';
    sub.dataset.group = 'tail';
    sub.textContent = lane.tail.label;
    p.list.appendChild(sub);
    tail.forEach(function (t) { p.list.appendChild(buildRow(t, handlers, rowOpts)); });
  }
}

/** Status mode's phone switcher button for one column. */
function stripButton(lane) {
  const b = document.createElement('button');
  b.dataset.track = 'board.strip-tab';
  b.type = 'button';
  b.className = 'board-strip-btn';
  b.dataset.col = lane.key;
  b.setAttribute('role', 'tab');
  const bl = document.createElement('span');
  bl.textContent = lane.short;
  const bn = document.createElement('span');
  bn.className = 'board-count';
  b.append(bl, ' ', bn);
  return b;
}

// ------------------------------------------------------------------ rows
function buildRow(t, handlers, opts) {
  const o = opts || {};
  const week = o.mode === 'week';
  const selected = o.isSelected ? o.isSelected(t.id) : false;
  // Drag is off in Select mode: a card that both drags to another lane and
  // ticks on tap turns every slightly-moved tap into a change.
  const li = taskRow(t, handlers, {
    draggable: !o.selectable, selectable: o.selectable, selected: selected,
    // a status column already says the status; a week lane does not
    hideStatus: !week,
    // the phone Board's status columns are a sideways carousel: a row swipe
    // would fight it. Week mode on the phone is one list, so the swipe stays.
    swipe: week,
    // a lane has no width for a third square beside the circle and the kebab
    verb: false,
    // the project leads the title as a pill (rows are no longer clustered by
    // it); the assignee joins it in the Everyone view only, where it varies
    pills: true,
    assignee: o.assignees ? o.assignees[t.owner] : undefined,
  });
  if (o.selectable) return li;
  const suggestion = o.suggestions ? o.suggestions[t.id] : null;
  if (suggestion) li.appendChild(suggestionStrip(suggestion, handlers));
  li.addEventListener('dragstart', function (ev) {
    ev.dataTransfer.setData('text/plain', String(t.id));
    ev.dataTransfer.effectAllowed = 'move';
    li.classList.add('is-dragging');
  });
  li.addEventListener('dragend', function () { li.classList.remove('is-dragging'); });
  return li;
}

function triageButton(handlers) {
  const button = document.createElement('button');
  button.dataset.track = 'board.triage';
  button.dataset.feature = 'ai';
  button.type = 'button';
  button.className = 'button-ghost board-triage hit-target';
  button.hidden = true;
  button.innerHTML = icon('bot') + '<span>Triage Inbox</span>';
  button.addEventListener('click', function () {
    Promise.resolve(handlers.onTriage()).catch(function () { /* caller toasts */ });
  });
  return button;
}

function suggestionStrip(suggestion, handlers) {
  const strip = document.createElement('div');
  strip.className = 'ai-suggestion';
  strip.title = suggestion.reason;
  const summary = document.createElement('span');
  summary.className = 'ai-suggestion-summary';
  const bits = [
    suggestion.parent ? 'under ' + suggestion.parent.title : 'top level',
    suggestion.priority,
    'due: ' + (suggestion.due || 'none'),
    suggestion.person ? suggestion.person.name : 'unassigned',
  ];
  summary.textContent = bits.join(' · ');
  const actions = document.createElement('span');
  actions.className = 'ai-suggestion-actions';
  [['check', 'Accept suggestion', handlers.onAcceptSuggestion, 'board.suggestion-accept'],
    ['x', 'Reject suggestion', handlers.onRejectSuggestion, 'board.suggestion-reject']].forEach(function (entry) {
    const button = document.createElement('button');
    // dynamic-id-exempt: picks one of two constant ids from the table above
    button.dataset.track = entry[3];
    button.type = 'button';
    button.className = 'icon-button ai-suggestion-action';
    button.setAttribute('aria-label', entry[1] + ' for ' + suggestion.task_title);
    button.title = entry[1];
    button.innerHTML = icon(entry[0]);
    button.addEventListener('click', function (event) {
      event.stopPropagation();
      button.disabled = true;
      Promise.resolve(entry[2](suggestion.id)).catch(function () { button.disabled = false; });
    });
    actions.appendChild(button);
  });
  strip.append(summary, actions);
  return strip;
}

/** A lane takes a dropped row: a status column sets its status, a week lane
 *  its due date (`data-drop`, the lane's first day). A drop
 *  on the lane the row is already in changes nothing. */
function wireDropTarget(section, kind, handlers) {
  section.addEventListener('dragover', function (ev) {
    ev.preventDefault();
    ev.dataTransfer.dropEffect = 'move';
    section.classList.add('is-drop-target');
  });
  section.addEventListener('dragleave', function (ev) {
    if (!section.contains(ev.relatedTarget)) section.classList.remove('is-drop-target');
  });
  section.addEventListener('drop', function (ev) {
    ev.preventDefault();
    section.classList.remove('is-drop-target');
    const id = Number(ev.dataTransfer.getData('text/plain'));
    if (!id || section.querySelector('.trow[data-id="' + id + '"]')) return;
    const drop = section.dataset.drop;
    const write = kind === 'status' ? handlers.onStatus(id, drop) : handlers.onDue(id, drop);
    Promise.resolve(write).catch(function () { /* toasted by the caller */ });
  });
}
