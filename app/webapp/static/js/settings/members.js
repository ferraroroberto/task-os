/* task-os — the install's members, in two Settings rows (This install):
 *
 *   Team members   the list, the owner first: Add member, and each row's ⋮ with
 *                  Rename and Remove (the owner stays). Removing someone who
 *                  owns tasks asks who takes them over; no task is deleted.
 *   You are        which member this install acts as: the author of the
 *                  comments and activity it writes, whose tasks Mine shows, and the
 *                  name the others of a shared folder see. A pick, applied at once.
 *
 * Both read and write `/api/members` (and `PUT /api/you`), which answer the
 * whole list each time; every change then asks the app to re-read its members
 * (`opts.onMembers`), so owner chips and the person filter follow without a
 * reload. Rows store member ids, so a rename shows everywhere; comments and
 * activity already written keep the name they were written with, until the names
 * section under the list (names.js) hands them to a member.
 *
 * The helpers below take `view`: the sheets' elements (`els`), the row menu,
 * the last answer (`body`) and `write(path, method, payload, done)`. */

'use strict';

import { icon } from '../../_vendored/shell/icons/icons.js';
import { createRowMenu } from '../../_vendored/controls/row-menu/row-menu.js';
import { api } from '../shared/api.js';
import { confirmDialog } from '../ui/confirm.js';
import { pickOption, promptText } from '../time/time-dialogs.js';
import { toast } from '../ui/toast.js';
import { mountNames } from './names.js';

const HISTORY_NOTE = 'Comments and activity already written keep the name they were written with.';

const YOU_HTML = `
  <p class="card-meta">The member this install acts as: Mine shows their tasks, new comments and activity are signed with their name, and with a shared folder it is your name for the others. A rename in Team members changes it too. A name picked in team mode, or a member signed in with their own token, still wins.</p>
  <div class="row-control-group" data-row-surface="settings">
    <label class="settings-row row-control">
      <span class="settings-row-label">You are</span>
      <select data-track="settings.you" id="youSelect" class="settings-row-select"></select>
      <svg class="icon settings-row-chevron" aria-hidden="true" focusable="false"><use href="#i-chevron-down"></use></svg>
    </label>
  </div>
  <p class="card-meta" id="youStatus" role="status" aria-live="polite"></p>`;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function plural(n, one, many) {
  return n + ' ' + (n === 1 ? one : many);
}

/** The vendored menu builds its own element, so the surface id is stamped on what `attach` returns. */
function surfaceMenu(ctl) {
  const attach = ctl.attach;
  ctl.attach = function (key, anchor, items, opts) {
    const menu = attach(key, anchor, items, opts);
    menu.dataset.surface = 'settings.members-menu';
    return menu;
  };
  return ctl;
}

function kebab(label) {
  const b = el('button', 'icon-button action-row-kebab');
  b.type = 'button';
  b.setAttribute('aria-label', label);
  b.setAttribute('aria-haspopup', 'menu');
  b.setAttribute('aria-expanded', 'false');
  b.innerHTML = icon('ellipsis-vertical');
  return b;
}

// ------------------------------------------------------------- actions
function addMember(view) {
  promptText({ title: 'Add a member', label: 'Name', action: 'Add' }).then(function (name) {
    if (name) view.write('/api/members', 'POST', { name: name }, 'Added ' + name);
  });
}

function renameMember(view, m) {
  promptText({ title: 'Rename ' + m.name, label: 'Name', value: m.name, lines: ['The new name shows everywhere at once. ' + HISTORY_NOTE] })
    .then(function (name) {
      if (name) view.write('/api/members/' + encodeURIComponent(m.id), 'PATCH', { name: name }, 'Renamed to ' + name);
    });
}

/** Remove `m`: a plain confirmation when they own no task, else the pick of
 *  who takes their tasks over (the server moves them before `m` goes). */
async function removeMember(view, m) {
  const path = '/api/members/' + encodeURIComponent(m.id);
  const signedOut = 'They are signed out on their devices. ' + HISTORY_NOTE;
  if (!m.tasks.all) {
    const ok = await confirmDialog({ title: 'Remove ' + m.name + '?', lines: [signedOut], action: 'Remove member' });
    if (ok) view.write(path, 'DELETE', undefined, 'Removed ' + m.name);
    return;
  }
  const others = view.body.members.filter(function (x) { return x.id !== m.id; });
  const target = await pickOption({
    title: 'Remove ' + m.name + '?',
    lines: [m.name + ' owns ' + plural(m.tasks.open, 'open task', 'open tasks') + ' (' + m.tasks.all + ' in all). Who takes them over? No task is deleted.', signedOut],
    label: 'Move tasks to', value: '', action: 'Move tasks and remove',
    options: others.map(function (x) { return { value: x.id, label: x.name }; }),
  });
  if (target) view.write(path + '?reassign_to=' + encodeURIComponent(target), 'DELETE', undefined, 'Removed ' + m.name);
}

// ------------------------------------------------------------- drawing
/** You are: the members to pick from, and "Not set" while nobody is picked. */
function renderYou(view, picked) {
  const body = view.body;
  const options = body.members.map(function (m) {
    const o = el('option', '', m.name);
    o.value = m.id;
    return o;
  });
  // nobody picked yet: a placeholder naming the fallback, never itself a choice
  if (!picked) {
    const unset = el('option', '', 'Not set (' + body.author + ')');
    unset.value = '';
    unset.disabled = true;
    options.unshift(unset);
  }
  view.els.you.replaceChildren.apply(view.els.you, options);
  view.els.you.value = picked ? picked.id : '';
  view.els.you.disabled = !body.writable;
}

function memberRow(view, m) {
  const li = el('li', 'action-row');
  li.dataset.member = m.id;
  const main = el('div', 'action-row-main');
  const text = el('span', 'action-row-text');
  text.appendChild(el('span', 'action-row-title', m.name));
  text.appendChild(el('span', 'action-row-meta', m.owner ? 'Owner' : plural(m.tasks.open, 'open task', 'open tasks')));
  main.appendChild(text);
  li.appendChild(main);
  if (view.body.writable) {
    const k = kebab('Member actions: ' + m.name);
    view.menu.attach('member-' + m.id, k, [
      { label: 'Rename', glyph: 'pencil', onTap: function () { renameMember(view, m); } },
      { label: 'Remove', glyph: 'trash-2', danger: true, hidden: m.owner, onTap: function () { removeMember(view, m); } },
    ]);
    li.appendChild(k);
  }
  return li;
}

function renderList(view) {
  const body = view.body;
  const parts = [el('p', 'card-meta', 'Who uses this install. The first is its owner. A rename shows everywhere at once: owners on tasks, the person filter, Time and You are. ' + HISTORY_NOTE)];
  if (!body.writable) parts.push(el('p', 'card-meta', 'This install runs without its own config file, so the members cannot be changed here.'));
  const card = el('section', 'card action-list');
  const ul = el('ul', 'action-rows');
  ul.setAttribute('aria-label', 'Team members');
  body.members.forEach(function (m) { ul.appendChild(memberRow(view, m)); });
  card.appendChild(ul);
  parts.push(card);
  if (body.writable) {
    const add = el('button', 'button-surface time-admin-add');
    add.type = 'button';
    add.dataset.track = 'members.add';
    add.innerHTML = icon('plus');
    add.appendChild(document.createTextNode('Add member'));
    add.addEventListener('click', function () { addMember(view); });
    parts.push(add);
  }
  view.els.host.replaceChildren.apply(view.els.host, parts);
  view.menu.endRender();
}

/** Both rows and both sheets from one `GET /api/members` answer (`null`: the read failed). */
function render(view, body) {
  view.body = body;
  if (!body) {
    view.els.membersMeta.textContent = 'unknown';
    view.els.youMeta.textContent = 'unknown';
    return;
  }
  view.els.membersMeta.textContent = plural(body.members.length, 'member', 'members');
  const picked = body.members.find(function (m) { return m.id === body.you; });
  view.els.youMeta.textContent = picked ? picked.name : 'not set';
  renderYou(view, picked);
  renderList(view);
  view.names.refresh();
}

/** Fill both sheets' sections, which the markup leaves empty. Call it after the
 *  sheet is filled; returns `refresh()`, which re-reads the list. */
export function mountMembers(ctx) {
  document.getElementById('yourNameCard').innerHTML = YOU_HTML;
  const view = {
    els: {
      membersMeta: document.getElementById('membersMeta'),
      host: document.getElementById('membersHost'),
      youMeta: document.getElementById('yourNameMeta'),
      you: document.getElementById('youSelect'),
      youStatus: document.getElementById('youStatus'),
    },
    menu: surfaceMenu(createRowMenu({ className: 'time-admin-menu' })),
    body: null,
    write: async function (path, method, payload, done) {
      try {
        render(view, await api(path, { method: method, body: payload }));
        await ctx.opts.onMembers();
        ctx.sharedFolder.refresh();   // its name follows You are
        if (done) toast(done, 'success');
        return true;
      } catch (err) {
        if (view.body) render(view, view.body);   // puts a refused pick back
        toast(err.message || 'Could not save the members', 'error');
        return false;
      }
    },
  };

  view.names = mountNames({ members: function () { return view.body.members; }, onDone: ctx.opts.onMembers });
  view.els.you.addEventListener('change', async function () {
    const id = view.els.you.value;
    if (!id) return;
    view.els.youStatus.textContent = '';
    if (await view.write('/api/you', 'PUT', { id: id }, 'Saved')) {
      view.els.youStatus.textContent = 'New comments and activity are recorded as ' + view.body.author + '.';
    }
  });

  return {
    refresh: function () {
      return api('/api/members').then(function (body) { render(view, body); }).catch(function () { render(view, null); });
    },
  };
}
