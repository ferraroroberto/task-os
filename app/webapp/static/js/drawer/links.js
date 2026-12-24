/* task-os — the drawer's links: the chips the Links row shows (props.js) and
 * the link editor its + unfolds. */

'use strict';

import { api } from '../shared/api.js';
import { icon } from '../../_vendored/shell/icons/icons.js';
import { aiChip, chipFor, showFolderPick } from '../shared/format.js';
import { foldNote } from '../quickadd/folderpick.js';
import { toast } from '../ui/toast.js';
import { formButton, section } from './dom.js';

/** The folder ref as its opener chip. An unresolvable ref keeps its warning
 *  ON the chip: a placeholder this server does not know is a config fault,
 *  not a silent one. */
export function folderChip(t, ctx) {
  const pick = movedPick(ctx, t.folder_ref, t.folder_check);
  const chip = chipFor(t.folder_ref, null, { resolved: t.folder_resolved, url: t.folder_url, onTap: pick });
  if (pick) {
    markMoved(chip);
  } else if (t.folder_resolved) {
    chip.title = t.folder_resolved + ' — the path this server resolves the ref to';
  } else {
    chip.classList.add('chip-missing');
    chip.title = t.folder_ref + ' — placeholder not configured on this server; add it to config.placeholders';
    chip.insertAdjacentHTML('beforeend', icon('triangle-alert'));
  }
  return chip;
}

/** A folder link whose last name carries an extension names a file the opener
 *  opens or shows selected, so its chip wears a file glyph, not a folder's. */
const FILE_NAME_RE = /\.[A-Za-z0-9]{1,8}$/;

/** `check` is the link's "moved, pick" mark (the task's `link_checks[url]`), if any. */
export function linkChip(l, ctx, check) {
  // an email link is a .msg ref the opener opens as a file — same chip, mail glyph;
  // an ai link keeps the bot chip + open/resume popover regardless of URL shape
  if (l.kind === 'ai') return aiChip(l.url, l.label || null);
  if (l.kind === 'email') return chipFor(l.url, l.label || null, { icon: 'mail' });
  const isFile = l.kind === 'folder' && FILE_NAME_RE.test(String(l.url).split('/').pop());
  const pick = l.kind === 'folder' ? movedPick(ctx, l.url, check) : null;
  const chip = chipFor(l.url, l.label || null, Object.assign(isFile ? { icon: 'file-text' } : {}, { onTap: pick }));
  if (pick) markMoved(chip);
  return chip;
}

/** The tap of a folder chip whose folder moved and folder-explorer could not
 *  follow (`check` is the payload's `folder_check`): the pick, then the drawer
 *  re-reads the task. Null when the folder is fine or there is no drawer to re-read. */
function movedPick(ctx, ref, check) {
  if (!check || !ctx) return null;
  return function (anchor) {
    showFolderPick(anchor, check, async function (picked) {
      try {
        await api('/api/folders/pick', { method: 'POST', body: { ref: ref, folder: picked } });
        toast('Folder updated');
        await ctx.refresh();
        ctx.opts.onChanged();
      } catch (err) { toast(err.message, 'error'); }
    });
  };
}

function markMoved(chip) {
  chip.classList.add('chip-moved');
  chip.title = 'Moved or renamed — pick the new folder';
  chip.insertAdjacentHTML('beforeend', icon('triangle-alert') + '<span class="chip-moved-note">moved, pick</span>');
}

/** The two fields a link has, for the add form and a row's editor alike. */
function linkInputs() {
  const url = document.createElement('input');
  url.type = 'text';
  url.className = 'input-native link-url-input';
  url.placeholder = 'https://…  or  {onedrive}/folder';
  url.setAttribute('aria-label', 'Link URL or folder');
  const label = document.createElement('input');
  label.type = 'text';
  label.className = 'input-native link-label-input';
  label.placeholder = 'label (optional)';
  label.setAttribute('aria-label', 'Link label');
  return { url: url, label: label };
}

/** The inline editor of one link row, URL and label pre-filled. Enter, or
 *  leaving both fields, saves what changed; Escape drops both. */
function linkEditor(ctx, t, l) {
  const box = document.createElement('div');
  box.className = 'link-edit';
  const { url, label } = linkInputs();
  url.value = l.url;
  label.value = l.label || '';
  box.append(url, label);
  let done = false;   // the re-render drops the focused field, which fires focusout again
  const finish = async function (save) {
    if (done) return;
    done = true;
    ctx.editingLinkId = null;
    const body = {};
    if (save && url.value.trim() !== l.url) body.url = url.value.trim();
    if (save && label.value.trim() !== (l.label || '')) body.label = label.value.trim() || null;
    if (!Object.keys(body).length) { ctx.render(); return; }
    try {
      const saved = await api('/api/tasks/' + t.id + '/links/' + l.id, { method: 'PATCH', body: body });
      if (body.url && saved.kind === 'folder') foldNote(body.url, saved.url);
      await ctx.refresh();
      ctx.opts.onChanged();
    } catch (err) { toast(err.message, 'error'); ctx.render(); }
  };
  box.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Enter' && ev.key !== 'Escape') return;
    // stopPropagation, not just preventDefault: finish() re-renders the drawer
    // synchronously (even on a no-op Escape), which detaches the field before the
    // keydown finishes bubbling — app.js's document-level Escape handler would then
    // see a target it no longer recognizes as "a field owns this key" and close the
    // drawer on top of the cancelled edit.
    ev.preventDefault();
    ev.stopPropagation();
    finish(ev.key === 'Enter');
  });
  box.addEventListener('focusout', function (ev) {
    if (!box.contains(ev.relatedTarget)) finish(true);
  });
  requestAnimationFrame(function () { url.focus(); url.select(); });
  return box;
}

/** One link: its chip with the pencil and the trash, or — while it is being
 *  edited — its editor alone. */
function linkRow(ctx, t, l) {
  const row = document.createElement('div');
  row.className = 'link-row';
  if (ctx.editingLinkId === l.id) {
    row.appendChild(linkEditor(ctx, t, l));
    return row;
  }
  row.appendChild(linkChip(l, ctx, (t.link_checks || {})[l.url]));
  const actions = document.createElement('div');
  actions.className = 'link-actions';
  const edit = document.createElement('button');
  edit.dataset.track = 'drawer.link-edit';
  edit.type = 'button';
  edit.className = 'icon-button';   // the one icon button: unshaded, 44px via ::before
  edit.setAttribute('aria-label', 'Edit link ' + (l.label || l.url));
  edit.innerHTML = icon('pencil');
  edit.addEventListener('click', function () { ctx.editingLinkId = l.id; ctx.render(); });
  actions.appendChild(edit);
  const rm = document.createElement('button');
  rm.dataset.track = 'drawer.link-remove';
  rm.type = 'button';
  rm.className = 'icon-button danger';
  rm.setAttribute('aria-label', 'Remove link ' + (l.label || l.url));
  rm.innerHTML = icon('trash-2');
  rm.addEventListener('click', async function () {
    try {
      await api('/api/tasks/' + t.id + '/links/' + l.id, { method: 'DELETE' });
      await ctx.refresh();
      ctx.opts.onChanged();
    } catch (err) { toast(err.message, 'error'); }
  });
  actions.appendChild(rm);
  row.appendChild(actions);
  return row;
}

function linkAddForm(ctx, t) {
  const linkForm = document.createElement('form');
  linkForm.className = 'link-form';
  const { url, label } = linkInputs();
  linkForm.append(url, label, formButton(linkForm, 'button-surface', 'Add link', { track: 'drawer.link-add' }));
  linkForm.addEventListener('submit', async function (ev) {
    ev.preventDefault();
    const u = url.value.trim();
    if (!u) return;
    try {
      // no kind: the server classifies the URL (one rule)
      const saved = await api('/api/tasks/' + t.id + '/links', { method: 'POST', body: { url: u, label: label.value.trim() || null } });
      if (saved.kind === 'folder') foldNote(u, saved.url);
      await ctx.refresh();
      ctx.opts.onChanged();
    } catch (err) { toast(err.message, 'error'); }
  });
  return linkForm;
}

/** The link editor the Links row's + unfolds: each link with its edit
 *  and remove, then the add form. The row's pills only open them. */
export function linksSection(ctx, t) {
  const links = section('links', 'Edit links', 'link');
  const linkList = document.createElement('div');
  linkList.className = 'drawer-links';
  (t.links || []).forEach(function (l) { linkList.appendChild(linkRow(ctx, t, l)); });
  if (!(t.links || []).length) {
    const none = document.createElement('p');
    none.className = 'muted drawer-none';
    none.textContent = 'No links.';
    linkList.appendChild(none);
  }
  links.appendChild(linkList);
  links.appendChild(linkAddForm(ctx, t));
  return links;
}
