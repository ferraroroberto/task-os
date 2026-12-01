/* task-os — Settings → Data structure: how the app's own databases are built.
 *
 * The rows and the sheet are the vendored data-structure's (GET /api/schema:
 * structure only, never a row of data). Read when Settings opens, never polled.
 */

'use strict';

import { api } from '../../api.js';
import { initDataStructure } from '../../_vendored/data-structure/data-structure.js';

/** Plain HTTP has no clipboard API: copy through a selected textarea. It sits
 *  inside the open sheet, because the page behind a modal is inert and a copy
 *  made out there takes nothing. */
function copyThroughSelection(text, host) {
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.setAttribute('aria-hidden', 'true');
  area.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;';
  const previous = document.activeElement;
  host.appendChild(area);
  try {
    area.focus();
    area.select();
    area.setSelectionRange(0, text.length);
    return document.activeElement === area && document.execCommand('copy');
  } finally {
    area.remove();
    if (previous && previous.focus) previous.focus();
  }
}

/** Rejects when nothing was copied, so the sheet says so. With no clipboard API
 *  the fallback runs before the first await, still inside the tap. */
async function copyInSheet(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return;
    } catch (err) {
      console.warn('Clipboard API refused:', err && err.message);
    }
  }
  if (!copyThroughSelection(text, document.querySelector('.data-structure-sheet'))) {
    throw new Error('the browser blocked the clipboard');
  }
}

/** Wire the group once; the returned function reads the databases again. */
export function mountDataStructure() {
  const structure = initDataStructure(document.getElementById('dataStructure'), {
    fetchJson: function (url) { return api(url); },
    copyText: copyInSheet,
  });
  return structure.refresh;
}
