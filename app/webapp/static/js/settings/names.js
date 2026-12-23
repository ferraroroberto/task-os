/* task-os — Settings → Team members, "Names in the data": every name that made a
 * comment or a task or owns one, with what it holds, and Reassign, which hands
 * all of one name's to a member after the member's name is typed.
 *
 * Read when the sheet is drawn (`refresh()`), from `GET /api/members/names`. The
 * counts shown are sent with the confirmation: the server refuses when they no
 * longer hold, so what was confirmed is what changes. */

'use strict';

import { api } from '../shared/api.js';
import { pickAndType } from '../time/time-dialogs.js';
import { toast } from '../ui/toast.js';

const NO_NAME = '(no name)';

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function counted(n, one, many) {
  return n + ' ' + (n === 1 ? one : many);
}

/** What a name holds, in words: only the kinds it has any of. */
function holds(counts) {
  return [
    counts.comments ? counted(counts.comments, 'comment', 'comments') : '',
    counts.created ? counted(counts.created, 'task', 'tasks') + ' created' : '',
    counts.owned ? counted(counts.owned, 'task', 'tasks') + ' owned' : '',
  ].filter(Boolean).join(' · ');
}

function label(entry) {
  return entry.name || NO_NAME;
}

async function reassign(view, entry, targets) {
  const counts = { comments: entry.comments, created: entry.created, owned: entry.owned };
  const target = await pickAndType({
    title: 'Reassign ' + label(entry),
    lines: [
      'This changes ' + holds(counts) + '. The database is copied first, and nothing is deleted. With Shared folder on, every copy follows.',
      'The activity log keeps the names it was written with.',
    ],
    label: 'Give everything to', action: 'Reassign',
    options: targets.map(function (m) { return { value: m.id, label: m.name }; }),
  });
  if (!target) return;
  try {
    const done = await api('/api/members/names/reassign', {
      method: 'POST',
      body: { source: entry.name, target: target.value, confirm: target.typed, counts: counts },
    });
    view.said = 'Reassigned ' + label(entry) + ' to ' + target.typed + ': ' + holds(done.moved) + '. The copy from before is ' + done.backup + '.';
    render(view, done.names);
    toast('Reassigned to ' + target.typed, 'success');
    await view.onDone();
  } catch (err) {
    toast(err.message || 'Could not reassign', 'error');
    refresh(view);
  }
}

function nameRow(view, entry) {
  const li = el('li', 'action-row names-row');
  li.dataset.name = entry.name;
  const text = el('div', 'action-row-text');
  text.append(
    el('span', 'action-row-title', label(entry)),
    el('span', 'action-row-meta', holds(entry) + (entry.member ? '' : ' · not a member')),
  );
  li.append(text);
  const targets = view.members().filter(function (m) { return m.name !== entry.name; });
  if (targets.length) {
    const b = el('button', 'button-surface', 'Reassign');
    b.type = 'button';
    b.dataset.track = 'members.reassign';
    b.setAttribute('aria-label', 'Reassign ' + label(entry));
    b.addEventListener('click', function () { reassign(view, entry, targets); });
    li.append(b);
  }
  return li;
}

/** The list (`null`: the read failed, which is not an empty list). */
function render(view, names) {
  const parts = [el('h3', 'settings-group-label', 'Names in the data')];
  if (!names) parts.push(el('p', 'card-meta', 'Unknown: the names could not be read.'));
  else if (!names.length) parts.push(el('p', 'card-meta', 'No comment or task yet.'));
  else {
    parts.push(el('p', 'card-meta', 'Who made the comments and tasks, as written. A task with no owner counts as the owner’s.'));
    const card = el('section', 'card action-list');
    const ul = el('ul', 'action-rows');
    ul.setAttribute('aria-label', 'Names in the data');
    names.forEach(function (entry) { ul.append(nameRow(view, entry)); });
    card.append(ul);
    parts.push(card);
  }
  const said = el('p', 'card-meta', view.said);
  said.id = 'namesStatus';
  said.setAttribute('role', 'status');
  parts.push(said);
  view.host.replaceChildren.apply(view.host, parts);
}

function refresh(view) {
  return api('/api/members/names').then(function (body) { render(view, body.names); })
    .catch(function () { render(view, null); });
}

/** Fill `#namesHost`. `o.members()` is the members now; `o.onDone` runs after a reassignment. */
export function mountNames(o) {
  const view = { host: document.getElementById('namesHost'), members: o.members, onDone: o.onDone, said: '' };
  return { refresh: function () { return refresh(view); } };
}
