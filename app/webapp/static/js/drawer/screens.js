/* task-os — screenshots in a comment: what the composer and the inline editor
 * stage (paste on a desktop, an attach button on a phone; the editor also drops
 * saved ones) and the thumbnails a comment row shows. The file itself is filed
 * by the server in the task's own folder. */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { toast } from '../ui/toast.js';
import { safeUrl } from '../../_vendored/data/safe-link/safe-link.js';

/** Mirrors the server's per-comment cap (src/tasks/attachments.py). */
const MAX_PER_COMMENT = 8;

/** The server's refusal, said before anything is staged. */
export const NO_FOLDER = 'Set a folder on this task first';

function dataUrl(file) {
  return new Promise(function (resolve, reject) {
    const r = new FileReader();
    r.onload = function () { resolve(String(r.result)); };
    r.onerror = function () { reject(r.error || new Error('Could not read the image')); };
    r.readAsDataURL(file);
  });
}

/** A removed row's id can be handed to a later screenshot, so the URL carries
 *  the file's time and size too: the browser never shows the old picture for it. */
function screenUrl(taskId, commentId, s) {
  return '/api/tasks/' + taskId + '/comments/' + commentId + '/screens/' + s.id +
    '?v=' + encodeURIComponent(s.created_at + '-' + s.size);
}

/** What stands in for a screenshot whose file cannot be found. */
function missingTile(name, label) {
  const gone = document.createElement('span');
  gone.className = 'comment-screen comment-screen-missing';
  gone.title = name;
  gone.innerHTML = icon('image');
  gone.append(' ' + label);
  return gone;
}

/** One thumbnail of the staging strip, with its own remove. `isSaved` tells a
 *  screenshot the comment already holds from one only staged. */
function stagedCell(url, alt, label, isSaved, onRemove) {
  const cell = document.createElement('span');
  cell.className = 'comment-staged-item';
  const img = document.createElement('img');
  img.src = url;
  img.alt = alt;
  img.addEventListener('error', function () { img.replaceWith(missingTile(alt, 'Missing')); });
  const drop = document.createElement('button');
  drop.type = 'button';
  drop.className = 'icon-button comment-staged-remove';
  if (isSaved) drop.dataset.track = 'drawer.screen-remove';
  else drop.dataset.track = 'drawer.screen-unstage';
  drop.setAttribute('aria-label', label);
  drop.innerHTML = icon('x');
  drop.addEventListener('click', onRemove);
  cell.append(img, drop);
  return cell;
}

/** Hands the images of a paste into the comment box to `add`; a text paste is left alone. */
function takePastedImages(ta, add) {
  ta.addEventListener('paste', function (ev) {
    const items = ev.clipboardData ? Array.from(ev.clipboardData.items) : [];
    const images = items
      .filter(function (it) { return it.kind === 'file' && it.type.startsWith('image/'); })
      .map(function (it) { return it.getAsFile(); })
      .filter(Boolean);
    if (!images.length) return;
    ev.preventDefault();
    add(images);
  });
}

/** The phone's attach button and the hidden file input it opens. */
function attachPicker(t, add) {
  const input = document.createElement('input');
  input.type = 'file';
  input.accept = 'image/*';
  input.multiple = true;
  input.hidden = true;
  input.addEventListener('change', function () {
    add(Array.from(input.files || []));
    input.value = '';
  });
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'icon-button comment-attach';
  button.dataset.track = 'drawer.screen-attach';
  button.setAttribute('aria-label', 'Attach a screenshot');
  button.title = 'Attach a screenshot';
  button.innerHTML = icon('image');
  button.addEventListener('click', function () {
    if (!t.folder_ref) { toast(NO_FOLDER, 'error'); return; }
    input.click();
  });
  return { input: input, button: button };
}

/** Adds screenshot staging to a comment composer, or to the inline editor.
 *  Nothing reaches the server or the disk until the caller sends it.
 *  @param {HTMLElement} composer
 *  @param {HTMLTextAreaElement} ta  the comment box that takes the paste
 *  @param {object} t                the task (its `folder_ref` decides whether a paste is taken)
 *  @param {object} opts
 *  @param {boolean} opts.attachButton  the phone's: an attach button, image paste being unreliable there
 *  @param {object} [opts.comment]      the editor's: the comment whose saved screenshots can be removed.
 *         Its attach button sits among the thumbnails, the field's row already holding Save and Cancel.
 *  @returns {{encoded: () => Promise<string[]>, count: () => number, kept: () => number,
 *             removed: () => number[], clear: () => void, button: HTMLElement|null}}
 */
export function stageScreens(composer, ta, t, opts) {
  const comment = opts.comment || null;
  const saved = comment ? (comment.screens || []).slice() : [];
  const removed = [];
  const staged = [];
  let button = null;
  const strip = document.createElement('div');
  strip.className = 'comment-staged';

  /** The clicked × is gone after the redraw: the desktop's focus goes back to
   *  the field, so Escape still belongs to the editor. A phone would only raise
   *  its keyboard. */
  function redraw() {
    draw();
    if (!opts.attachButton) ta.focus();
  }

  function draw() {
    strip.replaceChildren();
    saved.forEach(function (s) {
      strip.appendChild(stagedCell(screenUrl(t.id, comment.id, s), 'Screenshot ' + s.name,
        'Remove screenshot ' + s.name, true, function () {
          saved.splice(saved.indexOf(s), 1);
          removed.push(s.id);
          redraw();
        }));
    });
    staged.forEach(function (item) {
      strip.appendChild(stagedCell(item.url, 'Screenshot to attach', 'Remove screenshot', false, function () {
        URL.revokeObjectURL(item.url);
        staged.splice(staged.indexOf(item), 1);
        redraw();
      }));
    });
    if (comment && button) strip.appendChild(button);
    strip.hidden = !strip.childElementCount;
  }

  function add(images) {
    if (!t.folder_ref) { toast(NO_FOLDER, 'error'); return; }
    const room = MAX_PER_COMMENT - saved.length - staged.length;
    if (images.length > room) toast('At most ' + MAX_PER_COMMENT + ' screenshots per comment', 'error');
    images.slice(0, Math.max(room, 0)).forEach(function (file) {
      staged.push({ file: file, url: URL.createObjectURL(file) });
    });
    draw();
  }

  takePastedImages(ta, add);

  if (opts.attachButton) {
    const picker = attachPicker(t, add);
    button = picker.button;
    composer.appendChild(picker.input);
  }
  composer.prepend(strip);
  draw();

  return {
    button: comment ? null : button,
    count: function () { return staged.length; },
    kept: function () { return saved.length; },
    removed: function () { return removed.slice(); },
    encoded: function () { return Promise.all(staged.map(function (s) { return dataUrl(s.file); })); },
    clear: function () {
      staged.forEach(function (s) { URL.revokeObjectURL(s.url); });
      staged.length = 0;
      draw();
    },
  };
}

/** The thumbnails under one comment. A tap or click opens the full image; a
 *  file the server cannot find draws a "missing" tile instead, so the comment
 *  still renders. Images are only requested here — a list never draws them.
 *  @returns {HTMLElement|null} */
export function screenThumbs(taskId, c) {
  const screens = c.screens || [];
  if (!screens.length) return null;
  const wrap = document.createElement('div');
  wrap.className = 'comment-screens';
  screens.forEach(function (s) {
    const url = screenUrl(taskId, c.id, s);
    const link = document.createElement('a');
    link.className = 'comment-screen';
    link.href = safeUrl(url);
    link.target = '_blank';
    link.rel = 'noopener';
    link.title = s.name + ' · ' + s.width + '×' + s.height;
    const img = document.createElement('img');
    img.loading = 'lazy';
    img.alt = 'Screenshot ' + s.name;
    img.src = url;
    img.addEventListener('error', function () { link.replaceWith(missingTile(s.name, 'Screenshot missing')); });
    link.appendChild(img);
    wrap.appendChild(link);
  });
  return wrap;
}
