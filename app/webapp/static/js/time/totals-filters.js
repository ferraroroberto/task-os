/* task-os — Totals' filters: Area and Whose time in the app's one Filters &
 * sort sheet, behind a filter button that counts what is off its default. */

'use strict';

import { filterButton, filterCard, focusClose, sheetActions, sheetBody, sheetRow } from '../filters/filters.js';
import { onceClosed } from '../ui/modal.js';
import { defaultTotals, isCompare, solo } from './data.js';
import { el, segmented } from './dom.js';

const WHO = [{ value: 'me', label: 'Me', track: 'time-who' }, { value: 'all', label: 'Everyone', track: 'time-who' }];

/** Whose time is a choice only with several people, outside the comparison. */
function hasWho(ctx) { return !solo(ctx) && !isCompare(ctx); }

/** What is off its default, in words: the badge's count and the button's name. */
function activeWords(ctx) {
  const t = ctx.st.totals;
  const words = [];
  if (t.area !== defaultTotals(ctx.st.meta).area) {
    const area = ctx.st.meta.areas.find(function (a) { return a.slug === t.area; });
    words.push(area ? area.name : 'All areas');
  }
  if (hasWho(ctx) && t.who !== 'me') words.push('Everyone');
  return words;
}

function areaSelect(ctx, onChange) {
  const select = el('select', 'select-native time-area');
  select.setAttribute('aria-label', 'Area');
  select.dataset.track = 'time-area';
  const all = el('option', '', 'All areas');
  all.value = '';
  select.appendChild(all);
  ctx.st.meta.areas.forEach(function (a) {
    const o = el('option', '', a.name + (a.archived ? ' (archived)' : ''));
    o.value = a.slug;
    select.appendChild(o);
  });
  select.value = ctx.st.totals.area;
  select.addEventListener('change', function () { onChange(select.value); });
  return select;
}

/** Draw (or redraw) the sheet from the state; each change applies at once. */
function drawSheet(ctx, dialog) {
  const t = ctx.st.totals;
  const card = filterCard(dialog);
  const body = sheetBody(card);
  const foot = sheetActions(true, function () {
    t.area = defaultTotals(ctx.st.meta).area;
    t.who = 'me';
    ctx.loadTotals();
    drawSheet(ctx, dialog);
    focusClose(dialog);
  }, function () { dialog.close(); });
  let whoRow = null;
  function sync() {
    if (whoRow) whoRow.hidden = !hasWho(ctx);
    foot.clear.hidden = !activeWords(ctx).length;
  }
  body.appendChild(sheetRow('area', 'Area', areaSelect(ctx, function (v) { t.area = v; sync(); ctx.loadTotals(); })));
  if (!solo(ctx)) {
    const who = segmented('Whose time', WHO, t.who, function (v) {
      t.who = v;
      who.querySelectorAll('.segmented-item').forEach(function (b) {
        b.setAttribute('aria-pressed', String(b.dataset.value === v));
      });
      sync();
      ctx.loadTotals();
    }, 'time-who');
    whoRow = sheetRow('who', 'Whose time', who);
    body.appendChild(whoRow);
  }
  sync();
  card.appendChild(foot.actions);
  dialog.replaceChildren(card);
}

function openSheet(ctx) {
  const dialog = document.getElementById('filterSheet');
  if (dialog.open) return;
  // every change rebuilt the view under the sheet, so focus goes to the new button
  onceClosed(dialog, function () {
    const button = ctx.els.totals.querySelector('.filter-open');
    if (button) button.focus();
  });
  drawSheet(ctx, dialog);
  dialog.showModal();
}

/** The filter button beside Period: its badge counts, its name says what is on. */
export function totalsFilterButton(ctx) {
  const button = filterButton();
  button.dataset.track = 'time-filter';
  const words = activeWords(ctx);
  const badge = button.querySelector('.filter-count');
  badge.textContent = words.length ? String(words.length) : '';
  badge.hidden = !words.length;
  button.classList.toggle('has-value', words.length > 0);
  const name = words.length ? 'Filter, ' + words.length + ' on: ' + words.join(' · ') : 'Filter';
  button.setAttribute('aria-label', name);
  button.title = name;
  button.addEventListener('click', function () { openSheet(ctx); });
  return button;
}
