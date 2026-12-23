/* task-os — the label picker: which labels a task, or a selection, carries.
 *
 * `openLabelPicker(o)` builds one modal sheet per ask into the
 * `<dialog id="labelDialog">` shell in index.html, the parent picker's pattern
 * (a centred card on desktop, full screen on the phone): a filter field, then
 * every label in the owner's order as a tick with its dot and open-task count,
 * and "Create '…'" at the bottom when the typed name matches no label. Ticks are
 * gathered while it is open and handed to `onDone` once, as the labels to add
 * and to remove, when it closes by Done, Esc, × or the backdrop: a checklist has
 * no "cancel" to lose a tick to.
 *
 * Over a selection a label only some of the tasks carry starts *mixed*
 * (an indeterminate tick): left alone it changes nothing, one press adds it to
 * all of them, a second takes it off all of them.
 */

'use strict';

import { api } from '../shared/api.js';
import { labelDot } from '../labels/chip.js';
import * as labelStore from '../labels/store.js';
import { modalCard, onceClosed } from '../ui/modal.js';
import { toast } from '../ui/toast.js';

/** Each label's starting state over the tasks: 'on' when all carry it,
 *  'mixed' when some do, else 'off'. */
function startStates(tasks) {
  const out = new Map();
  labelStore.all().forEach(function (l) {
    const n = tasks.filter(function (t) { return (t.labels || []).indexOf(l.id) !== -1; }).length;
    out.set(l.id, n === 0 ? 'off' : (n === tasks.length ? 'on' : 'mixed'));
  });
  return out;
}

function optionRow(label, state, onToggle) {
  const row = document.createElement('label');
  row.className = 'label-opt';
  row.dataset.id = String(label.id);
  const box = document.createElement('input');
  box.type = 'checkbox';
  box.className = 'check';
  box.dataset.track = 'label-picker.option';
  const name = document.createElement('span');
  name.className = 'label-name';
  name.textContent = label.name;
  const count = document.createElement('span');
  count.className = 'label-count';
  count.textContent = String(label.open || 0);
  count.title = (label.open || 0) + ' open ' + (label.open === 1 ? 'task' : 'tasks');
  row.append(box, labelDot(label), name, count);
  function paint(s) {
    box.checked = s === 'on';
    box.indeterminate = s === 'mixed';
  }
  paint(state);
  box.addEventListener('change', function () { paint(onToggle()); });
  return { el: row, hay: label.name.toLowerCase(), paint: paint };
}

function filterField() {
  const filter = document.createElement('input');
  filter.type = 'search';
  filter.className = 'parent-filter';
  filter.dataset.track = 'label-picker.filter';
  filter.placeholder = 'Filter or create a label';
  filter.setAttribute('aria-label', 'Filter or create a label');
  filter.autocomplete = 'off';
  return filter;
}

/** The footer's one primary: Done only closes, the close is what saves. */
function doneFooter(dialog) {
  const actions = document.createElement('div');
  actions.className = 'detail-actions';
  const done = document.createElement('button');
  done.type = 'button';
  done.className = 'button-primary detail-save-btn';
  done.dataset.track = 'label-picker.done';
  done.textContent = 'Done';
  done.addEventListener('click', function () { dialog.close(); });
  actions.appendChild(done);
  return actions;
}

/** What the ticks changed: a label left mixed, or back where it started, is no change. */
function changeOf(start, now) {
  const add = [];
  const remove = [];
  now.forEach(function (state, id) {
    if (state === start.get(id) || state === 'mixed') return;
    if (state === 'on') add.push(id);
    else if (start.has(id)) remove.push(id);
  });
  return { add: add, remove: remove };
}

/** A tick's next state: mixed → on → off → on …, so a mixed label never comes back to mixed. */
function nextState(was) { return was === 'on' ? 'off' : 'on'; }

/** The card's parts: what is labelled, the filter, the list, Create “…” and the empty line. */
function pickerParts(title) {
  const name = document.createElement('p');
  name.className = 'parent-task muted';
  name.textContent = title;
  const list = document.createElement('div');
  list.className = 'parent-list label-list';
  list.setAttribute('role', 'group');
  list.setAttribute('aria-label', 'Labels');
  const create = document.createElement('button');
  create.type = 'button';
  create.className = 'label-opt is-create';
  create.dataset.track = 'label-picker.create';
  const empty = document.createElement('p');
  empty.className = 'label-empty';
  empty.textContent = 'No labels yet: type a name to create one.';
  return { name: name, filter: filterField(), list: list, create: create, empty: empty };
}

/**
 * @param {{title: string, tasks: Array<{labels?: number[]}>,
 *          onDone: (change: {add: number[], remove: number[]}) => void}} o
 *        `title` names what is being labelled (a task's title, "3 tasks");
 *        `onDone` runs once on close, only when something changed
 */
export function openLabelPicker(o) {
  const dialog = document.getElementById('labelDialog');
  if (!dialog) return;
  const shell = modalCard({
    cardClass: 'parent-card label-card', title: 'Labels', titleId: 'labelDialogTitle',
    closeLabel: 'Close', onClose: function () { dialog.close(); },
  });
  const card = shell.card;
  const start = startStates(o.tasks);
  const now = new Map(start);

  const { name, filter, list, create, empty } = pickerParts(o.title);
  let rows = [];
  function cycle(id) {
    now.set(id, nextState(now.get(id)));
    return now.get(id);
  }
  function build() {
    list.replaceChildren();
    rows = labelStore.all().map(function (l) {
      if (!now.has(l.id)) now.set(l.id, 'off');
      const r = optionRow(l, now.get(l.id), function () { return cycle(l.id); });
      list.appendChild(r.el);
      return r;
    });
  }
  function refilter() {
    const typed = filter.value.trim();
    const needle = typed.toLowerCase();
    let shown = 0;
    rows.forEach(function (r) {
      r.el.hidden = needle !== '' && r.hay.indexOf(needle) === -1;
      if (!r.el.hidden) shown += 1;
    });
    const exact = rows.some(function (r) { return r.hay === needle; });
    create.hidden = !typed || exact;
    create.textContent = '+ Create “' + typed + '”';
    empty.hidden = shown !== 0 || typed !== '';
  }
  async function createTyped() {
    const typed = filter.value.trim();
    if (!typed) return;
    try {
      const made = await api('/api/labels', { method: 'POST', body: { name: typed } });
      await labelStore.load();
      now.set(made.id, 'on');
      filter.value = '';
      build();
      refilter();
      filter.focus();
    } catch (err) {
      toast(err.message || 'Could not create the label', 'error');
    }
  }
  create.addEventListener('click', createTyped);
  filter.addEventListener('input', refilter);
  filter.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Enter') return;
    ev.preventDefault();
    const first = rows.find(function (r) { return !r.el.hidden; });
    if (!create.hidden) createTyped();
    else if (first) first.el.querySelector('input').click();
  });

  build();
  refilter();
  card.append(name, filter, list, create, empty, doneFooter(dialog));

  onceClosed(dialog, function () {
    const change = changeOf(start, now);
    if (change.add.length || change.remove.length) o.onDone(change);
  });
  dialog.replaceChildren(card);
  dialog.showModal();
  if (window.matchMedia('(pointer: fine)').matches) filter.focus();
}
