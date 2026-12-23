/* task-os — only the open tab's list is drawn. Today and the Planner share one
 * list, and drawing the one nobody can see is the bulk of a phone's boot work:
 * a render asked of a hidden one is remembered and made on the next visit.
 * Each function takes the app composer's `app` first.
 */

'use strict';

import { paintBoardTriage } from '../board/board.js';

/** tab → the render call that draws its pane. */
const RENDERS = { today: 'renderTodayPane', board: 'renderBoardPane' };
/** The tabs whose pane is behind the state. */
const stale = new Set();

/** True when `tab` is the open one and should draw now; else it is marked stale. */
export function paneDue(app, tab) {
  if (app.state.tab !== tab) { stale.add(tab); return false; }
  stale.delete(tab);
  return true;
}

/** A tab was opened: draw it if the state moved while it was hidden. */
export function paneOpened(app, tab) {
  if (stale.has(tab)) app[RENDERS[tab]]();
  if (tab === 'board' && app.board) app.board.show();   // its pane was hidden until now
}

/** The panes hold something newer than any list (the empty install's card). */
export function forgetStalePanes() {
  stale.clear();
}

/** The AI and archive status landed after the boot lists were drawn. Only staged
 *  suggestions change the Planner's rows; else its Triage button and the header
 *  are all that read it. */
export function statusArrived(app) {
  if (!app.state.total) return;
  if (Object.keys(app.state.aiSuggestions).length) { app.renderBoardPane(); return; }
  // no counts yet = the Planner was never drawn; its first draw paints the button
  if (app.state.boardCounts) paintBoardTriage(app.board, app.state, app.state.boardCounts.inbox);
  app.renderHeadStatus();
}
