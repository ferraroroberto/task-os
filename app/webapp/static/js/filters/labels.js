/* task-os — the label filter (#1020): the pure rules behind the Labels and Match
 * labels rows of the Filters & sort sheet. The filter state is filters.js's,
 * which calls these so the URL, the list query, the count and the sheet agree.
 *
 * `labels` holds label ids as strings, plus `none` for "carries no label";
 * `labelMatch` is `any` (the default) or `all`, and only means something with
 * two or more ids ticked. Nothing ticked is no label filter at all.
 */

'use strict';

import { labelDot } from '../labels/chip.js';
import * as labelStore from '../labels/store.js';

export const NO_LABEL = 'none';
export const LABEL_MATCHES = [['any', 'Any of them'], ['all', 'All of them']];

function ids(f) { return (f.labels || []).filter(function (v) { return v !== NO_LABEL; }); }

/** Does "all" apply? Only with two or more label ids ticked. */
export function matchesAll(f) { return f.labelMatch === 'all' && ids(f).length > 1; }

/** `?labels=3,5,none&labelmatch=all` → the two filter fields. */
export function labelsFromSearch(p) {
  const labels = (p.get('labels') || '').split(',').map(function (s) { return s.trim(); })
    .filter(function (s) { return /^\d+$/.test(s) || s === NO_LABEL; });
  return { labels: labels, labelMatch: p.get('labelmatch') === 'all' ? 'all' : 'any' };
}

/** The two fields back onto the URL; nothing written at their defaults. */
export function labelsToSearch(f, p) {
  if (f.labels && f.labels.length) p.set('labels', f.labels.join(','));
  if (matchesAll(f)) p.set('labelmatch', 'all');
}

/** The /api/tasks query keys (undefined = not sent). */
export function labelParams(f) {
  return {
    labels: f.labels && f.labels.length ? f.labels : undefined,
    label_match: matchesAll(f) ? 'all' : undefined,
  };
}

/** The same rule on a row that never went through /api/tasks (Search hits). */
export function matchesLabels(t, f) {
  if (!f.labels || !f.labels.length) return true;
  const mine = (t.labels || []).map(String);
  const want = ids(f);
  if (f.labels.indexOf(NO_LABEL) >= 0 && !mine.length) return true;
  if (!want.length) return false;
  return matchesAll(f)
    ? want.every(function (id) { return mine.indexOf(id) >= 0; })
    : want.some(function (id) { return mine.indexOf(id) >= 0; });
}

/** The filter in words, for the filter button's name; null when off. */
export function describeLabels(f) {
  if (!f.labels || !f.labels.length) return null;
  const names = f.labels.map(function (v) {
    if (v === NO_LABEL) return 'no label';
    const l = labelStore.get(v);
    return l ? l.name : 'label #' + v;
  });
  return (matchesAll(f) ? 'all of ' : '') + names.join(', ');
}

function row(name, label, control) {
  const r = document.createElement('div');
  r.className = 'row filter-sheet-row is-stacked';
  r.dataset.name = name;
  const l = document.createElement('span');
  l.id = 'filterSheet-' + name;
  l.textContent = label;
  r.append(l, control);
  return r;
}

/**
 * The sheet's two rows: a tick per label (dot, name) plus No label, then Match
 * labels, shown only while two or more labels are ticked. Nothing is drawn on an
 * install with no labels and no label filter on.
 * @param {object} f  the filter state as drawn
 * @param {(name: string) => (value: *) => void} set  the sheet's setter factory
 * @param {Function} segmented  filters.js's segmented-control builder
 * @returns {HTMLElement[]}
 */
export function labelSheetRows(f, set, segmented) {
  const all = labelStore.all();
  const picked = (f.labels || []).slice();
  if (!all.length && !picked.length) return [];
  const group = document.createElement('div');
  group.className = 'filter-checks';
  group.dataset.name = 'labels';
  group.setAttribute('role', 'group');
  group.setAttribute('aria-labelledby', 'filterSheet-labels');
  const values = all.map(function (l) { return [String(l.id), l]; }).concat([[NO_LABEL, null]]);
  const match = row('labelmatch', 'Match labels',
    segmented('labelmatch', 'Match labels', LABEL_MATCHES, f.labelMatch || 'any', set('labelMatch')));
  function syncMatch(ticked) {
    match.hidden = ticked.filter(function (v) { return v !== NO_LABEL; }).length < 2;
  }
  values.forEach(function (v) {
    const opt = document.createElement('label');
    opt.className = 'filter-check';
    opt.dataset.value = v[0];
    const cb = document.createElement('input');
    cb.dataset.track = 'filters.option';
    cb.type = 'checkbox';
    cb.className = 'check';
    cb.name = 'labels';
    cb.value = v[0];
    cb.checked = picked.indexOf(v[0]) >= 0;
    cb.addEventListener('change', function () {
      const ticked = [];
      group.querySelectorAll('input:checked').forEach(function (el) { ticked.push(el.value); });
      syncMatch(ticked);
      set('labels')(ticked);
    });
    opt.appendChild(cb);
    if (v[1]) opt.appendChild(labelDot(v[1]));
    opt.appendChild(document.createTextNode(v[1] ? v[1].name : 'No label'));
    group.appendChild(opt);
  });
  syncMatch(picked);
  return [row('labels', 'Labels', group), match];
}
