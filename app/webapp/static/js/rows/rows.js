/* task-os — the ONE task row every view renders.
 *
 * Board, Today, the done journal and the Search tab's
 * task hits are different *renderings* of the same list, not different
 * features — so they share one row and one sort, built here. The row is the
 * fleet's vendored action-row: tapping it opens the task, and
 *
 *   leading   the completion circle — the one toggle a row shows: an open
 *             task completes (a recurring one rolls to its next date), a
 *             closed one reopens; both through the shared action runner, so
 *             both come with Undo
 *   main      the title (one line, ellipsized) over ONE quiet meta line on a
 *             budget (`metaLine`): due · exception chips · one context
 *             name · at most two counts. Passive text: nothing on it is its
 *             own tap target, so the whole line opens the task
 *   verb      Move — the one visible action, on a fine pointer: the
 *             date sheet, because re-dating is most of the owner's edits
 *   trailing  one 44px ⋯ kebab: every other action (rowmenu.js — status,
 *             move, priority, folder, AI, issue). Right-
 *             click and the keyboard's menu key open the same menu
 *
 * Select mode swaps the circle for the checkbox and drops the verb and the
 * kebab: there the row's one job is to tick and the bulk bar owns the actions.
 * On a touch screen a long-press on a row enters it with that row ticked.
 * A view may pass an `extra` line (a Search snippet, an AI suggestion) that
 * wraps under the row — the row itself never changes shape. Flat hairlines
 * between rows, no per-row box.
 */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import {
  blockedLabel, breadcrumbText, fmtDay, isBlocked, isDeferred, relDue, startsLabel, toneChip,
} from '../shared/format.js';
import { recurrenceLabel } from '../quickadd/recurrence.js';
import { labelChip } from '../labels/chip.js';
import { ofTask as labelsOf } from '../labels/store.js';
import { opensTask } from '../tasks/openrow.js';
import { bindRowTouch } from './swipe.js';

export const SORTS = [
  ['due', 'due date'], ['priority', 'priority'], ['updated', 'last modified'], ['created', 'created'], ['title', 'title'],
];
const PRIO_RANK = { high: 0, medium: 1, low: 2, none: 3 };
export const CLOSED = { done: 1, cancelled: 1 };

// ------------------------------------------------------------------ sort
function cmpDue(a, b) {
  if (!a.due && !b.due) return 0;
  if (!a.due) return 1;
  if (!b.due) return -1;
  return a.due.localeCompare(b.due);
}
function cmpPrio(a, b) { return (PRIO_RANK[a.priority] ?? 3) - (PRIO_RANK[b.priority] ?? 3); }

/** The comparator behind `sort` — one rule for flat lists, board columns,
 *  and Today groups, so "sorted by due" means the same
 *  thing on every tab. */
export function compareItems(sort) {
  switch (sort) {
    case 'priority': return function (a, b) { return cmpPrio(a, b) || cmpDue(a, b) || (a.id - b.id); };
    case 'updated': return function (a, b) { return (b.updated_at || '').localeCompare(a.updated_at || '') || (b.id - a.id); };
    case 'created': return function (a, b) { return (b.created_at || '').localeCompare(a.created_at || '') || (b.id - a.id); };
    case 'title': return function (a, b) { return (a.title || '').localeCompare(b.title || '') || (a.id - b.id); };
    default: return function (a, b) { return cmpDue(a, b) || cmpPrio(a, b) || (a.id - b.id); };
  }
}

export function sortItems(items, sort) {
  return items.slice().sort(compareItems(sort));
}

// A–Z that ignores case and reads digit runs as numbers ("Step 2" before "Step 10").
const NAME_ORDER = { sensitivity: 'base', numeric: true };
function cmpName(a, b) { return (a || '').localeCompare(b || '', undefined, NAME_ORDER); }

/**
 * The Board's order inside one lane: due day first, then — within a day —
 * the rows with no project, then the projects A–Z, then the title A–Z. The
 * project never clusters rows across days; it only breaks a tie on one.
 * A task with no ancestor has no project.
 */
export function compareDueProjectTitle(a, b) {
  const pa = a.root ? a.root.title : '';
  const pb = b.root ? b.root.title : '';
  // an empty name sorts first by itself, so "no project first" needs no branch
  return cmpDue(a, b) || cmpName(pa, pb) || cmpName(a.title, b.title) || (a.id - b.id);
}

/** A Board lane's rows: the due-day order above for the default sort; a sort
 *  the owner picked in the filter sheet keeps its own meaning. */
export function sortBoardItems(items, sort) {
  return !sort || sort === 'due'
    ? items.slice().sort(compareDueProjectTitle)
    : sortItems(items, sort);
}

export function sortLabel(sort) {
  const s = SORTS.find(function (x) { return x[0] === sort; });
  return s ? s[1] : 'due date';
}

// ------------------------------------------------------------------- row
function metaPart(cls, iconName, text, title) {
  const el = document.createElement('span');
  el.className = 'trow-' + cls;
  if (iconName) el.innerHTML = icon(iconName);
  if (text != null && text !== '') el.appendChild(document.createTextNode(text));
  if (title) el.title = title;
  return el;
}

/** An exception chip on the meta line: the one tone chip, its
 *  text in a label that ellipsizes before the chip leaves the line. */
function flagChip(cls, iconName, text, tone, title) {
  const chip = toneChip('', tone);
  chip.classList.add('trow-flag', 'trow-' + cls);
  if (iconName) chip.innerHTML = icon(iconName);
  const label = document.createElement('span');
  label.className = 'chip-label';
  label.textContent = text;
  chip.appendChild(label);
  if (title) chip.title = title;
  return chip;
}

/** The statuses that are an exception on a row, and their chip's tone: the
 *  status chip's own map (format.js). Todo is the default and done is the
 *  circle; cancelled stays a quiet word (a closed row is already muted). */
const STATUS_FLAGS = { inbox: 'accent', standby: 'neutral' };
const QUIET_STATUSES = { todo: 1, done: 1 };

function sentence(s) { return s.charAt(0).toUpperCase() + s.slice(1); }

/**
 * Build the meta line on its budget: one quiet line that never loses a figure
 * to the ellipsis on a 390px phone. It is the vendored split meta
 * (`_vendored/controls/action-row/README.md`, "The split meta"):
 *
 *   words      `.action-row-meta-text`, the only part that ellipsizes: ONE
 *              name, the project when the view does not group by it, else the
 *              issue code (or the pill standing for it, the assignee pill, a
 *              quiet status word)
 *   figures    `.action-row-meta-tail`, never cut: the due (relative, the
 *              repeat glyph beside it when the task recurs), the exception
 *              chips only, in the status chip's tone map (Blocked or the day
 *              its start arrives, blocked wins; an Inbox / Standby status where
 *              the view does not already say it; High; no mark for medium or
 *              low, and no danger tone: priority is a mode, not an alarm), and
 *              at most two counts, child tasks and comments
 *
 * The link glyphs (folder, AI conversation, issue) and the person are not on
 * the row: the row menu opens each link, the drawer shows all of them.
 * @param {object} t
 * @param {{hideStatus?: boolean, pills?: boolean, assignee?: string}} [opts]
 *        pills: a title pill names the project, so a task with a project has no
 *        context name here (never its issue code in the project's place);
 *        hideStatus: the view already says the status (the Board's columns);
 *        assignee: a neutral pill naming who the task is assigned to (Everyone views)
 */
export function metaLine(t, opts) {
  const o = opts || {};
  const meta = document.createElement('span');
  meta.className = 'trow-meta action-row-meta';
  // always present, even empty: the vendored stylesheet drops the tail's
  // leading dot after an empty one
  const words = document.createElement('span');
  words.className = 'action-row-meta-text';
  meta.appendChild(words);
  const figures = document.createElement('span');
  figures.className = 'action-row-meta-tail';
  const recur = t.recurrence ? recurrenceLabel(t.recurrence, t.recurrence_anchor, t.recurrence_interval) : '';
  if (t.due) {
    const rel = relDue(t.due);
    const due = metaPart('due' + (rel.tone ? ' due-' + rel.tone : ''), null, rel.text, t.due);
    // The ISO date as a value — Today reads it for the row's overdue tint.
    due.dataset.due = t.due;
    if (recur) due.prepend(metaPart('recur', 'repeat', '', recur));
    figures.appendChild(due);
  } else if (recur) {
    figures.appendChild(metaPart('recur', 'repeat', '', recur));
  }
  // the clock says "starts"; the words are on the tooltip, to keep the
  // budget at 390px
  if (isBlocked(t)) figures.appendChild(flagChip('blocked', null, 'Blocked', 'neutral', blockedLabel(t)));
  else if (isDeferred(t)) {
    figures.appendChild(flagChip('starts', 'clock', startsLabel(t.starts).replace(/^starts /, ''), 'neutral',
      'Starts ' + fmtDay(t.starts)));
  }
  if (!o.hideStatus && STATUS_FLAGS[t.status]) {
    figures.appendChild(flagChip('state', null, sentence(t.status), STATUS_FLAGS[t.status], 'Status ' + t.status));
  } else if (!o.hideStatus && !QUIET_STATUSES[t.status]) {
    words.appendChild(metaPart('state', null, t.status, 'Status ' + t.status));
  }
  if (t.priority === 'high') figures.appendChild(flagChip('prio', null, 'High', 'neutral', 'Priority high'));
  const project = t.root && !o.pills ? t.root.title : '';
  // the part names the root; its tooltip is the whole path (a journal row
  // three levels down reads "Home renovation › Kitchen" on hover)
  if (project) words.appendChild(metaPart('project', null, project, breadcrumbText(t.breadcrumb) || project));
  else if (t.code && !(o.pills && t.root)) words.appendChild(metaPart('code', null, t.code, 'Code ' + t.code));
  // The project pill's twin: a lane too narrow to lead the title with it
  // (styles/rows.css, `@container lane`) shows it here, in the words slot,
  // where it can ellipsize without starving the title.
  if (o.pills && t.root) {
    const twin = projectPill(t);
    twin.classList.replace('trow-pill-project', 'trow-pill-project-compact');
    words.appendChild(twin);
  }
  // who the task is assigned to, where the view shows everyone's (the Board's Everyone scope)
  if (o.assignee) words.appendChild(pill('assignee', o.assignee, 'neutral', 'Assigned to ' + o.assignee));
  appendLabels(words, labelsOf(t));
  if (t.child_count) figures.appendChild(metaPart('kids trow-count', 'list-tree', String(t.child_count), t.child_count + (t.child_count === 1 ? ' child task' : ' child tasks')));
  if (t.comment_count) {
    figures.appendChild(metaPart('comments trow-count', 'message-square', String(t.comment_count),
      t.last_comment ? t.last_comment.author + ': ' + (t.last_comment.body || '') : t.comment_count + (t.comment_count === 1 ? ' comment' : ' comments')));
  }
  if (figures.firstChild) meta.appendChild(figures);
  return meta;
}

/** The task's labels at the end of the words slot, in label order: every chip
 *  is drawn with its rank, and styles/labels.css shows two on a desktop row and
 *  one on the phone, each followed by its own "+N" naming the rest. */
function appendLabels(words, labels) {
  labels.forEach(function (label, i) {
    const chip = labelChip(label, 'trow-pill trow-pill-label');
    chip.dataset.rank = String(i + 1);
    words.appendChild(chip);
  });
  [['desk', 2], ['phone', 1]].forEach(function (cap) {
    if (labels.length <= cap[1]) return;
    const rest = labels.slice(cap[1]);
    const more = pill('label-more', '+' + rest.length, 'neutral',
      rest.map(function (l) { return l.name; }).join(', '));
    more.classList.add('label-more');
    more.dataset.for = cap[0];
    words.appendChild(more);
  });
}

/** A pill: the vendored chip, its text in a label that ellipsizes before the
 *  pill crowds its neighbours out. */
function pill(cls, text, tone, title) {
  const el = toneChip('', tone);
  el.classList.add('trow-pill', 'trow-pill-' + cls);
  const label = document.createElement('span');
  label.className = 'chip-label';
  label.textContent = text;
  el.appendChild(label);
  el.title = title;
  return el;
}

/** The project pill that leads a row's title where the view asks for it (the
 *  Board); null for a task with no project. */
function projectPill(t) {
  return t.root ? pill('project', t.root.title, 'accent', breadcrumbText(t.breadcrumb) || t.root.title) : null;
}

/**
 * The completion circle: the row's one leading toggle. Pressed = closed. A
 * tap completes an open task (a recurring one rolls instead) and reopens a
 * closed one — through the view's row menu, which commits through the shared
 * runner (toast + Undo); a view without one falls back to the status call.
 */
function doneToggle(t, handlers) {
  const closed = !!CLOSED[t.status];
  const btn = document.createElement('button');
  btn.dataset.track = 'row.done';
  btn.type = 'button';
  btn.className = 'icon-button trow-done action-row-fav';
  btn.setAttribute('aria-pressed', closed ? 'true' : 'false');
  btn.setAttribute('aria-label', 'Complete ' + t.title);
  btn.title = closed ? 'Reopen' : (t.recurrence ? 'Complete — rolls to the next date' : 'Complete');
  btn.innerHTML = icon('circle', 'action-row-fav-off') + icon('circle-check', 'action-row-fav-on');
  btn.addEventListener('click', function () {
    if (handlers.menu) { handlers.menu.toggleDone(t, btn); return; }
    Promise.resolve(handlers.onStatus(t.id, closed ? 'todo' : (t.recurrence ? 'complete' : 'done')))
      .catch(function () { /* the caller toasts the failure */ });
  });
  return btn;
}

/**
 * Move: the row's one visible verb, because re-dating is most of what
 * the owner does to a task — opening the date sheet beside the row. The
 * vendored `.action-row-verb`: a plain 44px icon button like the kebab beside
 * it, nothing painted at rest. A fine pointer only
 * (styles/rows.css): a touch screen swipes the row left for the same sheet.
 */
function moveVerb(t, menu) {
  const btn = document.createElement('button');
  btn.dataset.track = 'row.move';
  btn.type = 'button';
  btn.className = 'icon-button action-row-verb trow-move';
  btn.setAttribute('aria-label', 'Move ' + t.title + ' to another date');
  btn.setAttribute('aria-haspopup', 'dialog');
  btn.title = 'Move… (D)';
  btn.innerHTML = icon('calendar-days');
  btn.addEventListener('click', function () { menu.move(t, btn); });
  return btn;
}

/**
 * The row's ⋯ kebab, wired to the view's menu. A right-click on the row (and
 * the menu key, which the browser sends as the same event) opens that menu
 * too — on a fine pointer only: a touch long-press starts Select mode instead.
 */
function rowKebab(t, menu, li) {
  const kebab = document.createElement('button');
  kebab.type = 'button';
  kebab.className = 'icon-button trow-kebab action-row-kebab';
  kebab.dataset.track = 'row.menu';
  kebab.setAttribute('aria-label', 'More actions for ' + t.title);
  kebab.innerHTML = icon('ellipsis-vertical');
  menu.attach(t, kebab);
  li.addEventListener('contextmenu', function (ev) {
    if (!window.matchMedia('(pointer: fine)').matches) return;
    if (ev.target.closest('a, input, select, textarea')) return;   // the browser's own menu there
    ev.preventDefault();
    if (kebab.getAttribute('aria-expanded') !== 'true') kebab.click();
  });
  return kebab;
}

/** A mouse click holding Ctrl, Cmd or Shift. A touch or pen tap and a key
 *  press (no click count) are not one. `pressed` is the pointer type of the
 *  press before the click: WebKit calls a tap's click a mouse click, and only
 *  its `pointerdown` says touch. */
function isPickClick(ev, pressed) {
  const pointer = pressed || ev.pointerType;
  return (ev.ctrlKey || ev.metaKey || ev.shiftKey) && ev.detail > 0
    && pointer !== 'touch' && pointer !== 'pen';
}

/** The ids of the rows on screen in `row`'s pane, in document order. */
function visibleIds(row) {
  return Array.from(row.closest('.pane').querySelectorAll('.trow[data-id]'))
    .filter(function (el) { return el.getClientRects().length > 0; })
    .map(function (el) { return Number(el.dataset.id); });
}

/**
 * One task row.
 * @param {object} t                    a list summary (/api/tasks item, board/today item, search hit)
 * @param {{onOpen: (id:number)=>void, onStatus: (id:number, status:string)=>Promise<any>,
 *          onToggleSelect?: (id:number)=>void,
 *          onPickSelect?: (id:number, range:?number[])=>void,
 *          menu?: {attach: (t:object, kebab:HTMLElement)=>void,
 *                  toggleDone: (t:object, el:HTMLElement)=>void,
 *                  move: (t:object, el:HTMLElement)=>void}}} handlers
 *          menu (optional) is the view's row menu (rowmenu.js) — the kebab,
 *          the circle and the Move verb all commit through it
 * @param {{depth?: number, extra?: HTMLElement,
 *          hideStatus?: boolean, draggable?: boolean, tag?: string, selectable?: boolean,
 *          selected?: boolean, swipe?: boolean, verb?: boolean,
 *          pills?: boolean, assignee?: string}} [opts]
 *          pills      = true where the row leads its title with the project as a pill
 *                       (the Board; the project then leaves the meta line);
 *          assignee   = the assigned person's name, a pill on the meta line — passed only
 *                       where the view shows everyone's tasks;
 *          extra      = a line that wraps under the row (a Search snippet);
 *          tag        = the element name ('li' default, 'div' for a non-list host);
 *          selectable = Select mode is on: the checkbox replaces the
 *                       circle, the kebab goes, and the row gesture ticks;
 *          swipe      = false where the view owns the sideways swipe (the Board);
 *          verb       = false where a column is too narrow for a third square
 *                       (the Board's columns; the ⋯ menu and `d` still move);
 */
export function taskRow(t, handlers, opts) {
  const o = opts || {};
  const li = document.createElement(o.tag || 'li');
  li.className = 'trow action-row' + (CLOSED[t.status] ? ' is-closed' : '')
    + (o.selectable ? ' has-select' : '') + (o.selected ? ' is-selected' : '');
  li.dataset.id = String(t.id);
  opensTask(li, t.id);
  li.dataset.surface = 'row.item';
  li.dataset.status = t.status;
  if (o.depth != null) li.style.setProperty('--depth', String(o.depth));
  // Where the view can select, a touch long-press does (swipe.js). A draggable
  // row would be lifted by that same press on a touch screen.
  if (handlers.onPickSelect) li.classList.add('is-holdable');
  if (o.draggable && !(handlers.onPickSelect && window.matchMedia('(pointer: coarse)').matches)) li.draggable = true;

  // In Select mode the whole row is a tick target — the same gesture that
  // opens the task otherwise. One affordance for the Board's cards AND
  // Today's rows, because both render this row.
  // Where the view can select, Ctrl / Cmd+click ticks the row and Shift+click
  // the range up to it, in Select mode or not.
  let pressed = '';
  const activate = function (ev) {
    if (handlers.onPickSelect && isPickClick(ev, pressed)) {
      ev.preventDefault();
      // the order is read first: entering Select mode rebuilds the rows
      handlers.onPickSelect(t.id, ev.shiftKey ? visibleIds(li) : null);
      return;
    }
    if (o.selectable) handlers.onToggleSelect(t.id); else handlers.onOpen(t.id);
  };

  if (o.selectable) {
    const box = document.createElement('input');
    box.dataset.track = 'row.select';
    box.type = 'checkbox';
    box.className = 'check trow-check';
    box.checked = !!o.selected;
    box.setAttribute('aria-label', 'Select ' + t.title);
    box.addEventListener('change', function () { handlers.onToggleSelect(t.id); });
    li.appendChild(box);
  }

  if (!o.selectable) li.appendChild(doneToggle(t, handlers));

  const main = document.createElement('button');
  main.dataset.track = 'row.open';
  main.type = 'button';
  main.className = 'trow-main action-row-main';
  main.setAttribute('aria-label', (o.selectable ? 'Select ' : '') + t.title);
  const title = document.createElement('span');
  title.className = 'trow-title action-row-title';
  title.textContent = t.title;
  title.title = t.title;
  // the user's own words, no casing choice of the app: the casing measure skips them
  title.dataset.userContent = '';
  const lead = o.pills ? projectPill(t) : null;
  if (lead) {
    // the project pill leads the title on one line; the title keeps the ellipsis
    const head = document.createElement('span');
    head.className = 'trow-head';
    head.append(lead, title);
    main.appendChild(head);
  } else {
    main.appendChild(title);
  }
  const meta = metaLine(t, o);
  if (meta.childNodes.length) main.appendChild(meta);
  main.addEventListener('pointerdown', function (ev) { pressed = ev.pointerType; });
  main.addEventListener('click', activate);
  li.appendChild(main);

  if (handlers.menu && !o.selectable && !CLOSED[t.status] && o.verb !== false) li.appendChild(moveVerb(t, handlers.menu));
  if (handlers.menu && !o.selectable) li.appendChild(rowKebab(t, handlers.menu, li));
  // The touch gestures (swipe.js), never in Select mode. A swipe runs a row
  // action — an open task's row only (a closed one's circle reopens it), and
  // not where the view swipes sideways itself (the phone Board's carousel). A
  // long-press enters Select mode, on every row of a view that can select.
  const onHold = handlers.onPickSelect && !o.selectable
    ? function () { handlers.onPickSelect(t.id, null); } : null;
  if (handlers.menu && !o.selectable && !CLOSED[t.status] && o.swipe !== false) handlers.menu.swipe(t, li, onHold);
  else if (onHold) bindRowTouch(li, { onHold: onHold });
  if (o.extra) {
    o.extra.classList.add('trow-extra');
    li.appendChild(o.extra);
  }
  return li;
}

/**
 * A flat list of rows.
 * @param {Array<object>} items
 * @param {{onOpen: Function, onStatus: Function, onToggleSelect?: Function, menu?: object}} handlers
 * @param {object} [opts]  forwarded to every row; `isSelected(id)` resolves
 *                         each row's `selected` flag; `assignees` (member id →
 *                         name) gives each row its assignee pill, passed only
 *                         in the Everyone view
 */
export function rowList(items, handlers, opts) {
  const o = opts || {};
  const ul = document.createElement('ul');
  ul.className = 'trows';
  ul.setAttribute('role', 'list');
  items.forEach(function (t) {
    const rowOpts = Object.assign({}, o);
    if (o.isSelected) rowOpts.selected = o.isSelected(t.id);
    if (o.assignees) rowOpts.assignee = o.assignees[t.owner];
    ul.appendChild(taskRow(t, handlers, rowOpts));
  });
  return ul;
}
