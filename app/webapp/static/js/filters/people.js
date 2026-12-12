/* task-os — the filter sheet's Person dropdown (the contact on a task, not the
 * owner). A long list is searched the way the owners sheet searches members
 * (`searchOwners`): the recently picked while the box is empty, the name
 * matches once something is typed, the picked left out since they are chips.
 */

'use strict';

import { LONG_LIST, multiPick } from './multipick.js';
import { bumpRecentOwner, searchOwners, storedRecentOwners } from './owners.js';

/** The device's recently picked contacts, newest first. */
export const RECENT_PEOPLE_KEY = 'task-os.recent-people';

/** The remembered picks; reading `localStorage` itself throws in private mode. */
function recentPeople() {
  try { return storedRecentOwners(window.localStorage, RECENT_PEOPLE_KEY); } catch (_) { return []; }
}

function remember(ids) {
  try { window.localStorage.setItem(RECENT_PEOPLE_KEY, JSON.stringify(ids)); } catch (_) { /* this session only */ }
}

function asOption(m) { return { value: m.id, label: m.name }; }

/**
 * @param {Array<{id: number|string, name: string}>} people
 * @param {string[]} selected  the picked person ids
 * @param {(next: string[]) => void} onChange
 * @returns {HTMLElement}
 */
export function personPick(people, selected, onChange) {
  const roster = people.map(function (p) { return { id: String(p.id), name: p.name }; });
  let recent = recentPeople();
  const search = {
    noun: 'people',
    recentLabel: 'Recent',
    excludesPicked: true,
    match: function (query, picked) { return searchOwners(roster, picked, recent, query).map(asOption); },
    empty: function (query) {
      if (!query) return 'Type a name to find people';
      return searchOwners(roster, [], [], query).length ? 'Everyone who matches is picked' : 'No one matches';
    },
  };
  return multiPick({
    name: 'person',
    label: 'Person',
    resting: 'Anyone',
    options: roster.map(asOption),
    selected: selected,
    unknown: function (id) { return 'person #' + id; },
    search: roster.length > LONG_LIST ? search : null,
    onChange: function (next, added) {
      if (added) {
        recent = bumpRecentOwner(recent, added);
        remember(recent);
      }
      onChange(next);
    },
  });
}
