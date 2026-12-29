/* task-os — formatting helpers shared by the rows, the drawer and the panes.
 *
 * Relative dates, timestamps, link chips (URLs / folder placeholders /
 * repo#N inside comment bodies), the small parts a status row is built from
 * (`statusPart` · `codeEl` · `pct`, shared by the Settings sheets and the
 * Email archiving report) and a deliberately small markdown renderer for descriptions.
 * Everything escapes text before it touches innerHTML.
 */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { createRowMenu } from '../../_vendored/controls/row-menu/row-menu.js';
import { api } from './api.js';
import { claudeSession, conversationItems, conversationSettings, launcherFor, menuOnCoarse, resolveConversation } from '../conversations/resume.js';
import { safeUrl } from '../../_vendored/data/safe-link/safe-link.js';

// The status words live in one declared module; callers that already import them from here keep working.
export { STATUSES } from '../tasks/status.js';
export const PRIORITIES = ['high', 'medium', 'low', 'none'];

const DAY_MS = 86400000;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

export function escapeHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

/** Local calendar date as YYYY-MM-DD (never toISOString — that is UTC). */
export function todayISO(d) {
  const t = d || new Date();
  const m = String(t.getMonth() + 1).padStart(2, '0');
  const day = String(t.getDate()).padStart(2, '0');
  return t.getFullYear() + '-' + m + '-' + day;
}

/** A local-date ``YYYY-MM-DD`` as a local midnight ``Date`` — never
 *  ``new Date(iso)``, which `format.js`'s own callers and every other file
 *  doing date arithmetic on an ISO day used to construct by hand
 *  (`new Date(iso + 'T00:00:00')`, nine sites across five files): the
 *  one place that turns an ISO day into a ``Date`` object. */
export function parseISO(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || '');
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
}

/** ``iso`` shifted by ``n`` local calendar days (negative = earlier) — the
 *  one "parse, shift, re-format" the nine duplicated sites above did by hand.
 *  An unparseable ``iso`` is returned unchanged rather than throwing: every
 *  caller already only ever passes a real ISO day. */
export function addDays(iso, n) {
  const d = parseISO(iso);
  if (!d) return iso;
  d.setDate(d.getDate() + n);
  return todayISO(d);
}

/**
 * Relative due label + tone. `{text, tone}` where tone ∈ '' | 'today' |
 * 'overdue' — a row tints overdue with the attention text and due today with
 * the accent text (components.css, the due tones).
 */
export function relDue(iso, now) {
  const d = parseISO(iso);
  if (!d) return { text: '', tone: '' };
  const t = parseISO(todayISO(now));
  const diff = Math.round((d - t) / DAY_MS);
  if (diff === 0) return { text: 'today', tone: 'today' };
  if (diff === 1) return { text: 'tomorrow', tone: '' };
  if (diff === -1) return { text: 'yesterday', tone: 'overdue' };
  if (diff < 0) {
    const n = -diff;
    return { text: (n < 14 ? n + 'd' : Math.round(n / 7) + 'w') + ' ago', tone: 'overdue' };
  }
  if (diff < 14) return { text: 'in ' + diff + 'd', tone: '' };
  if (diff < 60) return { text: 'in ' + Math.round(diff / 7) + 'w', tone: '' };
  return { text: d.getDate() + ' ' + MONTHS[d.getMonth()], tone: '' };
}

/**
 * Is this task still asleep? — a `starts` date the current local day has not
 * reached yet. The ONE place the browser answers that question, so the
 * row marker, the drawer label and the client-side filter agree.
 * @param {object} t     a task summary or detail
 * @param {string} [now] ISO date (tests)
 */
export function isDeferred(t, now) {
  return !!(t && t.starts) && t.starts > todayISO(now ? parseISO(now) : undefined);
}

/** Is this task blocked right now? — it has at least one still-open blocker.
 *  The ONE place the browser answers that question, so the row
 *  marker, the drawer and the client-side filter agree — mirrors `isDeferred`.
 * @param {object} t   a task summary or detail (carries `blocked` server-side)
 */
export function isBlocked(t) {
  return !!(t && t.blocked);
}

/** "blocked by 2" — the meta-line marker a locked task wears. */
export function blockedLabel(t) {
  const n = (t && t.blocker_count) || 0;
  return 'blocked by ' + n;
}

/** "starts 5 Sep" — the quiet marker a sleeping task wears. */
export function startsLabel(iso) {
  const d = parseISO(iso);
  return d ? 'starts ' + d.getDate() + ' ' + MONTHS[d.getMonth()] : '';
}

/** "Sat 5 Sep" — a date named the way a confirmation should name it:
 *  the weekday is what makes "this weekend" checkable at a glance. */
export function fmtDay(iso) {
  const d = parseISO(iso);
  return d ? DAYS[d.getDay()] + ' ' + d.getDate() + ' ' + MONTHS[d.getMonth()] : '';
}

/** "17 Aug 10:15" from an ISO timestamp (local zone). */
export function fmtTs(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  return d.getDate() + ' ' + MONTHS[d.getMonth()] + ' ' + hh + ':' + mm;
}

/** A comment's narrow time column: the time today, "Yest." for yesterday,
 *  else a short date ("17 Aug", with the year once it is not this year's). */
export function fmtCommentWhen(iso, now) {
  const d = new Date(iso);
  if (!iso || isNaN(d.getTime())) return iso || '';
  const ref = now || new Date();
  const day = function (x) { return new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime(); };
  const apart = Math.round((day(ref) - day(d)) / 86400000);
  if (apart === 0) return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  if (apart === 1) return 'Yest.';
  const short = d.getDate() + ' ' + MONTHS[d.getMonth()];
  return d.getFullYear() === ref.getFullYear() ? short : short + ' ' + String(d.getFullYear()).slice(2);
}

/** The locale's short date + time from an ISO timestamp — the status-line
 *  stamp the Settings cards and the header ↻ tooltip use. */
export function fmtTsShort(iso) {
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' });
}

// ------------------------------------------------------------------ chips
// Anything that looks like a target inside free text becomes a chip: URLs
// (clickable, new tab), folder placeholders like {onedrive}/house (a
// taskos://open?ref=… link the per-PC opener handles — Step 9), owner/repo#N
// issue refs (GitHub link — Step 8 makes them provider-aware).
const TOKEN_RE = /(https?:\/\/[^\s<>"')\]]+|mailto:[^\s<>"']+|\{[a-z][a-z0-9:_-]*\}[^\s<>"']*|\b[\w.-]+\/[\w.-]+#\d+\b)/g;

function chipEl(kind, label, href, iconName) {
  const el = document.createElement(href ? 'a' : 'span');
  el.className = 'chip chip-' + kind;
  if (href) {
    // security-exempt: callers pass a web or mail address matched by TOKEN_RE, or this app's own taskos:// opener link
    el.href = href;
    if (kind !== 'folder') {
      el.target = '_blank';
      el.rel = 'noopener';
    }
  }
  el.innerHTML = icon(iconName || (kind === 'folder' ? 'folder' : (kind === 'issue' ? 'git-branch' : (kind === 'email' ? 'mail' : 'link'))));
  const t = document.createElement('span');
  t.className = 'chip-label';
  t.textContent = label;
  el.appendChild(t);
  el.title = href || label;
  return el;
}

function shortUrl(u) {
  try {
    const url = new URL(u);
    const path = url.pathname.replace(/\/$/, '');
    const s = url.host + (path && path !== '/' ? path : '');
    return s.length > 42 ? s.slice(0, 40) + '…' : s;
  } catch (_) {
    return u.length > 42 ? u.slice(0, 40) + '…' : u;
  }
}

/** A folder ref's default label: just the last path segment (e.g.
 *  "extraescolares" from "{onedrive}/Documentos/…/extraescolares") — the
 *  same short-label contract shortUrl() gives web links, instead of the
 *  full ref relying on CSS ellipsis. The full path stays in the title. */
function shortFolderLabel(ref) {
  const clean = String(ref || '').replace(/\/+$/, '');
  const parts = clean.split('/');
  return parts[parts.length - 1] || clean;
}

// ------------------------------------------------------- folder chips
// A folder ref is a link the browser hands to the per-PC opener
// (taskos://open?ref=…, assets/opener/README.md). The page never resolves a ref
// itself: `resolved` is the server's absolute path (this install's
// placeholders) and is only ever shown — as the tooltip, in the copy popover.
// Coarse pointer (phone): no Explorer to open, so the tap opens the chip's
// web twin directly — the carried `url`, else one resolved on demand from
// POST /api/resolve (web_roots); only a ref with no web twin at all
// falls back to the path-to-copy popover. Fine pointer: the link goes to the
// opener, and once — the first click ever on this browser — a hint appears
// under the chip: "Nothing opened? Install the opener".
const HINT_KEY = 'task-os.opener-hint';
export const OPENER_SCHEME = 'taskos://open?ref=';

export function openerHref(ref) {
  return OPENER_SCHEME + encodeURIComponent(String(ref || ''));
}

/** The chip's web twin, established once per chip: the `url` it carries, else
 *  what POST /api/resolve derives from config.web_roots — null when
 *  neither. Link chips (a .msg email ref, an attached file) never carry a
 *  url, so the on-demand resolve is what gives them a one-tap open. */
async function chipWebUrl(info) {
  if (info.url) return info.url;
  if (info.webChecked) return null;
  info.webChecked = true;
  try {
    const r = await api('/api/resolve', { method: 'POST', body: { ref: info.ref } });
    info.url = r.web_url || null;
  } catch (_) { info.url = null; }
  return info.url;
}

let pop = null;
// Where the popover's anchor sat when it opened: the popover is placed from
// that rect, so a scroll only matters once the anchor has moved from it.
let popAnchor = null;
let popAnchorAt = null;

/** Close the popover when a scroll carried its anchor away. WebKit also fires
 *  `scroll` on a text input and on a scroller that did not move, which must
 *  not dismiss a popover that has only just opened. */
function hideIfAnchorMoved() {
  if (!pop || pop.hidden) return;
  if (!popAnchor || !popAnchor.isConnected) { hideFolderPopover(); return; }
  const r = popAnchor.getBoundingClientRect();
  if (Math.abs(r.top - popAnchorAt.top) > 1 || Math.abs(r.left - popAnchorAt.left) > 1) hideFolderPopover();
}

function popEl() {
  if (pop) return pop;
  pop = document.createElement('div');
  pop.id = 'folderPop';
  pop.className = 'folder-pop card';
  pop.setAttribute('role', 'dialog');
  pop.dataset.surface = 'chip.folder-popover';
  pop.setAttribute('aria-label', 'Folder');
  pop.hidden = true;
  document.body.appendChild(pop);
  document.addEventListener('click', function (ev) {
    if (!pop.hidden && !pop.contains(ev.target) && !ev.target.closest('.chip-folder, .chip-ai')) hideFolderPopover();
  });
  // Escape closes the popover and stops there: the capture phase runs
  // before app.js's document-level Escape, which would also close the drawer
  // the popover sits on. A hidden popover lets the key through untouched.
  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape' || pop.hidden) return;
    ev.stopPropagation();
    hideFolderPopover();
  }, true);
  window.addEventListener('scroll', hideIfAnchorMoved, true);
  window.addEventListener('resize', hideFolderPopover);
  return pop;
}

export function hideFolderPopover() {
  if (pop) pop.hidden = true;
}

/** Put `row` in the popover `el` and show it under `anchor`, flipped above when it would run off the bottom. */
function placeFolderPopover(el, row, anchor) {
  el.appendChild(row);
  el.hidden = false;
  const r = anchor.getBoundingClientRect();
  const w = el.offsetWidth || 320;
  const left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8));
  let top = r.bottom + 6;
  if (top + el.offsetHeight > window.innerHeight - 8) top = Math.max(8, r.top - el.offsetHeight - 6);
  el.style.left = left + 'px';
  el.style.top = top + 'px';
  popAnchor = anchor;
  popAnchorAt = { top: r.top, left: r.left };
}

/** Plain HTTP has no clipboard API: copy through a selected textarea. `host`
 *  must be inside the open modal when there is one, because the page behind a
 *  modal is inert and a copy made out there takes nothing. */
function copyThroughSelection(text, host) {
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.setAttribute('aria-hidden', 'true');
  area.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;';
  const previous = document.activeElement;
  host.appendChild(area);
  try {
    area.focus({ preventScroll: true });
    area.select();
    area.setSelectionRange(0, text.length);
    return document.activeElement === area && document.execCommand('copy');
  } finally {
    area.remove();
    if (previous && previous.focus) previous.focus({ preventScroll: true });
  }
}

/** Put `text` on the clipboard; rejects when nothing was copied. With no
 *  clipboard API the fallback runs before the first await, still inside the tap.
 *  `host` is where its textarea goes, the page body by default. */
export async function writeClipboard(text, host) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch (err) {
      console.warn('Clipboard API refused:', err && err.message);
    }
  }
  if (!copyThroughSelection(text, host || document.body)) {
    throw new Error('the browser blocked the clipboard');
  }
}

/** A Copy button's write: the button flashes "Copied", or says it failed. */
export async function copyText(text, btn) {
  try {
    await writeClipboard(text, btn && btn.closest('dialog[open]'));
    if (btn) {
      const prev = btn.innerHTML;
      btn.innerHTML = icon('check') + ' Copied';
      // security-exempt: restores this button's own markup, read just before it was replaced
      setTimeout(function () { btn.innerHTML = prev; }, 1200);
    }
  } catch (err) {
    console.warn('Copy failed:', err && err.message);
    if (btn) btn.textContent = 'Copy failed';
  }
}

/**
 * Show the folder popover under `anchor`.
 * @param {HTMLElement} anchor
 * @param {{ref: string, resolved?: string|null, url?: string|null}} info
 * @param {'copy'|'hint'} mode  copy = the path to copy (phone / no opener);
 *                              hint = "Nothing opened? Install the opener" (once, desktop)
 */
export function showFolderPopover(anchor, info, mode) {
  const el = popEl();
  el.innerHTML = '';
  el.dataset.mode = mode;
  const path = info.resolved || info.ref;
  if (mode === 'hint') {
    const p = document.createElement('p');
    p.className = 'folder-pop-hint';
    p.appendChild(document.createTextNode('Nothing opened? '));
    const a = document.createElement('a');
    a.dataset.track = 'folder-pop.install';
    a.href = '#settings/opener';
    a.className = 'folder-pop-install';
    a.textContent = 'Install the opener — 30 s';
    a.addEventListener('click', function () { hideFolderPopover(); });
    p.appendChild(a);
    p.appendChild(document.createTextNode(' — the browser asks once, then Explorer opens the folder on this PC.'));
    el.appendChild(p);
  } else {
    const t = document.createElement('p');
    t.className = 'folder-pop-title';
    t.textContent = info.resolved ? 'Folder — path on the server PC' : 'Folder ref';
    el.appendChild(t);
  }
  const code = document.createElement('code');
  code.className = 'folder-pop-path';
  code.textContent = path;
  el.appendChild(code);
  const row = document.createElement('div');
  row.className = 'folder-pop-actions';
  const copy = document.createElement('button');
  copy.dataset.track = 'folder-pop.copy';
  copy.type = 'button';
  copy.className = 'button-surface folder-pop-copy';
  copy.innerHTML = icon('copy') + ' Copy path';
  copy.addEventListener('click', function () { copyText(path, copy); });
  row.appendChild(copy);
  if (info.url) {
    const web = document.createElement('a');
    web.className = 'button-ghost';
    web.href = safeUrl(info.url);
    web.target = '_blank';
    web.rel = 'noopener';
    web.innerHTML = icon('globe') + ' Open web link';
    row.appendChild(web);
  }
  placeFolderPopover(el, row, anchor);
}

/**
 * The folder chip: `<a class="chip chip-folder" href="taskos://open?ref=…" title="<resolved>">`.
 * @param {string} ref                    the unresolved ref ({onedrive}/…)
 * @param {{resolved?: string|null, url?: string|null, label?: string|null, icon?: string}} [opts]
 *        `icon` swaps the glyph (an email link's .msg ref opens through the same opener — mail glyph)
 */
export function folderChip(ref, opts) {
  const o = opts || {};
  const info = { ref: String(ref || ''), resolved: o.resolved || null, url: o.url || null };
  const el = chipEl('folder', o.label || shortFolderLabel(info.ref), openerHref(info.ref), o.icon || null);
  el.title = info.resolved || info.ref;
  el.dataset.ref = info.ref;
  if (info.resolved) el.dataset.resolved = info.resolved;
  el.addEventListener('click', function (ev) {
    ev.stopPropagation();          // never also opens the row's drawer
    if (o.onTap) { ev.preventDefault(); o.onTap(el); return; }
    openFolderInfo(info, el, ev);
  });
  return el;
}

/**
 * The pick a "moved, pick" chip offers (`check` is the payload's `folder_check`):
 * one button per candidate folder-explorer named, and the nearest folder that
 * still exists. `onPick(ref)` re-points the link; a candidate is never chosen here.
 * @param {HTMLElement} anchor
 * @param {{answer: string, candidates: Array<{ref: string, path: string, name: string}>, nearest_ref: ?string}} check
 * @param {function(string): void} onPick
 */
export function showFolderPick(anchor, check, onPick) {
  const el = popEl();
  el.innerHTML = '';
  el.dataset.mode = 'pick';
  const title = document.createElement('p');
  title.className = 'folder-pop-title';
  title.textContent = 'This folder was moved or renamed';
  const said = document.createElement('p');
  said.className = 'folder-pop-hint';
  const candidates = check.candidates || [];
  said.textContent = candidates.length
    ? 'Pick its new folder — folder-explorer could not prove which one it is:'
    : 'folder-explorer found no folder like it. Set the folder by hand under Edit the folder and links.';
  el.append(title, said);
  candidates.forEach(function (c) {
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset.track = 'folder-pop.pick';
    b.className = 'button-ghost folder-pop-candidate';
    b.title = c.path || c.ref;
    b.innerHTML = icon('folder');
    const name = document.createElement('span');
    name.textContent = c.name || shortFolderLabel(c.ref);
    const where = document.createElement('span');
    where.className = 'muted folder-pop-candidate-ref';
    where.textContent = c.ref;
    b.append(name, where);
    b.addEventListener('click', function () { hideFolderPopover(); onPick(c.ref); });
    el.appendChild(b);
  });
  const row = document.createElement('div');
  row.className = 'folder-pop-actions';
  if (check.nearest_ref) {
    const near = document.createElement('a');
    near.dataset.track = 'folder-pop.nearest';
    near.className = 'button-surface';
    near.href = openerHref(check.nearest_ref);
    near.title = check.nearest_ref;
    near.innerHTML = icon('folder') + ' Open the nearest folder';
    row.appendChild(near);
  }
  placeFolderPopover(el, row, anchor);
}

/** Follow a link the way a tap on an `<a>` would — `taskos://` reaches the
 *  per-PC opener this way without the page navigating away. */
export function followLink(href) {
  const a = document.createElement('a');
  // security-exempt: callers pass the address of a chip built above, this app's own taskos:// opener links included
  a.href = href;
  a.rel = 'noopener';
  a.hidden = true;
  // In the document for the click, so a page-level click listener sees it as it sees any link.
  document.body.appendChild(a);
  a.click();
  a.remove();
}

/** What a tap on a folder does. `ev` is the chip's own click, whose default
 *  IS the `taskos://` navigation on a PC; without one (the row menu's Open
 *  folder, has no chip to tap) the navigation is made here. Popovers
 *  sit beside `anchor`. */
function openFolderInfo(info, anchor, ev) {
  if (window.matchMedia('(pointer: coarse)').matches) {
    if (ev) ev.preventDefault();
    if (info.url) { window.open(info.url, '_blank', 'noopener'); return; }
    chipWebUrl(info).then(function (url) {
      if (url) {
        // an async window.open can be popup-blocked — fall back to navigating
        if (!window.open(url, '_blank', 'noopener')) location.assign(url);
      } else {
        showFolderPopover(anchor, info, 'copy');
      }
    });
    return;
  }
  if (!ev) followLink(openerHref(info.ref));
  let seen = false;
  try { seen = localStorage.getItem(HINT_KEY) === '1'; } catch (_) { /* private mode */ }
  if (!seen) {
    try { localStorage.setItem(HINT_KEY, '1'); } catch (_) { /* private mode */ }
    setTimeout(function () { showFolderPopover(anchor, info, 'hint'); }, 350);
  }
}

/** Open a task's folder from somewhere that is not its chip (the row menu).
 *  @param {object} t  a task summary (`folder_ref`, `folder_resolved`, `folder_url`) */
export function openTaskFolder(t, anchor) {
  openFolderInfo({ ref: String(t.folder_ref || ''), resolved: t.folder_resolved || null, url: t.folder_url || null }, anchor, null);
}

// --------------------------------------------------------- AI conversation chips
// One kind for every provider — a Claude Code / claude.ai / ChatGPT /
// Gemini / Copilot conversation URL gets the same bot chip, no per-provider
// split. A tap opens the conversation's menu (js/conversations/resume.js):
// Open conversation, and for a Claude Code session Resume in App Launcher (or
// Lite) and Resume in CLI on this PC, the Settings → Conversations choice
// first. On a phone, where there is no CLI, the tap opens the web
// page unless a launcher is the default.
export const AI_URL_RE = /^https?:\/\/(?:www\.)?(?:claude\.ai\/|chatgpt\.com\/|chat\.openai\.com\/|gemini\.google\.com\/|copilot\.microsoft\.com\/|github\.com\/copilot(?:\/|$))/i;

// The `kind` a pasted link is stored under is the server's call
// (`tasks_repo.infer_link_kind`) — the drawer and quick-add POST no
// kind, so the UI, the CLI and any script share one rule.

const aiMenu = createRowMenu({ className: 'ai-menu' });
let aiMenuSeq = 0;

/** The AI-conversation chip: bot glyph; a tap opens its menu, or on a phone
 *  the web page (see above). */
export function aiChip(url, label) {
  const el = chipEl('ai', label || 'AI chat', url, 'bot');
  const coarse = window.matchMedia('(pointer: coarse)').matches;
  if (coarse && !menuOnCoarse(url)) return el;   // plain link → new tab
  const session = claudeSession(url);
  el.addEventListener('click', function (ev) {
    ev.stopPropagation();          // never also opens the row's drawer
    ev.preventDefault();           // the menu opens instead of the link
    // Look the conversation up while the menu is read, so the launcher opens at once.
    if (session && launcherFor(conversationSettings().resume_in)) resolveConversation(session).catch(function () { /* the item says why */ });
  });
  // dynamic-id-exempt: a per-chip counter, the menu's identity only
  const menu = aiMenu.attach('ai-' + (++aiMenuSeq), el, conversationItems(url, followLink), { header: 'AI conversation' });
  menu.dataset.surface = 'conversation.menu';
  return el;
}

/** Build a chip for one target string, kind inferred from its shape.
 *  `opts` (folder refs only): {resolved, url} from the task payload. */
export function chipFor(target, label, opts) {
  const t = String(target || '');
  if (/^https?:\/\//i.test(t)) {
    const issue = /github\.com\/([^/]+\/[^/]+)\/issues\/(\d+)/.exec(t);
    if (issue) return chipEl('issue', label || (issue[1] + '#' + issue[2]), t);
    if (AI_URL_RE.test(t)) return aiChip(t, label);
    return chipEl('web', label || shortUrl(t), t);
  }
  if (/^mailto:/i.test(t)) return chipEl('email', label || t.slice(7), t);
  if (/^mail:\/\//i.test(t)) return chipEl('email', label || t.slice(7), null);
  // a drive-letter path is a ref too: the server folds a profile path to C:/Users/{user}/…
  if (/^\{|^[A-Za-z]:[\\/]/.test(t)) return folderChip(t, Object.assign({ label: label || null }, opts || {}));
  const m = /^([\w.-]+\/[\w.-]+)#(\d+)$/.exec(t);
  if (m) return chipEl('issue', label || t, 'https://github.com/' + m[1] + '/issues/' + m[2]);
  return chipEl('web', label || t, null);
}

/** The chip for a task's issue_ref: provider glyph, repo#N, state on the
 *  chip (open = accent, closed = muted + check) — opens the issue's URL. */
export function issueChip(ref) {
  // short repo name on the chip (cards are narrow); the full owner/repo#N in the title
  const label = String(ref.repo || '').split('/').pop() + '#' + ref.number;
  const href = ref.url || issueUrl(ref.provider, ref.repo, ref.number);
  const el = document.createElement('a');
  const state = ref.state === 'closed' ? 'closed' : (ref.state === 'open' ? 'open' : 'unknown');
  el.className = 'chip chip-issue chip-issue-' + state;
  el.href = safeUrl(href);
  el.target = '_blank';
  el.rel = 'noopener';
  el.innerHTML = icon(providerIcon(ref.provider));
  const t = document.createElement('span');
  t.className = 'chip-label';
  t.textContent = label;
  el.appendChild(t);
  if (state === 'closed') el.insertAdjacentHTML('beforeend', icon('circle-check', 'chip-state'));
  el.title = ref.repo + '#' + ref.number + ' · ' + (ref.state || 'state unknown') + (ref.last_synced ? ' · synced ' + fmtTs(ref.last_synced) : '');
  el.dataset.state = state;
  return el;
}

export function providerIcon(provider) {
  return provider === 'github' ? 'github' : 'git-branch';
}

export function issueUrl(provider, repo, number) {
  const host = provider === 'gitlab' ? 'https://gitlab.com/' : 'https://github.com/';
  return host + repo + (provider === 'gitlab' ? '/-/issues/' : '/issues/') + number;
}

/** Text with its targets rendered as chips → DocumentFragment. */
export function linkify(text) {
  const frag = document.createDocumentFragment();
  const s = String(text == null ? '' : text);
  let last = 0;
  s.replace(TOKEN_RE, function (match, _g, offset) {
    if (offset > last) frag.appendChild(document.createTextNode(s.slice(last, offset)));
    // strip trailing punctuation from a URL match
    let core = match;
    let tail = '';
    const p = /[.,;:!?]+$/.exec(core);
    if (p && !/^\{/.test(core)) { core = core.slice(0, p.index); tail = p[0]; }
    frag.appendChild(chipFor(core));
    if (tail) frag.appendChild(document.createTextNode(tail));
    last = offset + match.length;
    return match;
  });
  if (last < s.length) frag.appendChild(document.createTextNode(s.slice(last)));
  return frag;
}

/** A text that holds exactly one target, a plain web link, → `{url, rest}`
 *  (`rest` is the text with the URL cut out, whitespace tidied); else null.
 *  A folder ref, an issue ref, a mailto or an AI-conversation link is never
 *  the single link: each keeps its chip, whose own behaviour a bare link
 *  would lose. */
export function singleLink(text) {
  const s = String(text == null ? '' : text);
  const found = s.match(TOKEN_RE) || [];
  if (found.length !== 1 || !/^https?:\/\//i.test(found[0])) return null;
  const core = found[0].replace(/[.,;:!?]+$/, '');
  if (AI_URL_RE.test(core)) return null;
  const at = s.indexOf(found[0]);
  const rest = (s.slice(0, at) + s.slice(at + core.length)).replace(/[ \t]+/g, ' ').replace(/ +([,;:.!?])/g, '$1').trim();
  return { url: core, rest: rest };
}

/** One target as a comparison key: trailing sentence punctuation and a closing
 *  slash do not make two spellings of one URL different. */
function targetKey(raw) {
  return String(raw == null ? '' : raw).replace(/[.,;:!?]+$/, '').replace(/\/+$/, '');
}

/** The links a comment does not already show. A comment renders its URLs as
 *  links of its own, so a stored link whose URL sits in any comment's text only
 *  repeats the thread; one no comment carries (the folder, an issue, an email,
 *  a link added by hand) stays. Display only: nothing stored changes. */
export function linksNotInComments(links, comments) {
  const inComments = new Set();
  (comments || []).forEach(function (c) {
    (String(c.body == null ? '' : c.body).match(TOKEN_RE) || []).forEach(function (m) { inComments.add(targetKey(m)); });
  });
  return (links || []).filter(function (l) { return !inComments.has(targetKey(l.url)); });
}

// --------------------------------------------------------------- markdown
/** A small, safe markdown subset: headings, lists, dividers, code, bold/italic, links, paragraphs. */
export function renderMarkdown(md) {
  const lines = String(md == null ? '' : md).replace(/\r\n?/g, '\n').split('\n');
  const out = [];
  let list = null;
  let code = false;
  let para = [];
  function inline(t) {
    let h = escapeHtml(t);
    h = h.replace(/`([^`]+)`/g, '<code>$1</code>');
    h = h.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    h = h.replace(/(^|\W)\*([^*]+)\*(?=\W|$)/g, '$1<em>$2</em>');
    h = h.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    h = h.replace(/(^|\s)(https?:\/\/[^\s<]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
    return h;
  }
  function flushPara() {
    if (para.length) { out.push('<p>' + inline(para.join(' ')) + '</p>'); para = []; }
  }
  function flushList() {
    if (list) { out.push('</' + list + '>'); list = null; }
  }
  lines.forEach(function (raw) {
    const line = raw.replace(/\s+$/, '');
    if (/^```/.test(line)) {
      flushPara(); flushList();
      out.push(code ? '</code></pre>' : '<pre><code>');
      code = !code;
      return;
    }
    if (code) { out.push(escapeHtml(line) + '\n'); return; }
    // a numbered list survives a blank line so its next item keeps counting (a
    // paragraph, heading or other list after it still closes it); bullets don't count
    if (!line.trim()) { flushPara(); if (list !== 'ol') flushList(); return; }
    const h = /^(#{1,3})\s+(.*)$/.exec(line);
    if (h) { flushPara(); flushList(); out.push('<h' + (h[1].length + 2) + '>' + inline(h[2]) + '</h' + (h[1].length + 2) + '>'); return; }
    // before the lists: a spaced divider (`* * *`) also reads as a bullet
    if (/^\s{0,3}([-*_])(\s*\1){2,}$/.test(line)) { flushPara(); flushList(); out.push('<hr>'); return; }
    const ul = /^\s*[-*]\s+(.*)$/.exec(line);
    const ol = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    if (ul || ol) {
      flushPara();
      const want = ul ? 'ul' : 'ol';
      if (list !== want) { flushList(); list = want; out.push('<' + want + '>'); }
      out.push('<li>' + inline((ul || ol)[1]) + '</li>');
      return;
    }
    flushList();
    para.push(line);
  });
  flushPara(); flushList();
  if (code) out.push('</code></pre>');
  return out.join('');
}

// ------------------------------------------------------------------ misc
/** The status chip's tones (design.md "status chip"). */
export const TONES = ['neutral', 'accent', 'attention', 'danger'];

/**
 * The ONE status chip: the chip's shape, its colour the tone (styles/components.css
 * `.chip[data-tone]`). For an exception only — a normal state gets no chip.
 * @param {string} text   sentence case
 * @param {'neutral'|'accent'|'attention'|'danger'} tone
 */
export function toneChip(text, tone) {
  const el = document.createElement('span');
  el.className = 'chip tone-chip';
  el.dataset.tone = TONES.indexOf(tone) >= 0 ? tone : 'neutral';
  el.textContent = text;
  return el;
}

/** Which statuses are an exception, and in what tone: an Inbox arrival is
 *  new work (accent), standby a plain fact (neutral). Todo is the normal
 *  state and done has no tone, so neither is a chip. */
const STATUS_TONES = { inbox: 'accent', standby: 'neutral' };

/** A task's status beside its title (a child, a blocker, a palette hit): the
 *  tone chip for an exception, else the status as a quiet word. */
export function statusMark(status) {
  const s = status || 'inbox';
  const tone = STATUS_TONES[s];
  if (tone) {
    const chip = toneChip(s, tone);
    chip.classList.add('status-mark');
    return chip;
  }
  const el = document.createElement('span');
  el.className = 'status-mark status-word is-' + s;
  el.textContent = s;
  return el;
}

/** The one coloured word a status row leads with — `ok` · `warn` · `off`.
 *  Text, never innerHTML: the reason that follows it is a server string. */
export function statusPart(state, text) {
  const s = document.createElement('span');
  s.className = 'status-' + state;
  s.textContent = text;
  return s;
}

/** A configured value (a path, a model id, a repo) inside a status line. */
export function codeEl(text) {
  const c = document.createElement('code');
  c.textContent = text;
  return c;
}

/** A model id in words, for a reading outside Settings: `claude_haiku`
 *  reads "Claude Haiku". Settings keeps the exact id (codeEl): there it is the
 *  config value you would look for. */
export function modelName(id) {
  return String(id).split('_').filter(Boolean).map(function (w) {
    return w.charAt(0).toUpperCase() + w.slice(1);
  }).join(' ');
}

/** A 0–1 ratio as whole percent, for every reading that shows one. */
export function pct(value) {
  return Math.round(Number(value) * 100) + '%';
}

export function breadcrumbText(crumbs) {
  return (crumbs || []).map(function (c) { return c.title; }).join(' › ');
}
