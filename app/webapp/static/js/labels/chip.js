/* task-os — how one label is drawn (#1020): the neutral chip with a colour
 * dot before the name. The dot is the only colour: saturated colour on a
 * whole chip is kept for state (design.md), and a dot is a non-text mark that
 * only needs 3:1 against the chip in each theme (styles/labels.css). */

'use strict';

/** The colour dot alone (the filter ticks, the picker, the Settings list). */
export function labelDot(label) {
  const dot = document.createElement('span');
  dot.className = 'label-dot';
  dot.dataset.colour = label.colour;
  dot.setAttribute('aria-hidden', 'true');
  return dot;
}

/** The chip: dot + name, the name ellipsizing before the chip crowds the line. */
export function labelChip(label, extraClass) {
  const chip = document.createElement('span');
  chip.className = 'chip label-chip' + (extraClass ? ' ' + extraClass : '');
  chip.title = label.name;
  chip.appendChild(labelDot(label));
  const name = document.createElement('span');
  name.className = 'chip-label';
  name.textContent = label.name;
  chip.appendChild(name);
  return chip;
}
