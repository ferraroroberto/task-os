/* task-os — the task row's ⋯ menu.
 *
 * Every action a row offers, behind one trailing kebab: the menu is the
 * vendored data-driven row-menu, and its items are
 * built here from two sources —
 *
 *   the ACTIONS table (actions.js)  complete / reopen, move,
 *                                   the statuses, priority — the same entries
 *                                   the keys, the palette and the swipes read,
 *                                   committed through the same runner, so a
 *                                   menu tap gets the same toast and Undo
 *   the row's own links             open folder, open the AI
 *                                   conversation (resume it in a launcher or a CLI),
 *                                   open the issue, copy its link, open details
 *
 * Each item shows only when it applies to the task (`applies()` on an action;
 * a link only when the task has one). Which actions the menu lists, and in
 * what order, and what each swipe runs, come from Settings → Row actions
 * (rowprefs.js) — the plan's defaults until the owner changes them.
 *
 * One menu per rendered list (`createTaskMenu` per view): `attach()` while the
 * list is built, `endRender()` once it is, so an open menu follows its row
 * across a re-render or closes when the row has left. The row's completion
 * circle commits through here too (`toggleDone()`), so it is the same write,
 * toast and Undo as the menu's Complete.
 */

'use strict';

import { createRowMenu } from '../../_vendored/controls/row-menu/row-menu.js';
import { actionById } from '../actions/actions.js';
import { followLink, issueUrl, openTaskFolder, providerIcon, writeClipboard } from '../shared/format.js';
import { menuOrder, rowPrefs } from './rowprefs.js';
import { askActionArg } from '../actions/ask.js';
import { conversationItems } from '../conversations/resume.js';
import { bindRowTouch } from './swipe.js';
import { icon } from '../../_vendored/shell/icons/icons.js';
import { taskLink } from '../tasks/link.js';
import { toast } from '../ui/toast.js';

const CLOSED = { done: 1, cancelled: 1 };

/** The vendored menu builds its own element, so the app stamps the surface id on what `attach` returns. */
function surfaceMenu(ctl) {
  const attach = ctl.attach;
  ctl.attach = function (key, anchor, items, opts) {
    const menu = attach(key, anchor, items, opts);
    menu.dataset.surface = 'row.menu';
    return menu;
  };
  return ctl;
}

/** The menu rows that come from the task itself: its folder, AI conversation, issue, and link. */
function linkItems(t, kebab) {
  const list = [];
  if (t.folder_ref) {
    list.push({ label: 'Open folder', glyph: 'folder', dataset: { action: 'folder' },
      onTap: function () { openTaskFolder(t, kebab); } });
  }
  if (t.ai_url) {
    // the conversation's own menu items, the Settings → Conversations default first;
    // here, among the task's other links, its Open says which link it is
    conversationItems(t.ai_url, followLink).forEach(function (item) {
      list.push(item.dataset.action === 'ai' ? Object.assign({}, item, { label: 'Open AI conversation', glyph: 'bot' }) : item);
    });
  }
  if (t.issue_ref) {
    const ref = t.issue_ref;
    list.push({
      label: 'Open issue ' + String(ref.repo || '').split('/').pop() + '#' + ref.number,
      glyph: providerIcon(ref.provider), dataset: { action: 'issue' },
      onTap: function () { window.open(ref.url || issueUrl(ref.provider, ref.repo, ref.number), '_blank', 'noopener'); },
    });
  }
  list.push({ label: 'Copy link', glyph: 'link', dataset: { action: 'copy-link' },
    onTap: function () { copyLink(t); } });
  return list;
}

/** Copy the task's clean link, and say so. */
function copyLink(t) {
  writeClipboard(taskLink(window.location, t.id)).then(
    function () { toast('Link copied'); },
    function () { toast('Could not copy the link', 'error'); });
}

/**
 * @param {{actions: ReturnType<import('../actions/actions.js').createActions>,
 *          onOpen: (id:number) => void}} ctx
 * @returns {{attach: (t:object, kebab:HTMLElement) => void, toggleDone: (t:object, el:HTMLElement) => void,
 *            move: (t:object, el:HTMLElement) => void,
 *            swipe: (t:object, li:HTMLElement) => void, endRender: () => void, close: () => void}}
 */
export function createTaskMenu(ctx) {
  const ctl = surfaceMenu(createRowMenu({ className: 'task-menu' }));

  /** After the write the list is rebuilt and the control that had focus (the
   *  kebab the menu handed it back to, the circle) is gone: put focus on the
   *  same row's new one, if the row stayed. */
  function refocus(t, el) {
    const pane = el.closest('.pane');
    const which = el.classList.contains('trow-done') ? '.trow-done'
      : el.classList.contains('trow-move') ? '.trow-move' : '.trow-kebab';
    return {
      afterRefresh: function () {
        if (!pane || pane.hidden) return;
        const next = pane.querySelector('.trow[data-id="' + t.id + '"] ' + which);
        if (next) next.focus({ preventScroll: true });
      },
    };
  }

  function run(action, t, el) {
    if (action.menu) {
      askActionArg(action, [t], el.closest('.trow') || el, function (arg) {
        ctx.actions.run(action, [t], arg, refocus(t, el));
      });
      return Promise.resolve(false);
    }
    return ctx.actions.run(action, [t], undefined, refocus(t, el));
  }

  /** The action a swipe to `side` runs on `t`, or null when that side is
   *  set to nothing or its action does not apply to this task. */
  function swipeAction(t, side) {
    const ids = rowPrefs();
    const a = actionById(ids[side] || '');
    return a && a.applies(t) ? a : null;
  }

  function items(t, kebab) {
    const order = menuOrder(rowPrefs());
    const list = order.map(actionById).filter(Boolean).map(function (a) {
      return {
        label: a.label, glyph: a.icon, dataset: { action: a.id },
        hidden: function () { return !a.applies(t); },
        onTap: function () { run(a, t, kebab); },
      };
    });
    list.push.apply(list, linkItems(t, kebab));
    list.push({ label: 'Open details', glyph: 'file-text', dataset: { action: 'open' },
      onTap: function () { ctx.onOpen(t.id); } });
    return list;
  }

  return {
    attach: function (t, kebab) { ctl.attach(String(t.id), kebab, items(t, kebab)); },
    /** Make a row swipeable (swipe.js): each side runs its configured action.
     *  `onHold` is the row's long-press, on the same listeners. */
    swipe: function (t, li, onHold) {
      bindRowTouch(li, {
        swipe: {
          action: function (side) {
            const a = swipeAction(t, side);
            return a ? { label: a.label, icon: a.icon } : null;
          },
          onCommit: function (side) {
            const a = swipeAction(t, side);
            return a ? run(a, t, li) : false;
          },
          icon: icon,
        },
        onHold: onHold,
      });
    },
    /** The completion circle: complete an open task, reopen a closed one. */
    toggleDone: function (t, el) { run(actionById(CLOSED[t.status] ? 'reopen' : 'complete'), t, el); },
    /** The row's Move verb: the menu's Move…, one tap sooner. */
    move: function (t, el) { run(actionById('change-date'), t, el); },
    endRender: function () { ctl.endRender(); },
    close: function () { ctl.close(); },
  };
}
