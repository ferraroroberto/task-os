/* task-os — the person row under a pane's strip.
 *
 *   [Mine] [Person] [Person] … [+N more] [Everyone]
 *
 * Whose tasks a Today or Board list shows, as the vendored segmented control
 * (`_vendored/controls/segmented/`) the scope switch beside it also is: Mine first, the
 * other members between, Everyone last, the raised segment the state. A tap
 * picks that one person. At most five segments fit, so an install with more
 * members keeps the picked and the recently picked ones in the row and puts the
 * rest behind "+N more", a sheet with a name search where several people can be
 * picked; "+N more" is the raised segment while the pick is several people. The
 * state is the shared filter's (`owners` + `whose`, filters.js); this file only
 * draws it and reports taps.
 *
 * Built once per host and updated in place: the row only rebuilds when the set
 * of segments changes, and the focus stays on the segment the user just pressed.
 */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { modalCard, onceClosed } from '../ui/modal.js';
import { pickedOwners, searchOwners, visibleOwners } from '../filters/filters.js';

const MORE = 'more';
const EVERYONE = 'everyone';

/** One segment; the full name rides on `title` for a label the segment clips. */
function segment(kind, id, label, track) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'segmented-item';
  b.dataset.owner = id;
  b.dataset.kind = kind;
  // dynamic-id-exempt: track is one of four fixed ids (owners.mine, .person, .more, .everyone), never a member id
  b.dataset.track = track;
  b.setAttribute('aria-pressed', 'false');
  b.title = label;
  const text = document.createElement('span');
  text.className = 'segmented-label';
  text.textContent = label;
  b.appendChild(text);
  return b;
}

/**
 * Mount the person row into `host`.
 * @param {HTMLElement} host
 * @param {{onPick: (id: string) => void, onEveryone: () => void,
 *          onOpenMore: () => void}} on
 * @returns {{render: (f: object, ctx: {members: Array, viewer: string|null, recent: string[]}) => void,
 *            ordered: () => Array}}
 */
export function mountOwners(host, on) {
  const group = document.createElement('div');
  group.className = 'segmented owner-switch';
  group.setAttribute('role', 'group');
  group.setAttribute('aria-label', 'Whose tasks');
  group.dataset.surface = 'strip.person-row';
  host.replaceChildren(group);
  let drawnKey = '';
  let ordered = [];

  group.addEventListener('click', function (ev) {
    const b = ev.target.closest('.segmented-item');
    if (!b) return;
    if (b.dataset.kind === MORE) on.onOpenMore();
    else if (b.dataset.kind === EVERYONE) on.onEveryone();
    else if (b.getAttribute('aria-pressed') !== 'true') on.onPick(b.dataset.owner);
  });

  function rebuild(shown, more, viewer, key) {
    const focused = document.activeElement && group.contains(document.activeElement)
      ? document.activeElement.dataset.owner : null;
    const segments = [];
    if (viewer) segments.push(segment('person', viewer, 'Mine', 'owners.mine'));
    shown.forEach(function (m) { segments.push(segment('person', m.id, m.name, 'owners.person')); });
    if (more) segments.push(segment(MORE, MORE, '+' + more + ' more', 'owners.more'));
    segments.push(segment(EVERYONE, EVERYONE, 'Everyone', 'owners.everyone'));
    group.replaceChildren.apply(group, segments);
    drawnKey = key;
    if (focused) {
      const again = group.querySelector('.segmented-item[data-owner="' + CSS.escape(focused) + '"]');
      if (again) again.focus();
    }
  }

  function render(f, ctx) {
    const picked = pickedOwners(f, ctx.viewer);
    const vis = visibleOwners(ctx.members, ctx.viewer, picked, ctx.recent);
    ordered = vis.ordered;
    const key = [ctx.viewer, vis.more].concat(vis.shown.map(function (m) { return m.id + ':' + m.name; })).join('|');
    if (key !== drawnKey) rebuild(vis.shown, vis.more, ctx.viewer, key);
    const everyone = f.whose === 'everyone' && !picked.length;
    const several = picked.length > 1;
    group.querySelectorAll('.segmented-item').forEach(function (b) {
      const on_ = b.dataset.kind === EVERYONE ? everyone
        : b.dataset.kind === MORE ? several : !several && picked.indexOf(b.dataset.owner) >= 0;
      b.setAttribute('aria-pressed', String(on_));
    });
  }

  return { render: render, ordered: function () { return ordered; } };
}

/** One picked person, as the fleet chip with its × on a button that removes them. */
function pickedChip(id, name, onRemove) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'filter-pill owner-chip';
  b.dataset.owner = id;
  b.dataset.track = 'owners.chip';
  b.setAttribute('aria-label', 'Remove ' + name);
  b.title = 'Remove ' + name;
  const chip = document.createElement('span');
  chip.className = 'chip';
  const text = document.createElement('span');
  text.className = 'chip-label';
  text.textContent = name;
  chip.appendChild(text);
  chip.insertAdjacentHTML('beforeend', icon('x'));
  b.appendChild(chip);
  b.addEventListener('click', function () { onRemove(id); });
  return b;
}

/** One person under the box; a tap adds them to the picked. */
function matchRow(person, onAdd) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'parent-opt owner-opt';
  b.dataset.owner = person.id;
  b.dataset.track = 'owners.add';
  const name = document.createElement('span');
  name.className = 'parent-opt-title';
  name.textContent = person.name;
  b.appendChild(name);
  b.addEventListener('click', function () { onAdd(person.id); });
  return b;
}

/**
 * The "+N more" sheet, where several people are picked: the picked as removable
 * chips, a search box, and under it the people to add — the recently picked
 * while the box is empty, the name matches once something is typed
 * (`searchOwners`). A pick or a removal applies at once (like the filter
 * sheet); Done closes.
 * @param {{people: Array<{id: string, name: string}>, viewer: string|null,
 *          picked: () => string[], recent: () => string[],
 *          onToggle: (id: string) => void}} o  `people` is every member but the viewer
 */
export function openOwnerSheet(o) {
  const dialog = document.getElementById('ownerDialog');
  if (!dialog) return;
  const shell = modalCard({
    cardClass: 'parent-card owner-card', title: 'People', titleId: 'ownerDialogTitle',
    closeLabel: 'Close people', onClose: function () { dialog.close(); },
  });
  const card = shell.card;
  const fine = window.matchMedia('(pointer: fine)').matches;

  const chips = document.createElement('div');
  chips.className = 'owner-chips';
  chips.setAttribute('role', 'group');
  chips.setAttribute('aria-label', 'Picked people');

  const filter = document.createElement('input');
  filter.type = 'search';
  filter.className = 'parent-filter owner-filter';
  filter.placeholder = 'Search ' + o.people.length + ' people';
  filter.setAttribute('aria-label', 'Search people');
  filter.autocomplete = 'off';

  const label = document.createElement('div');
  label.className = 'parent-group-label owner-recent-label';
  label.textContent = 'Recent';
  const list = document.createElement('div');
  list.className = 'parent-list owner-list';
  list.setAttribute('role', 'group');
  list.setAttribute('aria-label', 'People');
  const empty = document.createElement('p');
  empty.className = 'parent-empty muted';
  empty.setAttribute('aria-live', 'polite');

  function nameOf(id) {
    if (id === o.viewer) return 'Mine';
    const person = o.people.find(function (p) { return p.id === id; });
    return person ? person.name : id;
  }

  // nobody left to add is not the same as nobody by that name
  function emptyText(query) {
    if (!query) return 'Type a name to find people';
    return searchOwners(o.people, [], [], query).length ? 'Everyone who matches is picked' : 'No one matches';
  }

  function draw() {
    const picked = o.picked();
    chips.replaceChildren.apply(chips, picked.map(function (id) { return pickedChip(id, nameOf(id), toggle); }));
    chips.hidden = !picked.length;
    const query = filter.value.trim();
    const found = searchOwners(o.people, picked, o.recent(), query);
    list.replaceChildren.apply(list, found.map(function (p) { return matchRow(p, toggle); }));
    label.hidden = Boolean(query) || !found.length;
    empty.hidden = found.length > 0;
    empty.textContent = emptyText(query);
  }

  // the tapped button is gone after the redraw, so the focus returns to the box;
  // not on touch, where it would open the keyboard over the list
  function toggle(id) {
    o.onToggle(id);
    draw();
    if (fine) filter.focus();
  }

  filter.addEventListener('input', draw);

  const actions = document.createElement('div');
  actions.className = 'filter-actions';
  const done = document.createElement('button');
  done.dataset.track = 'owners.done';
  done.type = 'button';
  done.className = 'button-primary filter-done';
  done.textContent = 'Done';
  done.addEventListener('click', function () { dialog.close(); });
  actions.appendChild(done);

  // the hint sits under the box: the list fills a phone's screen even when it holds nothing
  card.append(chips, filter, empty, label, list, actions);
  draw();
  onceClosed(dialog, function () {});
  dialog.replaceChildren(card);
  dialog.showModal();
  // a keyboard that opens over a phone's list hides what it offers
  if (fine) filter.focus();
}
