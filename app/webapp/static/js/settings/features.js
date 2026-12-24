/* task-os — Settings → Available features: one row per coarse feature block
 * (src/features.py), each with the vendored switch. A switch applies on the
 * spot: the server saves it to this machine's config and starts or stops the
 * block's background work, and the page hides or restores the block's UI with
 * no reload. A block whose dependency is missing here says so on its row.
 *
 * The group is built here, beside the rows the server's feature list fills it
 * with; the rows of the blocks that are off are hidden from the other Settings
 * groups by tagging them `data-feature` (the same attribute that hides the tab). */

'use strict';

import { setSwitch, switchEl } from '../../_vendored/controls/switch/switch.js';
import { api } from '../shared/api.js';
import { toast } from '../ui/toast.js';
import { featureOn, setFeaturesOff } from '../shared/features.js';

//: The Settings rows each block owns, by their `data-settings-sheet` key.
const SHEET_OWNER = {
  issues: 'issues', calendar: 'calendar', capture: 'email', archive: 'email',
  voice: 'ai', ai: 'ai', mirror: 'mirror', timecats: 'time',
};

/** Tag every Settings row whose block can be switched off, so CSS hides it with the block. */
function tagOwnedRows(pane) {
  Object.keys(SHEET_OWNER).forEach(function (sheet) {
    const row = pane.querySelector('[data-settings-sheet="' + sheet + '"]');
    if (row) row.dataset.feature = SHEET_OWNER[sheet];
  });
}

/** Hide a group, and its label above it, while every one of its rows belongs to a block that
 *  is off; `data-empty` is what the CSS keys on, so a switch coming back restores both. */
function syncEmptyGroups(pane) {
  pane.querySelectorAll('.settings-group').forEach(function (group) {
    const rows = Array.from(group.querySelectorAll('.settings-row'));
    const empty = rows.length > 0 && rows.every(function (row) {
      return row.dataset.feature && !featureOn(row.dataset.feature);
    });
    const label = group.previousElementSibling;
    [group, label && label.classList.contains('settings-group-label') ? label : null].forEach(function (el) {
      if (!el) return;
      if (empty) el.dataset.empty = '';
      else delete el.dataset.empty;
    });
  });
}

/** One block's row (the settings-group switch row): its name, one hint line
 *  under it, the switch trailing; a tap anywhere on the row toggles it. */
function rowEl(f, onToggle) {
  const row = document.createElement('label');
  row.className = 'settings-row settings-feature';
  row.dataset.featureKey = f.key;
  const text = document.createElement('span');
  text.className = 'settings-row-text';
  const title = document.createElement('span');
  title.className = 'settings-row-label';
  title.textContent = f.label;
  // One hint line: what the block covers, then its state when that is not the plain "on".
  const meta = document.createElement('span');
  meta.className = 'settings-row-hint';
  const summary = document.createElement('span');
  summary.className = 'settings-feature-summary';
  summary.textContent = f.summary;
  meta.append(summary);
  const state = document.createElement('span');
  state.className = 'settings-feature-state';
  meta.append(state);
  text.append(title, meta);
  const sw = switchEl(f.enabled, { label: f.label, onToggle: onToggle });
  // dynamic-id-exempt: the id is the block key, a fixed set of eight
  sw.dataset.track = 'settings.feature-' + f.key;
  row.append(text, sw);
  return row;
}

/** The state on a row's one meta line: off closes it after the summary; on but unavailable
 *  here, or with a status that could not be read, replaces the summary with the reason, the
 *  part to act on (the summary stays in the tooltip); a block that is simply on says nothing
 *  more, the switch already shows it. */
function paintState(row, f) {
  const state = row.querySelector('.settings-feature-state');
  const meta = state.parentElement;
  meta.title = '';
  delete row.dataset.state;
  if (!f.enabled) {
    state.textContent = 'Off on this machine';
    delete state.dataset.tone;
  } else if (f.available && f.detail) {
    // An opt-in block that is on: the last outcome, never a bare "on".
    state.textContent = f.detail;
    if (f.attention) state.dataset.tone = 'attention';
    else delete state.dataset.tone;
    if (f.attention) row.dataset.state = 'error';
  } else if (!f.available) {
    state.textContent = (f.unknown ? 'On, status unknown: ' : 'On, unavailable here: ') + f.reason;
    state.dataset.tone = 'attention';
    row.dataset.state = 'error';
    meta.title = f.summary + ' ' + state.textContent;
  } else {
    state.textContent = '';
    delete state.dataset.tone;
  }
  setSwitch(row.querySelector('.toggle'), f.enabled);
}

/** Build the group before "This install", tag the owned rows, load the state.
 *  Returns `{refresh}` for the bootstrap to call when Settings opens. */
export function mountFeatures(ctx) {
  const anchor = document.getElementById('settingsGroupInstall');
  const heading = document.createElement('h3');
  heading.className = 'settings-group-label';
  heading.id = 'settingsGroupFeatures';
  heading.textContent = 'Available features';
  const list = document.createElement('section');
  list.className = 'card settings-group';
  list.setAttribute('aria-labelledby', heading.id);
  const note = document.createElement('p');
  note.className = 'settings-footnote settings-features-note';
  note.setAttribute('role', 'status');
  anchor.before(heading, list, note);
  tagOwnedRows(ctx.els.pane);
  syncEmptyGroups(ctx.els.pane);

  let busy = false;
  let pollsLeft = 0;
  let current = [];

  // Each row is built once and only its switch and state line updated after: Settings re-reads
  // the list on every open, and a rebuilt row would vanish under a tap or the keyboard. A row
  // is added or dropped only when the server's list itself changes.
  function paint(features) {
    current = features;
    const keys = features.map(function (f) { return f.key; });
    Array.from(list.children).forEach(function (row) {
      if (keys.indexOf(row.dataset.featureKey) < 0) row.remove();
    });
    features.forEach(function (f, i) {
      let row = list.querySelector('[data-feature-key="' + f.key + '"]');
      // The switch acts on the latest read of its block, never the one the row was built from.
      if (!row) row = rowEl(f, function (next) { toggle(latest(f.key), next); });
      if (list.children[i] !== row) list.insertBefore(row, list.children[i] || null);
      paintState(row, f);
    });
    // The page attribute names the blocks whose screens hide; an opt-in block owns none.
    setFeaturesOff(features.filter(function (f) { return !f.enabled && !f.opt_in; }).map(function (f) { return f.key; }));
    // A first publish still in flight is read again a few times, then left as it says.
    if (pollsLeft > 0 && features.some(function (f) { return f.pending; })) {
      pollsLeft -= 1;
      setTimeout(refresh, 1500);
    }
    syncEmptyGroups(ctx.els.pane);
    ctx.sharedFolder.setOn(features.some(function (f) { return f.key === 'team_sync' && f.enabled; }));
  }

  function latest(key) {
    return current.find(function (f) { return f.key === key; });
  }

  async function toggle(f, next) {
    if (busy) return;
    busy = true;
    pollsLeft = 6;
    note.textContent = '';
    try {
      const res = await api('/api/features/' + f.key, { method: 'PUT', body: { enabled: next } });
      paint(res.features);
      note.textContent = f.label + (next ? ' is on.' : f.opt_in
        ? ' is off: what is already shared is left as it is.'
        : ' is off: its screens are hidden and its background work has stopped.');
      ctx.opts.onFeatures(f.key, next);
    } catch (err) {
      note.textContent = err.message || 'Could not save the switch';
      toast(err.message || 'Could not save the switch', 'error');
    }
    busy = false;
  }

  async function refresh() {
    try {
      paint((await api('/api/features')).features);
    } catch (err) {
      list.replaceChildren();
      note.textContent = 'Features unknown — ' + (err.message || 'unreachable');
    }
  }

  refresh();
  return { refresh: refresh, current: function () { return current; } };
}
