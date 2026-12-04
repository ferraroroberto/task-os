/* task-os — Settings → Period digest: one switch per section of History's digest
 * (src/settings/digest.py). A switch saves to this machine's config at once; a
 * section that is off is left out of the card, Copy for AI and Summarize, which
 * the page does by dropping what History holds (`opts.onDigestSections`).
 *
 * The group is built here, above Available features, beside the rows the
 * server's list fills it with. */

'use strict';

import { setSwitch, switchEl } from '../../_vendored/switch/switch.js';
import { api } from '../../api.js';
import { toast } from '../../toast.js';

function el(tag, cls, text) {
  const n = document.createElement(tag);
  n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

/** One section's row: its name, one hint line, the switch trailing; a tap
 *  anywhere on the row toggles it. */
function rowEl(s, onToggle) {
  const row = el('label', 'settings-row settings-digest-section');
  row.dataset.sectionKey = s.key;
  const text = el('span', 'settings-row-text');
  text.append(el('span', 'settings-row-label', s.label), el('span', 'settings-row-hint', s.summary));
  const sw = switchEl(s.enabled, { label: s.label, onToggle: onToggle });
  // dynamic-id-exempt: the id is the section key, a fixed set (src/settings/digest.py)
  sw.dataset.track = 'settings.digest-' + s.key;
  row.append(text, sw);
  return row;
}

/** Build the group above Available features and load the state.
 *  Returns `{refresh}` for the bootstrap to call when Settings opens. */
export function mountDigestSections(ctx) {
  const anchor = document.getElementById('settingsGroupFeatures');
  const heading = el('h3', 'settings-group-label', 'Period digest');
  heading.id = 'settingsGroupDigest';
  const list = el('section', 'card settings-group');
  list.setAttribute('aria-labelledby', heading.id);
  list.dataset.surface = 'settings.digest';
  const note = el('p', 'settings-footnote settings-digest-note');
  note.setAttribute('role', 'status');
  anchor.before(heading, list, note);

  let busy = false;

  function paint(sections) {
    list.replaceChildren.apply(list, sections.map(function (s) {
      return rowEl(s, function (next) { toggle(s, next); });
    }));
  }

  async function toggle(s, next) {
    if (busy) return;
    busy = true;
    note.textContent = '';
    const row = list.querySelector('[data-section-key="' + s.key + '"]');
    try {
      paint((await api('/api/digest/sections/' + s.key, { method: 'PUT', body: { enabled: next } })).sections);
      // The rows were redrawn: keep the keyboard where it was.
      const again = list.querySelector('[data-section-key="' + s.key + '"] .toggle');
      if (again) again.focus({ preventScroll: true });
      note.textContent = s.label + (next ? ' is in the digest.' : ' is left out of the digest.');
      ctx.opts.onDigestSections();
    } catch (err) {
      setSwitch(row.querySelector('.toggle'), s.enabled);
      note.textContent = err.message || 'Could not save the switch';
      toast(err.message || 'Could not save the switch', 'error');
    }
    busy = false;
  }

  async function refresh() {
    try {
      paint((await api('/api/digest/sections')).sections);
    } catch (err) {
      list.replaceChildren();
      note.textContent = 'Digest sections unknown — ' + (err.message || 'unreachable');
    }
  }

  refresh();
  return { refresh: refresh };
}
