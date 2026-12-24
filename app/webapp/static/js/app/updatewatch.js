/* task-os — how the page learns about builds: the readout, the restart sheet,
 * the automatic update and the reload offer. */

'use strict';

import { api, postRestart } from '../shared/api.js';
import { bindAutoUpdate } from '../../_vendored/shell/auto-update/auto-update.js';
import { initBuildWatch } from '../../_vendored/shell/build-watch/build-watch.js';
import { initRestartSheet, openRestartSheet } from '../../_vendored/shell/page-foot/restart-sheet.js';
import { initStartupUpdate } from '../../_vendored/shell/page-foot/startup-update.js';
import { bindSecuritySettings } from '../../_vendored/access/security-settings/security-settings.js';

/** The build readout, the restart sheet and the three ways the page learns a newer build exists. */
export function startUpdateWatch(app) {
  app.fetchVersion();
  initRestartSheet({ fetchJson: api, postJson: postRestart });
  // Once per start: "Update available · Pull and restart" when the checkout is behind.
  initStartupUpdate({ fetchJson: api, postJson: postRestart });
  bindAutoUpdate(document.getElementById('autoUpdateRow'), { fetchJson: api, postJson: postRestart });
  bindSecuritySettings(document.getElementById('securityPasswordRow'), {
    fetchJson: api, postJson: postRestart, restart: openRestartSheet,
  });
  // "New version available · Reload" when a deploy lands under an open page.
  initBuildWatch();
}
