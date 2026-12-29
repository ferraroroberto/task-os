/* task-os — the drawer's task relations: Blocked by and Children. */

'use strict';

import { api } from '../shared/api.js';
import { icon } from '../../_vendored/shell/icons/icons.js';
import { relDue, statusMark } from '../shared/format.js';
import { toast } from '../ui/toast.js';
import { section } from './dom.js';
import { openBlockerPicker } from './parentpick.js';
import { addButtonRow, addInputRow, rowGroup } from './rows.js';

/** "Blocked by": the open blockers as removable rows, then "+ Add blocker",
 *  which opens the task picker; the server's cycle guard answers a bad pick,
 *  as it answers a bad re-parent. */
function blockerRow(ctx, t, b) {
  const row = document.createElement('div');
  row.className = 'settings-row blocker-row';
  const link = document.createElement('button');
  link.dataset.track = 'drawer.blocker-open';
  link.type = 'button';
  link.className = 'blocker-title';
  link.textContent = b.title;
  link.addEventListener('click', function () { ctx.opts.onOpen(b.id); });
  row.appendChild(link);
  row.appendChild(statusMark(b.status));
  const rm = document.createElement('button');
  rm.dataset.track = 'drawer.blocker-remove';
  rm.type = 'button';
  rm.className = 'icon-button danger';
  rm.setAttribute('aria-label', 'Remove blocker ' + b.title);
  rm.innerHTML = icon('trash-2');
  rm.addEventListener('click', async function () {
    try {
      await api('/api/tasks/' + t.id + '/blockers/' + b.id, { method: 'DELETE' });
      await ctx.refresh();
      ctx.opts.onChanged();
    } catch (err) { toast(err.message || 'Remove blocker failed', 'error'); }
  });
  row.appendChild(rm);
  return row;
}

/** Pick any other open task that does not block this one yet. */
function pickBlocker(ctx, t, blockers) {
  const taken = new Set(blockers.map(function (b) { return b.id; }));
  const offered = (ctx.opts.allTasks ? ctx.opts.allTasks() : []).filter(function (p) {
    return p.id !== t.id && !taken.has(p.id);
  });
  openBlockerPicker(t, offered, async function (id) {
    try {
      await api('/api/tasks/' + t.id + '/blockers', { method: 'POST', body: { blocker_id: id } });
      await ctx.refresh();
      ctx.opts.onChanged();
    } catch (err) { toast(err.message || 'Add blocker failed', 'error'); }
  });
}

export function blockedBySection(ctx, t) {
  const sec = section('blocked', 'Blocked by', 'lock');
  const list = rowGroup('div', 'drawer-blockers');
  const blockers = t.blocked_by || [];
  blockers.forEach(function (b) { list.appendChild(blockerRow(ctx, t, b)); });
  list.appendChild(addButtonRow({
    label: 'Add blocker', track: 'drawer.blocker-add', onTap: function () { pickBlocker(ctx, t, blockers); },
  }));
  sec.appendChild(list);
  return sec;
}

function childRow(ctx, c) {
  const b = document.createElement('button');
  b.dataset.track = 'drawer.child-open';
  b.type = 'button';
  b.className = 'settings-row row-control child-row';
  const ct = document.createElement('span');
  ct.className = 'child-title';
  ct.textContent = c.title;
  b.appendChild(ct);
  if (c.due) {
    const d = relDue(c.due);
    const cd = document.createElement('span');
    cd.className = 'child-due' + (d.tone ? ' due-' + d.tone : '');
    cd.textContent = d.text;
    cd.title = c.due;
    b.appendChild(cd);
  }
  b.appendChild(statusMark(c.status));
  b.addEventListener('click', function () { ctx.opts.onOpen(c.id); });
  return b;
}

export function childrenSection(ctx, t) {
  const children = section('children', 'Children', 'corner-down-right');
  const kids = rowGroup('div', 'children-list');
  (t.children || []).forEach(function (c) { kids.appendChild(childRow(ctx, c)); });
  kids.appendChild(addInputRow({
    label: 'Add child task', className: 'child-add', track: 'drawer.child-add',
    onAdd: async function (title) {
      try {
        await api('/api/tasks', { method: 'POST', body: { title: title, parent_id: t.id } });
        await ctx.refresh();
        ctx.opts.onChanged();
      } catch (err) { toast(err.message, 'error'); }
    },
  }));
  children.appendChild(kids);
  return children;
}
