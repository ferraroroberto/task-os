/* task-os — the one search bar: the Search tab's box and the filter strip of
 * Today, the Planner and the done journal are built here, so they cannot drift.
 * Styled by styles/search.css (`.search-box`).
 */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';

/**
 * Fill *box* with the bar: the magnifier, the text input and its clear ×
 * (hidden until there is something to clear). What a caller adds goes before
 * the input (the status pills) or after the × (the count line, the filter
 * button), all inside the one card.
 * @param {HTMLElement} box
 * @param {{label: string, clearTrack: string, placeholder?: string,
 *          inputId?: string, inputClass?: string, clearId?: string}} opts
 * @returns {{input: HTMLInputElement, clear: HTMLButtonElement}}
 */
export function searchBar(box, opts) {
  box.classList.add('card', 'search-box');
  box.innerHTML = icon('search');

  const input = document.createElement('input');
  input.type = 'search';
  input.className = 'search-input' + (opts.inputClass ? ' ' + opts.inputClass : '');
  if (opts.inputId) input.id = opts.inputId;
  input.autocomplete = 'off';
  input.spellcheck = false;
  input.placeholder = opts.placeholder || '';
  input.setAttribute('aria-label', opts.label);

  const clear = document.createElement('button');
  clear.type = 'button';
  clear.className = 'icon-button search-clear';
  if (opts.clearId) clear.id = opts.clearId;
  clear.dataset.track = opts.clearTrack;
  clear.setAttribute('aria-label', 'Clear search');
  clear.title = 'Clear search';
  clear.hidden = true;
  clear.innerHTML = icon('x');

  box.append(input, clear);
  return { input: input, clear: clear };
}

/** The Search tab's bar over its static host: search.js finds the parts by id. */
export function searchTabBar(box) {
  if (!box) return box;
  searchBar(box, {
    label: 'Search everything', placeholder: 'Search tasks, folders, emails, issues…',
    inputId: 'searchInput', clearId: 'searchClear', clearTrack: 'search.clear',
  });
  const meta = document.createElement('span');
  meta.id = 'searchMeta';
  meta.className = 'search-meta muted';
  meta.setAttribute('aria-live', 'polite');
  box.appendChild(meta);
  return box;
}
