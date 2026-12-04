/* task-os — History's period digest: a period picker, one line saying what
 * the period holds, Copy for AI (prompt + Markdown data, one action) and, where
 * this machine has AI set up, Summarize.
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

import { api, qs } from '../../api.js';
import { addDays, copyText, fmtDay, modelName, renderMarkdown, todayISO } from '../../format.js';
import { fmtMinutes } from '../../time-format.js';

// The server's window cap (src/tasks/digest.py MAX_WINDOW_DAYS).
const MAX_DAYS = 92;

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

/** One line of what the copy will carry; an unreadable source says unknown, never 0. */
function summary(d) {
  const parts = [];
  const t = d.tasks;
  if (t.state === 'ok') parts.push(t.closed.length + ' closed', t.added.length + ' added');
  else parts.push('tasks unknown');
  if (d.plan.state === 'ok') parts.push(d.plan.done.length + ' of ' + d.plan.planned + ' planned done');
  parts.push(d.time.state === 'ok' ? fmtMinutes(d.time.total_minutes) + ' tracked' : 'time unknown');
  parts.push(d.mail.state === 'ok' ? plural(d.mail.total, 'mail') + ' filed' : 'mail unknown');
  return parts.join(' · ');
}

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
  return el('p', 'history-digest-line', summary(dg.data));
}

/** Ask the local AI for the picked window; its outcome is kept with that window. */
async function summarize(ctx) {
  const dg = ctx.st.digest;
  const w = windowOf(dg);
  const answer = { from: w.from, to: w.to, busy: true, text: '', model: '', error: null };
  dg.answer = answer;
  renderDigest(ctx);
  try {
    const out = await api('/api/digest/summary', { method: 'POST', body: { from: w.from, to: w.to } });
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
  const box = el('div', 'history-digest-answer');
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
    run.disabled = !dg.data || !!(dg.answer && dg.answer.busy);
    run.title = 'Asks the local AI with the same prompt and data that Copy for AI copies';
    run.addEventListener('click', function () { summarize(ctx); });
    box.appendChild(run);
  }
  const copy = el('button', 'button-surface history-digest-copy', 'Copy for AI');
  copy.type = 'button';
  copy.dataset.track = 'history.digest-copy';
  copy.disabled = !dg.data;
  copy.title = 'Copies a ready prompt and this period\'s data, to paste into any AI chat';
  copy.addEventListener('click', function () {
    if (!dg.data) return;
    copyText(dg.data.prompt + '\n\n---\n\n' + dg.data.markdown, copy);
  });
  box.appendChild(copy);
  return box;
}

/** The digest card: period, the custom range when picked, the counts line, its actions and the AI's answer. */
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
  host.dataset.state = dg.error ? 'error' : dg.data ? 'ok' : 'loading';
  host.replaceChildren.apply(host, parts);
}
