/* task-os — the drawer's folder editor under More fields (Step 9). */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { mountFolderPicker, resolveFolderRef, takeExplorerFolder } from '../quickadd/folderpick.js';
import { section } from './dom.js';
import { folderChip } from './links.js';
import { inputRow, rowGroup, submitRow } from './rows.js';

/** The ref the task stores (folderpick.js folds an absolute path onto the
 *  placeholders; `undefined` means the fold failed and already said so). */
async function commitFolder(ctx, value) {
  const ref = await resolveFolderRef(value);
  if (ref === undefined) return;
  ctx.pickerOpen = false;
  await ctx.patch({ folder_ref: ref });
}

function pickButton(o) {
  const b = document.createElement('button');
  b.dataset.track = o.track;
  b.type = 'button';
  b.className = 'icon-button ' + o.className;
  b.innerHTML = icon(o.glyph);
  b.setAttribute('aria-label', o.name);
  b.title = o.name;
  return b;
}

/** The ref form: the typed ref with the folder-index search beside it and, on
 *  the PC itself, the pick from the front File Explorer window; then the row
 *  that saves. */
function folderForm(ctx, t) {
  const form = rowGroup('form', 'folder-form');
  const { row, input } = inputRow({
    glyph: 'folder', label: 'Path', name: 'Folder ref', value: t.folder_ref,
    placeholder: '{onedrive}/folder or a full path',
  });
  input.id = 'drawerFolder';
  const pick = pickButton({
    glyph: 'search', name: 'Find in folder index', track: 'drawer.folder-pick', className: 'drawer-folder-find',
  });
  pick.setAttribute('aria-expanded', String(ctx.pickerOpen));
  row.appendChild(pick);
  form.appendChild(row);
  const note = document.createElement('p');
  note.className = 'muted folder-explorer-note';
  note.hidden = true;
  if (ctx.opts.onPc && ctx.opts.onPc()) {
    const win = pickButton({
      glyph: 'folder', name: 'From Explorer window', track: 'drawer.folder-explorer', className: 'drawer-folder-explorer',
    });
    win.title = 'Use the folder open in the front File Explorer window';
    win.addEventListener('click', function () { takeExplorerFolder(input, win, note); });
    row.appendChild(win);
  }
  form.append(submitRow(form, {
    glyph: 'check', label: t.folder_ref ? 'Change folder' : 'Set folder', track: 'drawer.folder-set',
  }), note);
  form.addEventListener('submit', async function (ev) {
    ev.preventDefault();
    const v = input.value.trim();
    if (v === (t.folder_ref || '')) return;
    await commitFolder(ctx, v);
  });
  input.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape') { input.value = t.folder_ref || ''; input.blur(); }
  });
  return { form, pick };
}

// ---- folder section: the folder in force with its remove, then the ref form.
// The resolved path is NOT repeated as a third line: it is already the chip's
// own `title` (format.js), and the phone reaches it through the chip's copy
// popover.
export function folderSection(ctx, t) {
  const sec = section('folder', 'Folder', 'folder');
  const body = document.createElement('div');
  body.className = 'drawer-folder';
  const { form, pick } = folderForm(ctx, t);
  if (t.folder_ref) {
    const cur = document.createElement('div');
    cur.className = 'settings-row folder-current';
    cur.appendChild(folderChip(t, ctx));
    const remove = document.createElement('button');
    remove.dataset.track = 'drawer.folder-remove';
    remove.type = 'button';
    remove.className = 'icon-button danger';
    remove.setAttribute('aria-label', 'Remove folder link');
    remove.innerHTML = icon('trash-2');
    remove.addEventListener('click', function () { commitFolder(ctx, ''); });
    cur.appendChild(remove);
    form.prepend(cur);
  }
  body.appendChild(form);
  const picker = document.createElement('div');
  picker.className = 'folder-picker';
  picker.hidden = !ctx.pickerOpen;
  const mount = function () {
    mountFolderPicker(picker, {
      onPick: function (value) { return commitFolder(ctx, value); },
      onClose: function () { ctx.pickerOpen = false; },
    });
  };
  if (ctx.pickerOpen) mount();
  pick.addEventListener('click', function () {
    ctx.pickerOpen = !ctx.pickerOpen;
    picker.hidden = !ctx.pickerOpen;
    pick.setAttribute('aria-expanded', String(ctx.pickerOpen));
    if (ctx.pickerOpen) { mount(); picker.querySelector('input').focus(); }
  });
  body.appendChild(picker);
  sec.appendChild(body);
  return sec;
}
