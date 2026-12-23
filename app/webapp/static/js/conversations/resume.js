/* task-os — resuming a task's Claude Code conversation (Settings → Conversations).
 *
 * The setting says where a conversation link's first action resumes it: App
 * Launcher, App Launcher Lite, or a terminal on this PC through the opener
 * (`taskos://resume`). A launcher opens `<launcher>/#resume/<conversation id>`,
 * the local id the server maps the link's `session_…` id to
 * (`GET /api/conversations/resolve`), in one named window: a second click reuses
 * the tab the first one opened, where the launcher reads the new hash in place.
 * The menu asks for the id as it opens, so the click itself is instant.
 */

'use strict';

import { api } from '../shared/api.js';
import { toast } from '../ui/toast.js';

export const CLI = 'cli';
//: The window every launcher open targets, so a second open reuses the first tab.
const LAUNCHER_WINDOW = 'task-os-launcher';

let settings = { resume_in: CLI, launcher_url: '', launchers: [] };
let loading = null;
const resolved = new Map();   // session id → Promise<conversation id | null>

/** Read the setting once per page (again with `force`). */
export function loadConversationSettings(force) {
  if (!loading || force) {
    loading = api('/api/conversations/settings')
      .then(function (s) { settings = s; return s; })
      .catch(function () { loading = null; return settings; });
  }
  return loading;
}

/** The setting the menus read now; Settings hands a saved one back here. */
export function conversationSettings() { return settings; }
export function setConversationSettings(s) { settings = s; loading = Promise.resolve(s); }

/** The launcher `target` names (`{id, label, port}`), or null for the CLI. */
export function launcherFor(target) {
  return (settings.launchers || []).find(function (l) { return l.id === target; }) || null;
}

/** The launcher the menu's launcher item opens: the chosen one, App Launcher
 *  while the CLI is the default. */
export function activeLauncher(s) {
  return launcherFor((s || settings).resume_in) || launcherFor('app-launcher');
}

/** Where the browser reaches the chosen launcher: the saved address, else its
 *  port (saved or its own) on the host this page came from. */
export function launcherBase(s) {
  const cfg = s || settings;
  const lnch = activeLauncher(cfg);
  const saved = String(cfg.launcher_url || '');
  if (/^https?:\/\//i.test(saved)) return saved.replace(/\/+$/, '');
  const port = /^\d+$/.test(saved) ? saved : String(lnch ? lnch.port : '');
  return 'https://' + window.location.hostname + ':' + port;
}

/** The local conversation id for a `session_…` id, or null; asked once per page. */
export function resolveConversation(sessionId) {
  if (!resolved.has(sessionId)) {
    const p = api('/api/conversations/resolve?session=' + encodeURIComponent(sessionId))
      .then(function (r) { return r.conversation_id; })
      .catch(function (err) {
        if (err && err.status === 404) return null;
        resolved.delete(sessionId);   // a failed read is asked again next time
        throw err;
      });
    resolved.set(sessionId, p);
  }
  return resolved.get(sessionId);
}

/** Open the conversation in the chosen launcher's window. */
export async function resumeInLauncher(sessionId) {
  const lnch = activeLauncher();
  let id;
  try {
    id = await resolveConversation(sessionId);
  } catch (err) {
    toast('Could not look up the conversation: ' + (err.message || 'unreachable'), 'error');
    return;
  }
  if (!id) {
    toast('This PC has no Claude Code transcript for this conversation: open it on the web', 'warn');
    return;
  }
  const url = launcherBase() + '/#resume/' + id;
  const win = window.open(url, LAUNCHER_WINDOW);
  if (!win) toast('The browser blocked the ' + (lnch ? lnch.label : 'launcher') + ' window', 'error');
}

// ------------------------------------------------------------ the menu items
const CLAUDE_SESSION_RE = /claude\.ai\/code\/(session_[A-Za-z0-9]+)/;
//: The per-PC opener reopens a session in a terminal (assets/opener/opener.ps1).
const RESUME_SCHEME = 'taskos://resume?session=';

/** The `session_…` id of a Claude Code conversation link, else null. */
export function claudeSession(url) {
  const m = CLAUDE_SESSION_RE.exec(url || '');
  return m ? m[1] : null;
}

function isCoarse() { return window.matchMedia('(pointer: coarse)').matches; }

/** Whether a tap on a phone opens the menu rather than the web page: only when
 *  a launcher, reachable from the phone, is the default. */
export function menuOnCoarse(url) {
  return !!(claudeSession(url) && launcherFor(settings.resume_in));
}

/**
 * The conversation's three actions as vendored row-menu items, the default
 * first and marked `data-default` (drawn bold): Open conversation, Resume in
 * the launcher, Resume in CLI on this PC. A link that is not a Claude Code
 * session has only the first; a phone has no CLI. Each is re-read on every
 * open, so a changed setting reorders the next menu.
 * @param {string} url  the conversation link
 * @param {(href: string) => void} follow  format.js's followLink, which hands
 *        a `taskos://` link to the opener
 */
export function conversationItems(url, follow) {
  const session = claudeSession(url);
  const launcherDefault = function () { return !!launcherFor(settings.resume_in); };
  const cliDefault = function () { return settings.resume_in === CLI && !isCoarse(); };
  const launcherLabel = function () { return 'Resume in ' + (activeLauncher() || { label: 'App Launcher' }).label; };
  const launcher = { label: launcherLabel, glyph: 'layout-grid',
    onTap: function () { resumeInLauncher(session); } };
  const cli = { label: 'Resume in CLI on this PC', glyph: 'terminal',
    onTap: function () { follow(RESUME_SCHEME + encodeURIComponent(session)); } };
  const open = { label: 'Open conversation', glyph: 'external-link',
    dataset: { action: 'ai', track: 'conversation.open' },
    onTap: function () { window.open(url, '_blank', 'noopener'); } };
  if (!session) return [open];
  return [
    Object.assign({}, launcher, { hidden: function () { return !launcherDefault(); },
      dataset: { action: 'resume-launcher', track: 'conversation.launcher', default: 'true' } }),
    Object.assign({}, cli, { hidden: function () { return !cliDefault(); },
      dataset: { action: 'resume', track: 'conversation.cli', default: 'true' } }),
    open,
    Object.assign({}, launcher, { hidden: launcherDefault,
      dataset: { action: 'resume-launcher', track: 'conversation.launcher' } }),
    Object.assign({}, cli, { hidden: function () { return cliDefault() || isCoarse(); },
      dataset: { action: 'resume', track: 'conversation.cli' } }),
  ];
}
