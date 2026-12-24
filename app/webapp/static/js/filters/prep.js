/* task-os — the strip's Prep button. A list filtered to exactly one label is
 * that label's view: beside the filter button it offers the label's prep
 * board (#prep/<id>, js/app/prep.js). Today, the Planner and the journal
 * carry it; Search does not. */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';

export function prepButton() {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'button-surface strip-square has-label filter-prep';
  button.dataset.track = 'filters.prep';
  button.dataset.surface = 'strip.prep';
  button.hidden = true;
  button.title = 'Prep board for this label';
  button.setAttribute('aria-label', 'Prep board for this label');
  button.innerHTML = icon('layout-grid') + '<span class="strip-label">Prep</span>';
  button.addEventListener('click', function () { location.hash = '#prep/' + button.dataset.label; });
  return button;
}

/** Shown only while the filter holds one label id (not *No label*). */
export function paintPrepButton(button, filters) {
  const one = filters.labels && filters.labels.length === 1 ? String(filters.labels[0]) : '';
  button.hidden = !/^\d+$/.test(one);
  button.dataset.label = one;
}
