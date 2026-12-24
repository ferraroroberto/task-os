/* task-os — the ONE folder-index picker, shared by the drawer's Folder section
 * and the quick-add dialog.
 *
 * Two pieces, so a caller only takes what it needs:
 *
 *   resolveFolderRef(value)   an empty string / a `{placeholder}/…` ref / an
 *                             absolute path → the ref a task stores. Absolute
 *                             paths fold onto the placeholders through
 *                             POST /api/resolve — never resolved client-side;
 *                             a body, not `?ref=`, because URL-cleaning
 *                             extensions strip that parameter name off every
 *                             http(s) URL.
 *   mountFolderPicker(host, opts)   the search box + hit list + keyboard
 *                             (↑↓ move · Enter takes the active hit · Escape
 *                             closes) over GET /api/folders/search, hits below
 *                             the exact ones under their tier's label. Mounts
 *                             once per host; `opts.onPick(ref)` does the
 *                             attaching, `opts.onClose()` lets the caller keep
 *                             its own open/closed flag in step.
 *
 *   foldNote(typed, stored)   tells the person what a pasted path was stored
 *                             as, and when it still opens on one PC only.
 *
 *   takeExplorerFolder(input, button, note?)   the front File Explorer
 *                             window's folder into a folder field (the PC only).
 *
 * The first two were the drawer's private code until the quick-add dialog needed the
 * same picker — one copy, not two, so the index search behaves identically
 * wherever a folder is attached.
 */

'use strict';

import { api } from '../shared/api.js';
import { icon } from '../../_vendored/shell/icons/icons.js';
import { tierHeading, tierOf } from '../search/tiers.js';
import { toast } from '../ui/toast.js';

const SEARCH_DEBOUNCE_MS = 220;

/**
 * @param {string} value  '' · a `{placeholder}/…` ref · an absolute path
 * @returns {Promise<string|null>}  the ref to store (`null` for empty), or
 *          `undefined` when the fold failed (the reason is already toasted)
 */
export async function resolveFolderRef(value) {
  if (!value) return null;
  if (/^\{/.test(value)) return value;
  try {
    const r = await api('/api/resolve', { method: 'POST', body: { ref: value } });
    foldNote(value, r.ref);
    return r.ref;
  } catch (err) {
    toast(err.message || 'Could not resolve the path', 'error');
    return undefined;
  }
}

/** After the server folded a pasted path: say what was stored, and when no
 *  placeholder covers it, that it opens only where that exact path exists —
 *  never a silent one-PC ref.
 *  @param {string} typed   what the person entered
 *  @param {string} stored  the ref the server keeps */
export function foldNote(typed, stored) {
  if (/^[A-Za-z]:[\\/]/.test(stored) && !/\{/.test(stored)) {
    toast('Stored as ' + stored + ' — it opens only on a PC where that exact path exists. '
      + 'A placeholder for it in config.placeholders and the opener.env line of the same name make it open on every PC.', 'info');
  } else if (stored !== typed) {
    toast('Stored as ' + stored, 'info');
  }
}

/** Fill `input` with the folder of the front File Explorer window, for the
 *  person to read and save; it never saves on its own. `note`, when the caller
 *  has one (the drawer's input is narrow), shows the path in full. A failure
 *  says which it was (the server's own message) and leaves the input as it was.
 *  @param {HTMLInputElement} input
 *  @param {HTMLButtonElement} button  disabled while the request is out
 *  @param {HTMLElement} [note] */
export async function takeExplorerFolder(input, button, note) {
  button.disabled = true;
  try {
    const r = await api('/api/folders/explorer-window', { method: 'POST' });
    input.value = r.path;
    input.title = r.path;
    if (note) {
      note.textContent = 'From the Explorer window, not saved yet: ' + r.path;
      note.hidden = false;
    }
    input.focus();
    input.select();
  } catch (err) {
    toast(err.message || 'Could not read the File Explorer window', 'error');
  } finally {
    button.disabled = false;
  }
}

/**
 * Mount the folder-index search into `host` (idempotent — a second call on the
 * same host is a no-op, so a caller can toggle its visibility freely).
 * @param {HTMLElement} host
 * @param {{onPick: (ref: string) => void, onClose?: () => void}} opts
 */
export function mountFolderPicker(host, opts) {
  if (host.dataset.mounted) return;
  host.dataset.mounted = '1';
  host.dataset.surface = 'folder.picker';
  const q = document.createElement('input');
  q.type = 'search';
  q.className = 'input-native folder-picker-q';
  q.placeholder = 'Search folders… (Enter attaches the first hit)';
  q.setAttribute('aria-label', 'Search the folder index');
  const list = document.createElement('ul');
  list.className = 'folder-picker-list';
  list.setAttribute('role', 'listbox');
  const note = document.createElement('p');
  note.className = 'muted folder-picker-note';
  note.textContent = 'Type to search folders.';
  host.append(q, list, note);
  let timer = null;
  let items = [];
  let active = -1;

  function paint() {
    list.innerHTML = '';
    let tier = 0;
    items.forEach(function (it, i) {
      if (tierOf(it.match_kind) > tier) { tier = tierOf(it.match_kind); list.appendChild(tierHeading(tier)); }
      const li = document.createElement('li');
      li.dataset.track = 'folder-picker.item';
      li.setAttribute('role', 'option');
      li.className = 'folder-picker-item' + (i === active ? ' is-active' : '');
      li.dataset.ref = it.ref;
      li.title = it.path;
      const b = document.createElement('button');
      b.dataset.track = 'folder-picker.pick';
      b.type = 'button';
      b.className = 'folder-picker-btn';
      b.innerHTML = icon('folder');
      const name = document.createElement('span');
      name.className = 'folder-picker-name';
      name.textContent = it.name;
      const ref = document.createElement('span');
      ref.className = 'folder-picker-ref';
      ref.textContent = it.ref;
      b.append(name, ref);
      b.addEventListener('click', function () { opts.onPick(it.ref); });
      li.appendChild(b);
      list.appendChild(li);
    });
  }

  async function search() {
    const text = q.value.trim();
    if (!text) { items = []; active = -1; paint(); note.textContent = 'Type to search folders.'; return; }
    try {
      const r = await api('/api/folders/search?q=' + encodeURIComponent(text) + '&limit=15');
      items = r.items || [];
      // a closest hit is a guess nothing matched: Enter must not attach it unpicked
      const guess = items.length > 0 && items[0].match_kind === 'closest';
      active = items.length && !guess ? 0 : -1;
      paint();
      note.textContent = !items.length ? 'No folder matches.'
        : guess ? 'Nothing matched. Press the down arrow, then Enter, to attach a closest folder.' : r.count + ' hit(s)';
    } catch (err) {
      items = []; active = -1; paint();
      // folder-explorer's own state (down, still indexing, not set up) is the answer, not "No folder matches".
      note.textContent = err.code === 'feature_off' ? err.message : err.code === 'folders_unavailable'
        ? 'Folder search unavailable — ' + err.message
        : ('Search failed: ' + err.message);
    }
  }

  q.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(search, SEARCH_DEBOUNCE_MS); });
  q.addEventListener('keydown', function (ev) {
    if (ev.key === 'ArrowDown' && items.length) { ev.preventDefault(); active = (active + 1) % items.length; paint(); }
    else if (ev.key === 'ArrowUp' && items.length) { ev.preventDefault(); active = (active <= 0 ? items.length : active) - 1; paint(); }
    else if (ev.key === 'Enter') { ev.preventDefault(); if (active >= 0 && items[active]) opts.onPick(items[active].ref); }
    else if (ev.key === 'Escape') { host.hidden = true; if (opts.onClose) opts.onClose(); }
  });
}
