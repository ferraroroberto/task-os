/* task-os — History's period digest: a period picker, one line saying what
 * the period holds, Copy for AI (prompt + Markdown data, one action), where
 * this machine has AI set up Summarize, and the tasks commented on in the period.
 *
 * Settings → Period digest picks the sections: the server leaves one that is off
 * out of the data, the Markdown and the prompt, so the line has no word for it,
 * and an answer written over another set of sections is not shown.
 *
 * `GET /api/digest` (src/tasks/digest.py) builds the data, the Markdown and
 * the prompt; this part only picks the window and copies. The digest is read
 * ahead, whenever the tab is shown, the period changes or a write lands, so
 * the copy itself awaits nothing: a phone browser only lets the clipboard be
 * written inside the tap, before any network wait.
 *
 * `POST /api/digest/summary` answers that same prompt and data with the
 * summary model, which the card names under the answer. The answer is held with the window it covers and shown only while that
 * window is the picked one; a re-read of the digest leaves it in place, nothing
 * stores it. Each part takes the composer's `ctx` first (history.js). */

'use strict';

import { api, qs } from '../shared/api.js';
import { addDays, copyText, fmtDay, modelName, renderMarkdown, todayISO } from '../shared/format.js';
import { fmtMinutes } from '../time/time-format.js';

// The server's window cap (src/tasks/digest.py MAX_WINDOW_DAYS).
const MAX_DAYS = 92;

// The card lists this many commented tasks; the copy carries more of them.
const COMMENT_ROWS = 5;

const PERIODS = [
  { key: '7', label: 'Last 7 days' },
  { key: '30', label: 'Last 30 days' },
  { key: 'custom', label: 'Custom' },
];

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

/** The window the picked period stands for, both ends local days. */
function windowOf(dg) {
  const to = todayISO();
  if (dg.period === 'custom') return { from: dg.from, to: dg.to };
  return { from: addDays(to, -(Number(dg.period) - 1)), to: to };
}

function plural(n, noun) { return n + ' ' + noun + (n === 1 ? '' : 's'); }

function has(d, key) { return d.sections.indexOf(key) >= 0; }

/** The plan's words in the line: the planned outcome, else the tangents alone.
 *  A plan that cannot be read is already said by *tasks unknown* when that is on. */
function planPart(d) {
  const p = d.plan;
  if (p.state !== 'ok') return d.tasks ? null : (has(d, 'plan') ? 'plan unknown' : 'tangents unknown');
  if (has(d, 'plan')) return p.done.length + ' of ' + p.planned + ' planned done';
  return plural(p.tangents.length, 'tangent');
}

/** The mails filed, saying so when only task-os's own filings are counted, or when the period
 *  starts before the day folder-explorer's full record does (a partial count, not unknown). */
function mailPart(m) {
  if (m.state !== 'ok') return 'mail unknown';
  // the non-breaking hyphen keeps a name on one line
  const note = m.partial_since ? ' (folder\u2011explorer from ' + fmtDay(m.partial_since) + ')' : '';
  return plural(m.total, 'mail') + ' filed' + (m.scope === 'own' ? ' through task\u2011os' : '') + note;
}

/** The calendar's scheduled time; "at least" while something could not be counted. */
function calendarPart(c) {
  if (c.state !== 'ok') return 'calendar unknown';
  return (c.minimum ? 'at least ' : '') + fmtMinutes(c.total_minutes) + ' scheduled';
}

/** One line of what the copy will carry: a section that is off has no word in it,
 *  and an unreadable source says unknown, never 0. */
function summary(d) {
  const parts = [];
  const t = d.tasks;
  if (t) {
    if (t.state === 'ok') parts.push(t.closed.length + ' closed', t.added.length + ' added');
    else parts.push('tasks unknown');
  }
  const c = d.comments;
  if (c) parts.push(c.state === 'ok' ? plural(c.total, 'comment') : 'comments unknown');
  const plan = d.plan ? planPart(d) : null;
  if (plan) parts.push(plan);
  if (d.folders && d.folders.state !== 'ok' && !t) parts.push('folders unknown');
  if (d.time) parts.push(d.time.state === 'ok' ? fmtMinutes(d.time.total_minutes) + ' tracked' : 'time unknown');
  if (d.mail) parts.push(mailPart(d.mail));
  if (d.calendar) parts.push(calendarPart(d.calendar));
  return parts.join(' · ');
}

/** The read digest has something to hand over: at least one section is on. */
function holdsAny(dg) { return !!dg.data && dg.data.sections.length > 0; }

/** Read the digest for the picked window; a newer read wins over a slower older one. */
export async function loadDigest(ctx) {
  const dg = ctx.st.digest;
  const w = windowOf(dg);
  const seq = ++dg.seq;
  dg.data = null;
  dg.error = null;
  renderDigest(ctx);
  try {
    const data = await api('/api/digest' + qs({ from: w.from, to: w.to }));
    if (seq !== dg.seq) return;
    dg.data = data;
    dg.canSummarize = !!data.summarize;
  } catch (err) {
    if (seq !== dg.seq) return;
    dg.error = (err && err.message) || 'the server did not answer';
  }
  renderDigest(ctx);
}

function periodPicker(ctx) {
  const dg = ctx.st.digest;
  const seg = el('div', 'segmented history-digest-period');
  seg.setAttribute('role', 'group');
  seg.setAttribute('aria-label', 'Digest period');
  PERIODS.forEach(function (p) {
    const b = el('button', 'segmented-item', p.label);
    b.type = 'button';
    b.dataset.value = p.key;
    b.dataset.track = 'history.digest-period';
    b.setAttribute('aria-pressed', String(p.key === dg.period));
    b.addEventListener('click', function () {
      if (dg.period === p.key) return;
      if (p.key === 'custom') { const w = windowOf(dg); dg.from = w.from; dg.to = w.to; }
      dg.period = p.key;
      loadDigest(ctx);
    });
    seg.appendChild(b);
  });
  return seg;
}

function dateField(ctx, label, key) {
  const dg = ctx.st.digest;
  const wrap = el('label', 'history-digest-date');
  wrap.appendChild(el('span', 'muted', label));
  const input = el('input', 'input-native');
  input.type = 'date';
  input.value = dg[key];
  input.max = todayISO();
  input.addEventListener('change', function () {
    if (!input.value) return;
    dg[key] = input.value;
    loadDigest(ctx);
  });
  wrap.appendChild(input);
  return wrap;
}

function status(dg) {
  if (dg.error) return el('p', 'history-digest-line history-digest-error', 'Could not read the digest: ' + dg.error);
  if (!dg.data) return el('p', 'history-digest-line muted', 'Reading the period…');
  if (!holdsAny(dg)) {
    return el('p', 'history-digest-line muted', 'Every section is off. Turn one on under Period digest in Settings.');
  }
  return el('p', 'history-digest-line', summary(dg.data));
}

/** Ask the local AI for the picked window; its outcome is kept with that window. */
async function summarize(ctx) {
  const dg = ctx.st.digest;
  const w = windowOf(dg);
  const answer = {
    from: w.from, to: w.to, sections: dg.data.sections.join(), busy: true, text: '', model: '', error: null,
  };
  dg.answer = answer;
  renderDigest(ctx);
  try {
    const out = await api('/api/digest/summary', { method: 'POST', body: { from: w.from, to: w.to } });
    answer.sections = out.sections.join();
    answer.text = out.summary;
    answer.model = out.model;
  } catch (err) {
    answer.error = (err && err.message) || 'the server did not answer';
  }
  answer.busy = false;
  renderDigest(ctx);
}

/** The AI's answer for the picked window, under the period it covers; null when there is none. */
function answerBlock(dg) {
  const a = dg.answer;
  const w = windowOf(dg);
  if (!a || a.from !== w.from || a.to !== w.to) return null;
  if (dg.data && a.sections !== dg.data.sections.join()) return null;
  const box = el('div', 'history-digest-answer');
  box.dataset.surface = 'history.digest-summary';
  box.dataset.state = a.busy ? 'loading' : a.error ? 'error' : 'ok';
  box.setAttribute('aria-live', 'polite');
  box.appendChild(el('h4', 'overline history-digest-title', 'Summary · ' + fmtDay(a.from) + ' – ' + fmtDay(a.to)));
  if (a.busy) {
    box.appendChild(el('p', 'history-digest-line muted', 'Summarizing… this can take a minute or two.'));
  } else if (a.error) {
    box.appendChild(el('p', 'history-digest-line history-digest-error', 'Could not summarize: ' + a.error));
  } else {
    const text = el('div', 'markdown history-digest-text');
    text.innerHTML = renderMarkdown(a.text);   // escapes everything it does not itself write
    box.appendChild(text);
    box.appendChild(el('p', 'history-digest-line history-digest-model muted', 'Written by ' + modelName(a.model)));
  }
  return box;
}

/** Summarize (only where this machine has AI set up) and Copy for AI. */
function actions(ctx) {
  const dg = ctx.st.digest;
  const box = el('div', 'history-digest-actions');
  if (dg.canSummarize) {
    const run = el('button', 'button-surface history-digest-summarize', 'Summarize');
    run.type = 'button';
    run.dataset.track = 'history.digest-summarize';
    run.disabled = !holdsAny(dg) || !!(dg.answer && dg.answer.busy);
    run.title = 'Asks the local AI with the same prompt and data that Copy for AI copies';
    run.addEventListener('click', function () { summarize(ctx); });
    box.appendChild(run);
  }
  const copy = el('button', 'button-surface history-digest-copy', 'Copy for AI');
  copy.type = 'button';
  copy.dataset.track = 'history.digest-copy';
  copy.disabled = !holdsAny(dg);
  copy.title = 'Copies a ready prompt and this period\'s data, to paste into any AI chat';
  copy.addEventListener('click', function () {
    if (!holdsAny(dg)) return;
    copyText(dg.data.prompt + '\n\n---\n\n' + dg.data.markdown, copy);
  });
  box.appendChild(copy);
  return box;
}

/** The tasks commented on, each with its count and latest comment; null when the
 *  period has none, the section is off, or it could not be read (the line says so). */
function commentsBlock(dg) {
  const c = dg.data && dg.data.comments;
  if (!c || c.state !== 'ok' || !c.rows.length) return null;
  const box = el('div', 'history-digest-comments');
  box.appendChild(el('h4', 'overline history-digest-title', 'Comments'));
  const list = el('ul', 'history-digest-comment-list');
  c.rows.slice(0, COMMENT_ROWS).forEach(function (row) {
    const item = el('li', 'history-digest-comment');
    const head = el('div', 'history-digest-comment-head');
    head.appendChild(el('span', 'history-digest-comment-task', row.title));
    head.appendChild(el('span', 'history-digest-comment-count muted', plural(row.count, 'comment')));
    item.append(head, el('p', 'history-digest-comment-latest muted', row.latest));
    list.appendChild(item);
  });
  box.appendChild(list);
  const more = c.rows.length - COMMENT_ROWS;
  if (more > 0) box.appendChild(el('p', 'history-digest-comment-more muted', 'and ' + plural(more, 'more task')));
  return box;
}

/** What the calendar section could not count, in the words the copy uses. */
function calendarGaps(c) {
  const gaps = [];
  if (c.recurring_not_counted) gaps.push(plural(c.recurring_not_counted, 'recurring event') + ' could not be expanded');
  if (c.unreadable) gaps.push(plural(c.unreadable, 'event') + ' could not be read');
  if (c.feed_starts) gaps.push('the calendar feed has nothing before ' + c.feed_starts);
  return gaps.length ? 'Not counted: ' + gaps.join('; ') + '. These hours are a minimum.' : null;
}

/** The notes under the calendar rows, each a sentence the copy also carries. */
function calendarNotes(c) {
  const notes = [];
  if (!c.rules) notes.push('No category rules are set in the config, so every event is Uncategorised.');
  if (!c.rows.length) notes.push('No scheduled events in the period.');
  else notes.push('Outside the working day (' + c.workday.label + '): ' + fmtMinutes(c.outside_workday_minutes));
  if (c.all_day) notes.push(plural(c.all_day, 'all-day event') + ', with no hours counted.');
  if (c.through) notes.push('Counted up to ' + fmtDay(c.through.slice(0, 10)) + ' ' + c.through.slice(11, 16) + '.');
  if (c.stale) notes.push('Read from the last copy of the calendar: ' + (c.stale_reason || 'it is due for a refresh') + '.');
  const gaps = calendarGaps(c);
  if (gaps) notes.push(gaps);
  return notes;
}

/** Calendar time: hours per category and each one's share of the working day; null when
 *  the section is off. An unreadable calendar says why here, since the line only says unknown. */
function calendarBlock(dg) {
  const c = dg.data && dg.data.calendar;
  if (!c) return null;
  const box = el('div', 'history-digest-calendar');
  box.dataset.state = c.state;
  box.appendChild(el('h4', 'overline history-digest-title', 'Calendar time'));
  if (c.state !== 'ok') {
    box.appendChild(el('p', 'history-digest-line muted', 'Unknown — ' + c.reason));
    return box;
  }
  const list = el('ul', 'history-digest-cal-list');
  c.rows.forEach(function (row) {
    const item = el('li', 'history-digest-cal-row');
    const share = row.share == null ? '' : ' · ' + Math.round(row.share * 100) + '% of the working day';
    item.appendChild(el('span', 'history-digest-cal-category', row.category));
    item.appendChild(el('span', 'history-digest-cal-hours muted', fmtMinutes(row.minutes) + share));
    list.appendChild(item);
  });
  if (c.rows.length) box.appendChild(list);
  calendarNotes(c).forEach(function (note) { box.appendChild(el('p', 'history-digest-cal-note muted', note)); });
  return box;
}

/** A section was switched: drop the answer written over the old set, and the held
 *  digest with it, so nothing can copy a section that is now off. */
export function forgetDigest(ctx) {
  ctx.st.digest.answer = null;
  ctx.st.digest.data = null;
  ctx.st.digest.seq += 1;
  renderDigest(ctx);
}

/** The digest card: period, the custom range when picked, the counts line, its actions,
 *  the AI's answer, the commented tasks and the calendar's hours. */
export function renderDigest(ctx) {
  const dg = ctx.st.digest;
  const host = ctx.els.digest;
  const parts = [el('h3', 'overline history-digest-title', 'Period digest'), periodPicker(ctx)];
  if (dg.period === 'custom') {
    const range = el('div', 'history-digest-range');
    const from = dateField(ctx, 'From', 'from');
    from.querySelector('input').dataset.track = 'history.digest-from';
    const to = dateField(ctx, 'To', 'to');
    to.querySelector('input').dataset.track = 'history.digest-to';
    range.append(from, to);
    range.appendChild(el('span', 'muted history-digest-cap', 'Up to ' + MAX_DAYS + ' days'));
    parts.push(range);
  }
  const foot = el('div', 'history-digest-foot');
  foot.appendChild(status(dg));
  foot.appendChild(actions(ctx));
  parts.push(foot);
  const answer = answerBlock(dg);
  if (answer) parts.push(answer);
  const comments = commentsBlock(dg);
  if (comments) parts.push(comments);
  const calendar = calendarBlock(dg);
  if (calendar) parts.push(calendar);
  host.dataset.state = dg.error ? 'error' : dg.data ? 'ok' : 'loading';
  host.replaceChildren.apply(host, parts);
}
