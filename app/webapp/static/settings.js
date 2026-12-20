/* task-os — the Settings page: what this install is and what it can reach.
 *
 * One module per view, like Board · Today · Search:
 * `mountSettings(opts)` looks up the page's rows and sheets once, wires their
 * controls and returns the handle the bootstrap calls when something it owns
 * changes. The page (a modal dialog) is the vendored settings-group's inset groups:
 * each row carries its state word — on · synced · indexed · off, in its tone
 * when it is an exception — and a chevron to its sheet (the #settingsSheet modal), which
 * holds the card the row replaced, under the same ids. One sheet is up at a
 * time and the URL says which (`#settings/<key>`), so the bootstrap opens and
 * closes it (`showSheet` / `hideSheet`) and this module only asks
 * (`opts.onOpenSheet` / `opts.onCloseSheet`). Text size is changed in place.
 *
 *   Row actions    what each touch swipe on a task row runs and what the
 *                  row's ⋯ menu lists, in order — per device, from the
 *                  one action table; `opts.onRowActions` redraws the rows.
 *   Phone access   https + auth (Step 7) — how this connection came in and
 *                  what the install accepts; "Sign out on this device".
 *   Mirror/backup  the markdown mirror and the dated .db copies (Step 6).
 *   Issues         the issue provider's status (Step 8) + "Sync now". The
 *                  sync itself belongs to the bootstrap (the header ↻, the
 *                  drawer and the palette funnel through the same call), so
 *                  it arrives as `opts.onSyncIssues` and the status arrives
 *                  through `renderIssues(status)`.
 *   Capture        the flagged-email poller + "Check now". Unlike the
 *                  issue sync this card owns its own call, because nothing
 *                  else in the app triggers a capture pass.
 *   Archive        the batch archiver: where it lives and its
 *                  threshold. The rest of its sheet — the run, the report and
 *                  every review action — is archive.js's (a tab).
 *   Calendar       the Today lane's private ICS feed: its state (off ·
 *                  ok · address refused · unreachable · timed out · not a
 *                  calendar), the host it reads from — never the address —
 *                  and "Refresh now". The refresh answers the fresh group,
 *                  which the bootstrap pushes into Today (`opts.onCalendar`).
 *   Voice          whether a transcription endpoint is answering, and which
 *                  one (the hub — so parakeet — or the local
 *                  whisper fallback). The same status the quick-add mic
 *                  reads. No button: there is nothing to run on demand, only
 *                  somewhere to be up.
 *   AI             whether the local hub used by staged Inbox triage is
 *                  enabled and reachable, plus the configured model.
 *   Conversations  where a task's Claude Code conversation resumes first and
 *                  the launcher's address: js/settings/conversations.js.
 *   Data structure one row per database of the app, opening its tables and
 *                  diagram: js/settings/datastructure.js over the vendored
 *                  data-structure; read when the page opens.
 *   Period digest  one switch per section of History's digest (src/settings/
 *                  digest.py): js/settings/digest.js; History drops what it
 *                  holds through `opts.onDigestSections`.
 *   Features       one switch per coarse feature block (src/features.py): off
 *                  hides its screens and stops its background work, machine-local,
 *                  no restart. The rows of an off block leave the other groups too.
 *   Members        Team members (add, rename, remove) and You are (who
 *                  this install acts as): js/settings/members.js, which tells
 *                  the app through `opts.onMembers` so its lists follow.
 *   Shared folder  the opt-in team sync: js/settings/sharedfolder.js, a group of its
 *                  own that is there only while the block is on; a change from
 *                  another copy reloads the lists through `opts.onSynced`.
 *   Labels         the owner's labels: order, colour, rename (a clash
 *                  merges), clear and delete: js/settings/labels.js; a write
 *                  re-reads the lists through `opts.onLabels`.
 *   Search         which of the four indexes this install can query (Step 10);
 *                  the Search tab's own idle view is refreshed through
 *                  `opts.onSearchStatus`.
 *   Folder opener  the per-PC opener install command + where folder
 *                  search is answered (Step 9).
 *
 * ONE `GET /api/status` feeds the access, mirror/backup, opener, capture, archive, calendar, voice and AI cards
 * (`refreshStatus()`); the search card has its own `GET /api/search/status`
 * (`refreshSearchStatus()`). An unreachable endpoint is its own visible
 * state — "unknown — <reason>" — never a stale "Loading…".
 *
 * The rows' words are the Settings header's line too (`headParts()`):
 * the exceptions among them, else how many services are on.
 *
 * This file is the composer: it builds the `ctx` its parts share (the caller's
 * `opts`, the looked-up elements, the state words) and wires them. Each card
 * lives in js/settings/<part>.js and takes `ctx` as its first argument; the
 * sheet's markup is js/settings/markup.js.
 */

'use strict';

import { wireSignOut } from './js/settings/access.js';
import { renderArchive } from './js/settings/archive.js';
import { wireCalendarRefresh } from './js/settings/calendar.js';
import { wireCaptureRunNow } from './js/settings/capture.js';
import { mountConversations } from './js/settings/conversations.js';
import { mountDataStructure } from './js/settings/datastructure.js';
import { wireFullscreen, wirePaletteOpen, wireTextSize } from './js/settings/device.js';
import { mountDigestSections } from './js/settings/digest.js';
import { lookupEls } from './js/settings/elements.js';
import { mountLabelSettings } from './js/settings/labels.js';
import { mountMembers } from './js/settings/members.js';
import { mountFeatures } from './js/settings/features.js';
import { renderIssues, wireIssueSyncNow } from './js/settings/issues.js';
import { fillSettingsSheet } from './js/settings/markup.js';
import { wireMirrorEventsClear } from './js/settings/mirror.js';
import { wireRowActions } from './js/settings/rowactions.js';
import { refreshSearchStatus } from './js/settings/search.js';
import { mountSharedFolder } from './js/settings/sharedfolder.js';
import { createSheets } from './js/settings/sheets.js';
import { refreshStatus } from './js/settings/status.js';
import { headParts } from './js/settings/words.js';

/**
 * Wire the Settings pane once and hand back the bootstrap's handle.
 * @param {{onSyncIssues: () => Promise<any>, onSearchStatus: () => void,
 *          onOpenPalette: () => void, onRowActions?: () => void,
 *          onCaptured: () => void, onArchiveRun: () => void,
 *          onCalendar: (group: object) => void, onHead: () => void,
 *          onOpenSheet: (key: string) => void, onCloseSheet: () => void,
 *          onFeatures: (key: string, on: boolean) => void, onSynced: () => void,
 *          onDigestSections: () => void, onLabels: () => Promise<void>,
 *          onMembers: () => Promise<void>}} opts
 * @returns {{refreshStatus: () => Promise<void>, refreshSearchStatus: () => Promise<void>,
 *            refreshDataStructure: () => Promise<void>,
 *            refreshDigestSections: () => Promise<void>,
 *            renderArchive: (st: object|null) => void,
 *            renderLabels: () => void, refreshLabelsValue: () => void,
 *            renderIssues: (status: object|null) => void,
 *            showSheet: (key: string) => boolean, hideSheet: () => void,
 *            currentSheet: () => (string|null),
 *            headParts: () => Array<{text: string, tone: string}>}}
 */
export function mountSettings(opts) {
  // First: the rows' sheet ships empty, and every lookup below reads its ids.
  fillSettingsSheet(document.getElementById('settingsSheet'));
  const ctx = {
    opts: opts,
    els: lookupEls(),
    words: {},                 // the state word of each service row, by its value element's id
    statusFailed: false,       // the last GET /api/status failed: one "unknown", not nine
    refreshStatus: function () { return refreshStatus(ctx); },
  };

  wireSignOut(ctx);
  wireMirrorEventsClear(ctx);
  wireIssueSyncNow(ctx);
  wirePaletteOpen(ctx);
  wireTextSize(ctx);
  wireFullscreen(ctx);
  wireRowActions(ctx);
  wireCaptureRunNow(ctx);
  wireCalendarRefresh(ctx);
  mountConversations();   // also loads the choice the conversation menus read
  ctx.members = mountMembers(ctx);
  ctx.sharedFolder = mountSharedFolder(ctx);
  const features = mountFeatures(ctx);
  const digestSections = mountDigestSections(ctx);   // its group sits above Available features
  const labels = mountLabelSettings(ctx);
  const sheets = createSheets(ctx);
  const refreshDataStructure = mountDataStructure();

  return {
    refreshStatus: ctx.refreshStatus,
    refreshFeatures: features.refresh,
    refreshDataStructure: refreshDataStructure,
    refreshDigestSections: digestSections.refresh,
    renderArchive: function (st) { renderArchive(ctx, st); },
    renderLabels: labels.render,
    refreshLabelsValue: labels.refreshValue,
    refreshSearchStatus: function () { return refreshSearchStatus(ctx); },
    renderIssues: function (st) { renderIssues(ctx, st); },
    showSheet: sheets.showSheet,
    hideSheet: sheets.hideSheet,
    currentSheet: sheets.currentSheet,
    headParts: function () { return headParts(ctx); },
  };
}
