/* task-os — the labels this install has (#1020), read once per refresh.
 *
 * A task carries label ids only; every surface that draws a label (the row
 * chip, the drawer, the picker, the filter sheet, Settings) names and colours
 * it from this one list, so a rename or a recolour reaches them all on the next
 * render without touching a task. `load()` runs beside the task reads in
 * `refreshAll`; a write here (create, rename …) refreshes the list itself and
 * the caller re-renders.
 */

'use strict';

import { api } from '../../api.js';

let items = [];       // [{id, name, colour, position, open, closed}] in the owner's order
let colours = [];     // the palette's hue names, in menu order
let byId = new Map();

function keep(list) {
  items = list || [];
  byId = new Map(items.map(function (l) { return [l.id, l]; }));
}

/** Read the list again; resolves to it. */
export async function load() {
  const res = await api('/api/labels');
  keep(res.items);
  colours = res.colours || colours;
  return items;
}

/** Every label, in the owner's order. */
export function all() { return items; }

/** The palette's hue names. */
export function palette() { return colours; }

/** One label by id, or null when it is gone. */
export function get(id) { return byId.get(Number(id)) || null; }

/** A task's labels as label rows, in the owner's order, unknown ids dropped. */
export function ofTask(t) {
  return ((t && t.labels) || []).map(get).filter(Boolean);
}

/** Replace the cached list with a server answer that carries it. */
export function replace(list) { keep(list); }
