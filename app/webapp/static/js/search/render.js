/* task-os — Search: the results, or the idle view before a query.
 *
 *   before a query   one hint line naming what the box searches, and the kinds
 *                    this install has not set up folded into one line with a
 *                    link to Settings — no group shells waiting empty. A kind
 *                    whose feature block is switched off is named nowhere
 *   with a query     one group per kind that has hits, Tasks · Folders · Emails
 *                    · Issues in that order, each a flat section headed by an
 *                    `overline` with its count, open; every kind without hits
 *                    folds into ONE line under them. A kind that failed says so
 *                    on its own line, in the danger tone: a fault, not an empty
 *                    result. Hits below the exact ones sit under a quiet
 *                    "Partial / Similar / Closest matches" sub-heading.
 *
 * Takes the composer's `ctx` first (`host`, `meta`, `opts`, `status`,
 * `hitByIdx`). */

'use strict';

import { collapsibleCard } from '../ui/collapsible.js';
import { matchesFilters, matchesScope, statusCoverage } from '../filters/filters.js';
import { sortItems } from '../rows/rows.js';
import { featureOn } from '../shared/features.js';
import { hitRow, taskHitRow } from './hits.js';
import { KINDS, foldParts, hintText, hitWord, placeholderText } from './text.js';
import { tierHeading, tierOf } from './tiers.js';
import { safeUrl } from '../../_vendored/data/safe-link/safe-link.js';

/** The kinds whose feature block is on — the only ones the tab names. */
function kindsOn() {
  return KINDS.filter(function (k) { return !k.block || featureOn(k.block); });
}

export function note(cls, text) {
  const p = document.createElement('p');
  p.className = cls;
  p.textContent = text;
  return p;
}

/** The one folded line, with the Settings link after "Not set up: …". */
function foldLine(fold) {
  const parts = foldParts(fold);
  if (!parts.length) return null;
  const p = note('search-fold muted', parts.join(' · '));
  if (fold.off && fold.off.length) {
    p.appendChild(document.createTextNode(' · '));
    const a = document.createElement('a');
    a.dataset.track = 'search.settings-link';
    a.href = '#settings/search';
    a.textContent = 'Settings';
    p.appendChild(a);
  }
  return p;
}

/** The Emails group's way out to folder-explorer's own email search, with the same words. */
function deepLink(href) {
  const p = document.createElement('p');
  p.className = 'search-deep';
  const a = document.createElement('a');
  a.dataset.track = 'search.emails-deep-link';
  a.href = safeUrl(href);
  a.target = '_blank';
  a.rel = 'noopener';
  a.textContent = 'Search all mail in folder-explorer';
  p.appendChild(a);
  return p;
}

/** One kind's hits: a flat section under an overline header with its count. */
function group(k, countText, countLabel) {
  const parts = collapsibleCard({
    className: 'disclosure-flat search-group', title: k.label, titleClass: 'overline',
    count: countText, countClass: 'section-count search-group-count', bodyClass: 'search-body',
  });
  parts.card.dataset.kind = k.kind;
  parts.card.open = true;
  parts.count.setAttribute('aria-label', countLabel);
  return parts;
}

export function renderIdle(ctx) {
  ctx.meta.textContent = '';
  ctx.hitByIdx.clear();
  const kinds = kindsOn();
  ctx.input.placeholder = placeholderText(kinds);
  const off = (ctx.status || []).filter(function (a) { return !a.configured; }).map(function (a) {
    return kinds.find(function (x) { return x.kind === a.kind; });
  }).filter(Boolean).map(function (k) { return k.label; });
  const down = (ctx.status || []).filter(function (a) { return a.configured && a.state && a.state !== 'ok'; }).map(function (a) {
    const k = KINDS.find(function (x) { return x.kind === a.kind; });
    return note('search-err', (k ? k.label : a.kind) + ' unavailable (' + a.state + ')' + (a.reason ? ' — ' + a.reason : ''));
  });
  const nodes = [note('search-hint muted', hintText(kinds))];
  const fold = foldLine({ off: off });
  if (fold) nodes.push(fold);
  down.forEach(function (n) { nodes.push(n); });
  ctx.host.replaceChildren.apply(ctx.host, nodes);
}

/** A row's tier: a task row carries its hit as `_hit`, a row of any other kind is the hit. */
function rowTier(row) { return tierOf((row._hit || row).match_kind); }

/** The task hits as rows' data, narrowed by the shared filter state and the scope.
 *  Tiers never mix: within one, the server's relevance order stands unless the
 *  owner picked a sort other than the default, which then orders inside the tier. */
function taskHits(ctx, g) {
  const f = ctx.opts.filters ? ctx.opts.filters() : null;
  const tasks = (g.hits || []).map(function (h) {
    const t = Object.assign({}, h.task || {}, { id: h.task_id, _hit: h });
    if (!t.title) t.title = h.title;
    return t;
  });
  if (!f) return tasks;
  const kept = tasks.filter(function (t) { return matchesScope(t, f.scope) && matchesFilters(t, f); });
  const ordered = f.sort && f.sort !== 'due' ? sortItems(kept, f.sort) : kept;
  return ordered.slice().sort(function (a, b) { return rowTier(a) - rowTier(b); });
}

export function render(ctx, res) {
  ctx.hitByIdx.clear();
  let total = 0;
  let idx = 0;
  const groups = [];
  const errors = [];
  const fold = { none: [], hidden: 0, off: [], unscoped: !featureOn('issues') };
  const filters = ctx.opts.filters ? ctx.opts.filters() : null;
  const coverage = filters ? statusCoverage(filters) : '';
  kindsOn().forEach(function (k) {
    const g = res.groups.find(function (x) { return x.kind === k.kind; }) || { kind: k.kind, configured: false, reason: 'no answer', hits: [] };
    if (!g.configured) { fold.off.push(k.label); return; }
    // folder-explorer down, still on its first index or unable to read it: its own line, never "No matches".
    if (g.unavailable) { errors.push(note('search-err', k.label + ' unavailable (' + g.unavailable.state + ') — ' + g.unavailable.reason)); return; }
    if (g.error) { errors.push(note('search-err', k.label + ' failed — ' + g.error)); return; }
    const all = g.hits || [];
    const rows = k.kind === 'tasks' ? taskHits(ctx, g) : all;
    if (k.kind === 'tasks' && !rows.length) fold.hidden = all.length;   // a partial cut shows as "3 of 5" on the group
    if (!rows.length) {
      if (k.kind !== 'tasks' || !all.length) fold.none.push(g.note ? k.label + ' (' + g.note + ')' : (k.kind === 'tasks' && coverage ? k.label + ' (' + coverage + ')' : k.label));
      return;
    }
    const n = k.kind === 'tasks' ? rows.length : (g.count || rows.length);
    total += n;
    let countText = k.kind === 'tasks' && rows.length !== all.length ? rows.length + ' of ' + all.length : String(n);
    if (g.note) countText += ' · ' + g.note;
    const parts = group(k, countText, hitWord(n));
    const ul = document.createElement('ul');
    ul.className = 'trows search-hits';
    ul.setAttribute('role', 'list');
    let tier = 0;
    rows.forEach(function (h) {
      if (rowTier(h) > tier) { tier = rowTier(h); ul.appendChild(tierHeading(tier)); }
      ul.appendChild(k.kind === 'tasks' ? taskHitRow(ctx, h, idx++) : hitRow(ctx, h, idx++));
    });
    parts.body.appendChild(ul);
    if (g.deep_link) parts.body.appendChild(deepLink(g.deep_link));
    groups.push(parts.card);
  });
  // the statuses the task hits cover ride beside the count, so "0 hits" never leaves open whether done and cancelled were looked at
  ctx.meta.textContent = hitWord(total) + (coverage ? ' · ' + coverage : '');
  const nodes = groups.slice();
  const line = foldLine(fold);
  if (line) nodes.push(line);
  ctx.host.replaceChildren.apply(ctx.host, nodes.concat(errors));
  if (ctx.opts.menu) ctx.opts.menu.endRender();
}
