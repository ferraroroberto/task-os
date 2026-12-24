/* task-os — a label's prep: the composer. One read (`GET
 * /api/labels/<id>/prep`) feeds three renderings of the same prep:
 *
 *   board.js   the board, from 521px up: Not sorted + one column per
 *              bucket, packed onto further rows instead of scrolling sideways
 *   sheet.js   the run sheet on the phone: one ordered list under section
 *              headers, moved with arrows and Move to…, never a drag
 *   walk.js    the walk-through on both: one bucket at a time
 *
 * Every write answers the whole prep, so a write is `ctx.write(path, method,
 * body)` and a redraw from the answer. The `ctx` the parts share holds the
 * read, the label's API base, the one bucket-menu controller and the
 * transient choices a redraw keeps (the picked task, the open run-sheet row,
 * the walk's step).
 */

'use strict';

import { createRowMenu } from '../../_vendored/controls/row-menu/row-menu.js';
import { api } from '../shared/api.js';
import { toast } from '../ui/toast.js';
import { renderBoard } from './board.js';
import { el } from './parts.js';
import { renderSheet } from './sheet.js';
import { renderWalk } from './walk.js';

// The phone band (design.md): a touch screen up to 520px gets the run sheet.
const PHONE_MQ = '(max-width: 520px)';

/**
 * @param {HTMLElement} host
 * @param {{onOpenTask: (id: number) => void, onHead: (text: string, iconId: string) => void}} opts
 * @returns {{show: (labelId: number, walk: boolean) => void, hide: () => void, reload: () => void}}
 */
export function mountPrep(host, opts) {
  const phone = window.matchMedia(PHONE_MQ);
  const ctx = {
    host: host,
    opts: opts,
    data: null,
    labelId: null,
    walk: false,
    base: '',
    step: 0,
    picked: null,
    dragId: null,
    openId: null,
    menu: createRowMenu({ className: 'prep-bucket-menu' }),
    phone: function () { return phone.matches; },
    redraw: redraw,
    write: write,
  };
  let shown = false;
  let seq = 0;

  async function write(path, method, body, o) {
    try {
      const out = await api(path, { method: method, body: body });
      if (out && out.label && ctx.labelId === out.label.id) {
        ctx.data = out;
        if (!(o && o.quiet)) redraw();
      }
      return out;
    } catch (err) {
      toast(err.message || 'Could not save the prep', 'error');
      return null;
    }
  }

  function redraw() {
    if (!shown || !ctx.data) return;
    const focusKey = document.activeElement && host.contains(document.activeElement)
      ? document.activeElement.dataset.focusKey : null;
    opts.onHead((ctx.walk ? 'Walk-through · ' : 'Prep · ') + ctx.data.label.name, 'i-layout-grid');
    if (ctx.walk) renderWalk(ctx);
    else if (ctx.phone()) renderSheet(ctx);
    else renderBoard(ctx);
    if (focusKey) {
      const again = host.querySelector('[data-focus-key="' + focusKey + '"]');
      if (again) again.focus();
    }
  }

  async function load() {
    const mine = ++seq;
    try {
      const data = await api(ctx.base);
      if (mine !== seq || !shown) return;
      ctx.data = data;
      if (ctx.picked != null && !data.tasks.some(function (t) { return t.id === ctx.picked; })) ctx.picked = null;
      redraw();
    } catch (err) {
      if (mine !== seq || !shown) return;
      host.replaceChildren(el('p', 'prep-error', err.message || 'Could not load the prep'));
    }
  }

  phone.addEventListener('change', redraw);
  host.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && ctx.picked != null) { ev.stopPropagation(); ctx.picked = null; redraw(); }
  });

  return {
    show: function (labelId, walk) {
      const fresh = ctx.labelId !== labelId;
      if (fresh) { ctx.data = null; ctx.picked = null; ctx.openId = null; host.replaceChildren(); }
      if (fresh || walk !== ctx.walk) ctx.step = 0;
      ctx.labelId = labelId;
      ctx.walk = walk;
      ctx.base = '/api/labels/' + labelId + '/prep';
      shown = true;
      if (ctx.data) redraw();
      load();
    },
    hide: function () { shown = false; seq += 1; ctx.picked = null; },
    reload: function () { if (shown) load(); },
  };
}
