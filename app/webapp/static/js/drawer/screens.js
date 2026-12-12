/* task-os — screenshots in a comment: what the composer stages (paste on a
 * desktop, an attach button on a phone) and the thumbnails a comment row shows.
 * The file itself is filed by the server in the task's own folder. */

'use strict';

import { icon } from '../../_vendored/icons/icons.js';
import { toast } from '../../toast.js';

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

/** Adds screenshot staging to a comment composer.
 *  @param {HTMLFormElement} composer
 *  @param {HTMLTextAreaElement} ta  the comment box that takes the paste
 *  @param {object} t                the task (its `folder_ref` decides whether a paste is taken)
 *  @param {boolean} attachButton    the phone's: a button beside Send, image paste being unreliable there
 *  @returns {{encoded: () => Promise<string[]>, count: () => number, clear: () => void, button: HTMLElement|null}}
 */
export function stageScreens(composer, ta, t, attachButton) {
  const staged = [];
  const strip = document.createElement('div');
  strip.className = 'comment-staged';
  strip.hidden = true;

  function draw() {
    strip.replaceChildren();
    strip.hidden = staged.length === 0;
    staged.forEach(function (item) {
      const cell = document.createElement('span');
      cell.className = 'comment-staged-item';
      const img = document.createElement('img');
      img.src = item.url;
      img.alt = 'Screenshot to attach';
      const drop = document.createElement('button');
      drop.type = 'button';
      drop.className = 'icon-button comment-staged-remove';
      drop.dataset.track = 'drawer.screen-unstage';
      drop.setAttribute('aria-label', 'Remove screenshot');
      drop.innerHTML = icon('x');
      drop.addEventListener('click', function () {
        URL.revokeObjectURL(item.url);
        staged.splice(staged.indexOf(item), 1);
        draw();
      });
      cell.append(img, drop);
      strip.appendChild(cell);
    });
  }

  function add(images) {
    if (!t.folder_ref) { toast(NO_FOLDER, 'error'); return; }
    const room = MAX_PER_COMMENT - staged.length;
    if (images.length > room) toast('At most ' + MAX_PER_COMMENT + ' screenshots per comment', 'error');
    images.slice(0, Math.max(room, 0)).forEach(function (file) {
      staged.push({ file: file, url: URL.createObjectURL(file) });
    });
    draw();
  }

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

  let button = null;
  if (attachButton) {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.multiple = true;
    input.hidden = true;
    input.addEventListener('change', function () {
      add(Array.from(input.files || []));
      input.value = '';
    });
    button = document.createElement('button');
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
    composer.appendChild(input);
  }
  composer.prepend(strip);

  return {
    button: button,
    count: function () { return staged.length; },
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
    const url = '/api/tasks/' + taskId + '/comments/' + c.id + '/screens/' + s.id;
    const link = document.createElement('a');
    link.className = 'comment-screen';
    link.href = url;
    link.target = '_blank';
    link.rel = 'noopener';
    link.title = s.name + ' · ' + s.width + '×' + s.height;
    const img = document.createElement('img');
    img.loading = 'lazy';
    img.alt = 'Screenshot ' + s.name;
    img.src = url;
    img.addEventListener('error', function () {
      const gone = document.createElement('span');
      gone.className = 'comment-screen comment-screen-missing';
      gone.title = s.name;
      gone.innerHTML = icon('image');
      gone.append(' Screenshot missing');
      link.replaceWith(gone);
    });
    link.appendChild(img);
    wrap.appendChild(link);
  });
  return wrap;
}
