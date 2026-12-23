/* task-os — Settings → Conversations: where a task's Claude Code conversation
 * resumes first (App Launcher · App Launcher Lite · CLI on this PC) and the
 * launcher's address. Picking the CLI saves at once; a launcher saves with its
 * address on Save or Enter. The server checks a launcher on its port of this PC before it
 * saves (`PUT /api/conversations/settings`), so a wrong address is refused with
 * its reason on the sheet's status line and nothing changes. The link menus read the saved choice
 * from js/conversations/resume.js, which this module loads when the app boots. */

'use strict';

import { api } from '../shared/api.js';
import {
  CLI, activeLauncher, conversationSettings, launcherBase, launcherFor,
  loadConversationSettings, setConversationSettings,
} from '../conversations/resume.js';

function targetLabel(s) {
  const lnch = launcherFor(s.resume_in);
  return lnch ? lnch.label : 'CLI on this PC';
}

/** Wire the sheet and load the setting; the row's value follows every save. */
export function mountConversations() {
  const select = document.getElementById('conversationsResumeIn');
  const field = document.getElementById('conversationsAddressField');
  const input = document.getElementById('conversationsAddress');
  const hint = document.getElementById('conversationsAddressHint');
  const saveBtn = document.getElementById('conversationsSave');
  const status = document.getElementById('conversationsStatus');
  const meta = document.getElementById('conversationsMeta');
  let busy = false;

  /** The address field for the picked target: hidden for the CLI, its
   *  placeholder the launcher's default on this page's host. */
  function paintAddress() {
    const draft = { resume_in: select.value, launcher_url: '', launchers: conversationSettings().launchers };
    const isLauncher = !!launcherFor(select.value);
    field.hidden = !isLauncher;
    saveBtn.hidden = !isLauncher;
    hint.hidden = !isLauncher;
    if (!isLauncher) return;
    input.placeholder = launcherBase(draft);
    hint.textContent = 'Blank opens ' + activeLauncher(draft).label + ' at ' + launcherBase(draft)
      + '. Type another port, or a whole address such as https://<your-host>:' + activeLauncher(draft).port + '.';
  }

  function paint(s) {
    if (!select.options.length) {
      (s.launchers || []).concat([{ id: CLI, label: 'CLI on this PC' }]).forEach(function (l) {
        const o = document.createElement('option');
        o.value = l.id;
        o.textContent = l.label;
        select.appendChild(o);
      });
    }
    select.value = s.resume_in;
    input.value = s.launcher_url || '';
    meta.textContent = targetLabel(s);
    paintAddress();
  }

  async function save() {
    if (busy) return;
    busy = true;
    saveBtn.disabled = true;
    status.textContent = launcherFor(select.value) ? 'Checking the launcher…' : '';
    delete status.dataset.tone;
    try {
      const s = await api('/api/conversations/settings', {
        method: 'PUT', body: { resume_in: select.value, launcher_url: input.value.trim() },
      });
      setConversationSettings(s);
      paint(s);
      status.textContent = launcherFor(s.resume_in)
        ? targetLabel(s) + ' answers. Conversations open at ' + launcherBase(s) + '.'
        : 'Conversations resume in a terminal on this PC.';
    } catch (err) {
      status.dataset.tone = 'danger';
      status.textContent = err.message || 'Could not save';
      // Nothing changed: the target goes back to the saved one, the typed address stays to fix.
      select.value = conversationSettings().resume_in;
      paintAddress();
    }
    saveBtn.disabled = false;
    busy = false;
  }

  // The CLI saves at once; a launcher waits for Save, which checks its address.
  select.addEventListener('change', function () {
    paintAddress();
    delete status.dataset.tone;
    if (launcherFor(select.value)) status.textContent = 'Save to check ' + launcherFor(select.value).label + ' and use it.';
    else save();
  });
  saveBtn.addEventListener('click', save);
  input.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter') { ev.preventDefault(); save(); }
  });

  loadConversationSettings().then(paint);
}
