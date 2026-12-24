/* task-os — Settings → Data structure: how the app's own databases are built.
 *
 * The rows and the sheet are the vendored data-structure's (GET /api/schema:
 * structure only, never a row of data). Read when Settings opens, never polled.
 */

'use strict';

import { api } from '../shared/api.js';
import { writeClipboard } from '../shared/format.js';
import { initDataStructure } from '../../_vendored/data/data-structure/data-structure.js';

/** The sheet is a modal, so a copy without the clipboard API is made inside it. */
function copyInSheet(text) {
  return writeClipboard(text, document.querySelector('.data-structure-sheet'));
}

/** Wire the group once; the returned function reads the databases again. */
export function mountDataStructure() {
  const structure = initDataStructure(document.getElementById('dataStructure'), {
    fetchJson: function (url) { return api(url); },
    copyText: copyInSheet,
  });
  return structure.refresh;
}
