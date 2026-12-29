/* Number row: the text input in a `.row-control` row, checked when it is
 * committed (blur or Enter). The limits live in the markup as `data-min` and
 * `data-max`, and `inputmode` says whether decimals are allowed; a text input
 * has no min or max of its own.
 */

'use strict';

// The number typed, or null when it is not one the row accepts. A decimal
// comma counts: the phone keypad offers one in many languages.
export function parseNumber(text, { min, max, decimal }) {
  const shape = decimal ? /^\d+([.,]\d+)?$/ : /^\d+$/;
  const typed = text.trim();
  if (!shape.test(typed)) return null;
  const n = Number(typed.replace(',', '.'));
  return n >= min && n <= max ? n : null;
}

function rule(input) {
  return {
    min: Number(input.dataset.min),
    max: Number(input.dataset.max),
    decimal: input.inputMode === 'decimal',
  };
}

function setError(input, message) {
  const line = document.getElementById(input.getAttribute('aria-describedby'));
  if (message) input.setAttribute('aria-invalid', 'true');
  else input.removeAttribute('aria-invalid');
  line.textContent = message;
  line.hidden = !message;
}

// The row's value, or undefined with the reason shown under the row.
export function readNumberRow(input) {
  const { min, max, decimal } = rule(input);
  const n = parseNumber(input.value, { min, max, decimal });
  setError(input, n === null ? `Enter a ${decimal ? '' : 'whole '}number from ${min} to ${max}` : '');
  return n === null ? undefined : n;
}

export function showNumberRow(input, value) {
  input.value = String(value);
  setError(input, '');
}
