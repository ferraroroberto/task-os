/* task-os — voice quick-add: click the mic, watch the line fill in.
 *
 * `mountMic(button, hint, opts)` turns one button into a dictation control and
 * owns everything between the click and the transcript:
 *
 *   click  → mic + audio graph running        (`.is-recording`, a stop square)
 *   …while you speak, every `partial_interval_seconds`:
 *            the take so far → POST ?parse=0  → opts.onPartial(text)
 *   click  → the whole take → POST            (`.is-working`)
 *   answer → opts.onResult({text, parse})     (the caller settles the line)
 *
 * **Why the transcript can appear live without a streaming server.**
 * `app-launcher` gets live partials from a server-side session — chunk uploads,
 * an SSE stream, a `/finish` call — but all its session host actually does is
 * re-run the model over the *whole accumulated take* every second or so. The
 * session only exists because that app's audio arrives as webm and needs
 * ffmpeg server-side to become WAV. This app already encodes WAV **here**, so
 * the same effect needs no session, no chunk store, no SSE and no new route:
 * the page re-encodes its own growing buffer and re-posts it. parakeet answers
 * a short clip in a fraction of a second, which is what makes that affordable.
 *
 * **Why raw samples rather than a MediaRecorder blob.** A partial needs a
 * snapshot that decodes *mid-take*, and a container cut off mid-stream does not
 * reliably decode (iOS Safari's fragmented mp4 certainly does not). So the mic
 * is tapped through an AudioWorklet (`voice-worklet.js`) for Float32 blocks,
 * which have nothing to truncate — a complete WAV can be written from whatever
 * has arrived at any moment. `MediaRecorder` and `decodeAudioData` are gone
 * from the pipeline entirely; this is one decoding step *fewer* than the MediaRecorder path had.
 *
 * **Why the recording is re-encoded here at all.** Both transcription
 * endpoints decode WAV and refuse everything else — a probe against the live
 * ones took 200 for a 16 kHz WAV and 400 for both formats a browser can record
 * (webm/opus on Chrome, mp4/aac on iOS Safari); the hub answers webm with
 * `400 audio conversion failed`. Converting server-side would mean an ffmpeg
 * subprocess in the webapp. The re-encode is also where a quiet clip is lifted
 * (see `normalize`) — a transcription model answers near-silent audio with a
 * confident hallucination rather than an error, so level is a correctness
 * concern, not a nicety.
 *
 * Never a dead button: every way this can fail — no known hub address, no
 * transcription endpoint answering, a browser with no AudioWorklet, a page that
 * is not a secure context, a denied mic permission — leaves the button visible
 * and disabled with the reason in `hint`, which is the same sentence
 * `/api/status` gives the Settings card.
 */

'use strict';

import { api } from '../shared/api.js';
import { startPoll } from '../../_vendored/data/poll/poll.js';
import { attachRecWave } from '../../_vendored/controls/rec-wave/rec-wave.js';

/** What the models want, and what a phrase needs: mono speech, 16 kHz. */
const TARGET_RATE = 16000;
/** Below this a recording is a mis-tap, not a phrase. */
const MIN_SAMPLES = TARGET_RATE / 4;
/** How long a status verdict is reused before /api/status is asked again.
 *  The server caches its own probe for 15 s; this only keeps the dialog from
 *  re-asking on every open in one working minute. */
const STATUS_TTL_MS = 30000;
/** Used only when `/api/status` could not say — the install owns the cadence
 *  (`voice.partial_interval_seconds`), this is just a sane last resort. */
const FALLBACK_PARTIAL_MS = 1500;
/** Every pass re-uploads the *whole* take, so the uploads grow with it. That
 *  is affordable for a quick-add line and not for a mic somebody forgot was
 *  open, so past this the live transcript stops updating rather than posting a
 *  larger file every interval. Stopping still transcribes the whole take. */
const MAX_PARTIAL_SECONDS = 120;

/** The worklet, stamped with the same cache-busting hash this module carries.
 *  Every static asset shares one fleet hash (src/static_versioning.py), and
 *  `addModule()` takes a plain string that the import rewriter never sees — so
 *  the stamp is copied off this module's own URL rather than left off. The path
 *  is absolute because the bundled page serves this module from
 *  `/static/js-bundle/`, where a path relative to it would miss the worklet
 *  file (the worklet is a separate file the bundler never touches). */
const WORKLET_URL = new URL(
  '/static/js/voice/voice-worklet.js' + new URL(import.meta.url).search, import.meta.url,
).href;

let cached = null;      // {at: epoch ms, state: {enabled, reason, …}}

/** The install's voice state, at most once every STATUS_TTL_MS. */
async function voiceState() {
  if (cached && Date.now() - cached.at < STATUS_TTL_MS) return cached.state;
  let state;
  try {
    const st = await api('/api/status');
    state = st.voice || { enabled: false, reason: 'this install reports no voice status' };
  } catch (err) {
    // The status call itself failed: that is not "voice is off", it is "not
    // established" — say which, rather than blaming the transcription server.
    state = { enabled: false, reason: 'could not read the app status — ' + (err.message || 'unknown') };
  }
  cached = { at: Date.now(), state: state };
  return state;
}

/** What this browser cannot do, in the same sentence shape — or `null`. */
function browserBlocker() {
  if (!window.isSecureContext) return 'this page is not a secure context — the browser only allows a microphone over HTTPS or on localhost';
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return 'this browser exposes no microphone (navigator.mediaDevices)';
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return 'this browser has no Web Audio (AudioContext)';
  // `audioWorklet` is a getter on the prototype, so `in` is the check that
  // works without constructing a context just to ask.
  if (!('audioWorklet' in Ctx.prototype) || typeof window.AudioWorkletNode === 'undefined') {
    return 'this browser has no AudioWorklet, which is how the microphone is read';
  }
  return null;
}

// ------------------------------------------------------------ WAV encoding

/** Downsample by averaging each output sample's whole input window.
 *  Picking every Nth sample instead would alias 48 kHz speech audibly; a box
 *  filter is crude but it is a filter, and it is 8 lines. */
function resample(samples, from, to) {
  if (from === to) return samples;
  const ratio = from / to;
  const out = new Float32Array(Math.floor(samples.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(samples.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = start; j < end; j++) sum += samples[j];
    out[i] = end > start ? sum / (end - start) : 0;
  }
  return out;
}

/** Bring a quiet recording up to a level the model can actually read.
 *
 * Transcription does not fail on quiet audio, it *invents*: fed a −35 dBFS clip
 * whisper answered "Thank you." with complete confidence, which is far worse
 * than an error. That level is not hypothetical — the browser's own capture
 * chain (AGC + noise suppression) delivered exactly it during the live walk of
 * this feature, and a phone held at arm's length is the same situation.
 *
 * Peak normalisation, with two guards: nothing below `SILENCE` is touched (an
 * empty room must stay empty rather than become amplified hiss, so "nothing
 * was heard" can still be said honestly), and the gain is capped so a genuinely
 * near-silent clip is lifted, not detonated.
 */
const SILENCE = 0.002;
const MAX_GAIN = 30;
const TARGET_PEAK = 0.97;

function normalize(samples) {
  let peak = 0;
  for (let i = 0; i < samples.length; i++) {
    const v = Math.abs(samples[i]);
    if (v > peak) peak = v;
  }
  if (peak < SILENCE || peak >= TARGET_PEAK) return samples;
  const gain = Math.min(TARGET_PEAK / peak, MAX_GAIN);
  for (let i = 0; i < samples.length; i++) samples[i] *= gain;
  return samples;
}

/** A 16-bit PCM WAV file (44-byte canonical header + samples). */
function encodeWav(samples, rate) {
  const bytes = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(bytes);
  const ascii = function (offset, text) {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i));
  };
  ascii(0, 'RIFF');
  view.setUint32(4, 36 + samples.length * 2, true);
  ascii(8, 'WAVEfmt ');
  view.setUint32(16, 16, true);          // PCM header size
  view.setUint16(20, 1, true);           // format: PCM
  view.setUint16(22, 1, true);           // channels: mono
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);    // byte rate (mono, 2 bytes/sample)
  view.setUint16(32, 2, true);           // block align
  view.setUint16(34, 16, true);          // bits per sample
  ascii(36, 'data');
  view.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([bytes], { type: 'audio/wav' });
}

/** The blocks captured so far → one 16 kHz mono WAV, or `null` when the take
 *  is still shorter than a phrase. Called both mid-recording (a partial) and
 *  at the end (the take), which is the whole point of holding samples rather
 *  than a recording: any prefix of them is a complete file. */
export function encodeSnapshot(blocks, rate) {
  let total = 0;
  for (let i = 0; i < blocks.length; i++) total += blocks[i].length;
  const flat = new Float32Array(total);
  let at = 0;
  for (let i = 0; i < blocks.length; i++) { flat.set(blocks[i], at); at += blocks[i].length; }
  const samples = resample(flat, rate, TARGET_RATE);
  if (samples.length < MIN_SAMPLES) return null;      // a tap, not a phrase
  return encodeWav(normalize(samples), TARGET_RATE);
}

// ------------------------------------------------------------- the button

/** What the hint says while the mic is open. Deliberately **not** a running
 *  elapsed-time counter: story screenshots have to be byte-identical across
 *  two runs of one commit (docs/validation.md), and a live clock cannot be.
 *  The red pulsing stop square is what says "recording"; this says how to end
 *  it. */
const LISTENING = 'Listening… click the button to stop.';

// The waveform reads the worklet tap's own blocks rather than a second
// AnalyserNode: a take then holds exactly one AudioContext, and the strip shows
// the very samples that will be transcribed.
const WAVE_WINDOW = 512;
const WAVE_BARS = 12;
const WAVE_GAIN = 2.5;       // speech peaks sit well under full scale

/** The `source` seam `attachRecWave` accepts, backed by `m.blocks`. */
function tapLevelSource(m) {
  return {
    // state-literal-exempt: AudioContext.state is the browser's own enum, not a task-os lifecycle
    get running() { return !!m.ctx && m.ctx.state === 'running' && m.captured > 0; },
    connect: function () { /* the tap already owns the stream */ },
    close: function () { /* the recorder owns the context */ },
    read: function (bars) {
      if (!this.running) return null;
      const tail = new Float32Array(Math.min(WAVE_WINDOW, m.captured));
      let at = tail.length;
      for (let i = m.blocks.length - 1; i >= 0 && at > 0; i -= 1) {
        const block = m.blocks[i];
        const take = Math.min(block.length, at);
        at -= take;
        tail.set(block.subarray(block.length - take), at);
      }
      const slice = Math.max(1, Math.floor(tail.length / bars));
      let sumSquares = 0;
      const levels = [];
      for (let b = 0; b < bars; b += 1) {
        let peak = 0;
        for (let j = b * slice; j < (b + 1) * slice && j < tail.length; j += 1) {
          peak = Math.max(peak, Math.abs(tail[j]));
        }
        levels.push(Math.min(1, peak * WAVE_GAIN));
      }
      for (let i = 0; i < tail.length; i += 1) sumSquares += tail[i] * tail[i];
      return { rms: Math.sqrt(sumSquares / tail.length), levels: levels };
    },
  };
}

/**
 * Wire one click-to-toggle mic button.
 * @param {HTMLButtonElement} btn   the `.quick-add-mic` button
 * @param {HTMLElement} hint        where the off-reason (and, while recording,
 *                                  how to stop) is spelled out
 * @param {{onResult: (r: {text: string, parse: object}) => void,
 *          onPartial: (text: string) => void,
 *          onStart: () => void,
 *          onError: (message: string) => void,
 *          isLive?: () => boolean}} opts  `isLive` answers "is the surface
 *          holding this button still open" — a recording whose dialog has
 *          gone is dropped rather than uploaded.
 * @returns {{refresh: () => Promise<void>, cancel: () => void}}
 */
export function mountMic(btn, hint, opts) {
  // One button's whole recording state; every helper below takes it first.
  const m = {
    btn: btn,
    hint: hint,
    opts: opts,
    glyph: btn.querySelector('use'),
    ctx: null,              // AudioContext, alive only while recording
    stream: null,           // the granted MediaStream
    node: null,             // the worklet tap
    stopWave: null,         // detaches the rec-wave strip
    blocks: [],             // every Float32Array the tap has handed over
    captured: 0,            // samples in `blocks`, the snapshot's version
    recording: false,
    busy: false,            // the final clip is being encoded / transcribed
    ready: false,           // the install + this browser can actually record
    partialMs: FALLBACK_PARTIAL_MS,   // 0 = no live transcript
    poller: null,           // the partial poll: one pass at a time, none while the tab is hidden
    inFlight: null,         // the AbortController of the partial in flight
    lastSent: 0,            // `captured` at the last partial post
    shown: 0,               // `captured` behind the transcript on screen
    // Set by `cancel()` — the surface closed while the mic was open. The flag
    // alone is not enough, because the two things that end a recording race:
    // closing the dialog can reach the button's own handlers before the dialog's
    // close handler calls `cancel()`. `opts.isLive` is the caller's own answer
    // to "is this control still on screen and wanted", so the two guards
    // together cover either order.
    abandoned: false,
    live: opts.isLive || function () { return true; },
    onPartial: opts.onPartial || function () {},
    onStart: opts.onStart || function () {},
  };

  // One click toggles. Space and Enter reach this natively through the
  // button, which is why no bespoke key handling is needed.
  btn.addEventListener('click', function (ev) {
    ev.preventDefault();
    if (m.recording) stop(m); else start(m);
  });

  // Until the first `refresh()` answers, the button is off with no claim
  // either way — an unasked question is not a reason.
  btn.disabled = true;
  btn.title = 'Checking the transcription server…';
  hint.hidden = true;

  return {
    refresh: function () { return refresh(m); },
    cancel: function () { cancel(m); },
  };
}

function setHint(m, text) {
  m.hint.textContent = text || '';
  m.hint.hidden = !text;
}

/** The standing "voice cannot record here, and this is why" state. Only
 *  this disables the button — the elapsed-time hint must never look like a
 *  reason, so it goes through `setHint` instead. */
function say(m, reason) {
  setHint(m, reason ? 'Voice off — ' + reason : '');
  m.btn.disabled = !!reason;
  m.btn.title = reason ? 'Voice off — ' + reason : 'Dictate (click to start)';
}

/** Ask the install (cached) and this browser what voice can do here. */
async function refresh(m) {
  const blocked = browserBlocker();
  if (blocked) { m.ready = false; say(m, blocked); return; }
  const state = await voiceState();
  m.ready = !!state.enabled;
  // A cadence the install did not state is not a reason to hardcode one
  // silently — but it is also not worth failing over, so the fallback is
  // used and stays a constant with a name.
  m.partialMs = typeof state.partial_interval_seconds === 'number'
    ? Math.round(state.partial_interval_seconds * 1000)
    : FALLBACK_PARTIAL_MS;
  say(m, m.ready ? null : (state.reason || 'unknown'));
}

function setState(m, cls) {
  const btn = m.btn;
  btn.classList.toggle('is-recording', cls === 'recording');
  btn.classList.toggle('is-working', cls === 'working');
  if (m.glyph) m.glyph.setAttribute('href', cls === 'recording' ? '#i-square' : '#i-mic');
  btn.setAttribute('aria-pressed', cls === 'recording' ? 'true' : 'false');
  const label = cls === 'recording' ? 'Stop recording'
    : cls === 'working' ? 'Transcribing…' : 'Dictate (click to start)';
  btn.setAttribute('aria-label', label);
  if (cls !== 'working') btn.title = label;
}

/** Tear the audio graph down and release the microphone. Idempotent. */
function release(m) {
  if (m.poller) { m.poller.stop(); m.poller = null; }
  if (m.stopWave) { m.stopWave(); m.stopWave = null; }
  if (m.node) { try { m.node.port.onmessage = null; m.node.disconnect(); } catch (_) { /* already gone */ } }
  if (m.stream) m.stream.getTracks().forEach(function (t) { t.stop(); });
  if (m.ctx && m.ctx.close) { try { m.ctx.close(); } catch (_) { /* already closed */ } }
  m.node = null; m.stream = null; m.ctx = null;
  m.recording = false;
}

/** One POST of the current take. `parse` is false for a partial. */
async function post(m, wav, parse) {
  const control = new AbortController();
  if (!parse) m.inFlight = control;
  try {
    const res = await fetch('/api/transcribe' + (parse ? '' : '?parse=0'), {
      method: 'POST', body: wav, cache: 'no-store', credentials: 'same-origin',
      headers: { 'Content-Type': 'audio/wav' }, signal: control.signal,
    });
    const body = await res.json().catch(function () { return null; });
    if (!res.ok) {
      const e = (body && body.error) || {};
      const err = new Error(e.message || ('Transcription failed (HTTP ' + res.status + ')'));
      err.reported = true;
      throw err;
    }
    return body;
  } finally {
    if (m.inFlight === control) m.inFlight = null;
  }
}

/** One rolling pass: the take so far, transcribed, shown on the line.
 *
 *  Three guards, the same ones `voice-transcriber`'s rolling worker uses:
 *  never overlap two passes, never re-transcribe audio that has not grown,
 *  and never post less than a phrase. A pass that fails is simply skipped —
 *  the final transcript on stop is the source of truth, and shouting about
 *  a dropped partial would be noise mid-sentence. */
async function partial(m) {
  if (!m.recording || m.inFlight || m.captured === m.lastSent) return;
  if (m.captured > MAX_PARTIAL_SECONDS * m.ctx.sampleRate) {
    if (m.poller) { m.poller.stop(); m.poller = null; }
    return;
  }
  const version = m.captured;
  const wav = encodeSnapshot(m.blocks, m.ctx.sampleRate);
  if (!wav) return;
  m.lastSent = version;
  let body;
  try {
    body = await post(m, wav, false);
  } catch (_) {
    return;                      // a dropped partial costs nothing
  }
  // Late answers are dropped rather than allowed to walk the line backwards:
  // a slow pass can land after a newer, longer one.
  if (!m.recording || m.abandoned || !m.live() || version < m.shown) return;
  if (body && typeof body.text === 'string' && body.text) {
    m.shown = version;
    m.onPartial(body.text);
  }
}

/** Open the microphone and the worklet tap; `false` when either refused
 *  (the reason is already on the button). */
async function openTap(m) {
  try {
    // `channelCount: 1` here and on the node below: a phone's second channel
    // is the same voice twice, and asking the graph to downmix is cheaper
    // and more correct than averaging afterwards.
    m.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
  } catch (err) {
    // A refused microphone is a standing state, not a one-off toast: the
    // button has to stop claiming it can record.
    release(m);
    m.ready = false;
    say(m, 'the browser refused the microphone — ' + (err.message || err.name || 'permission denied'));
    return false;
  }
  const Ctx = window.AudioContext || window.webkitAudioContext;
  m.ctx = new Ctx();
  try {
    await m.ctx.audioWorklet.addModule(WORKLET_URL);
    m.node = new AudioWorkletNode(m.ctx, 'voice-tap', {
      numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1],
      channelCount: 1, channelCountMode: 'explicit',
    });
  } catch (err) {
    release(m);
    m.ready = false;
    say(m, 'the microphone tap would not load — ' + (err.message || err.name || 'AudioWorklet failed'));
    return false;
  }
  return true;
}

async function start(m) {
  if (m.recording || m.busy || !m.ready) return;
  m.abandoned = false;
  m.blocks = []; m.captured = 0; m.lastSent = 0; m.shown = 0;
  if (!(await openTap(m))) return;
  if (m.abandoned) { release(m); return; }     // cancelled while the mic opened
  const ctx = m.ctx;
  m.node.port.onmessage = function (ev) { m.blocks.push(ev.data); m.captured += ev.data.length; };
  // The graph is pull-based: a node nothing downstream listens to is not
  // guaranteed to be run at all. A muted gain into the destination is the
  // cheapest way to make the tap unambiguously live without putting the
  // microphone through the speakers.
  const muted = ctx.createGain();
  muted.gain.value = 0;
  ctx.createMediaStreamSource(m.stream).connect(m.node);
  m.node.connect(muted).connect(ctx.destination);
  // A context constructed after an `await` is past the click's synchronous
  // window, and an autoplay policy can hand it back suspended — in which
  // case nothing is pulled through the graph and the tap never fires.
  if (ctx.state === 'suspended' && ctx.resume) { try { await ctx.resume(); } catch (_) { /* best effort */ } }

  m.recording = true;
  setState(m, 'recording');
  setHint(m, LISTENING);
  // The strip is a courtesy: a take that cannot draw one still records.
  const host = m.btn.querySelector('.quick-add-mic-glyph');
  if (host) {
    try {
      m.stopWave = attachRecWave(host, m.stream, { source: tapLevelSource(m), bars: WAVE_BARS, height: 20 });
    } catch (err) {
      console.info('[voice] waveform not shown', err);
    }
  }
  // Faster than the 2 s floor on purpose: it runs only while this take records.
  if (m.partialMs > 0) {
    m.poller = startPoll(function () { return partial(m); }, m.partialMs,
      { activeWhile: function () { return m.recording; } });
  }
  m.onStart();
}

async function stop(m) {
  if (!m.recording) return;
  const rate = m.ctx.sampleRate;
  const wav = encodeSnapshot(m.blocks, rate);
  if (m.inFlight) m.inFlight.abort();          // the take is over; the partial is moot
  release(m);
  setHint(m, '');
  // Nothing is uploaded for a recording that was walked away from.
  if (m.abandoned || !m.live()) { setState(m, ''); return; }
  if (!wav) { setState(m, ''); m.opts.onError('Too short — say a little more'); return; }
  m.busy = true;
  setState(m, 'working');
  m.btn.disabled = true;
  try {
    const body = await post(m, wav, true);
    if (m.abandoned || !m.live()) return;
    if (!body || !body.text) { m.opts.onError('Nothing was heard — try again closer to the mic'); return; }
    m.opts.onResult(body);
  } catch (err) {
    // The endpoint just told us something the cached status does not know
    // yet — drop it so the next open re-probes rather than showing "on".
    cached = null;
    m.opts.onError(err.message || 'Could not transcribe the recording');
    refresh(m);
  } finally {
    m.busy = false;
    setState(m, '');
    m.btn.disabled = !m.ready;
  }
}

/** The surface closed: abandon the take, upload nothing, say nothing. */
function cancel(m) {
  m.abandoned = true;
  if (m.inFlight) m.inFlight.abort();
  release(m);
  setHint(m, '');
  setState(m, '');
  if (!m.busy) m.btn.disabled = !m.ready;
}
