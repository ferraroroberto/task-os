"""``js/app/snapshot.js``: the saved boot read the next launch paints first.

Hand-kept JS the unit tier loads under node over an in-memory Storage. What must
hold: a read comes back only for the build that wrote it and only well-formed,
the key names the day and the exact list request, and a failing write never
leaves an older read behind to be drawn as if current.
"""

from __future__ import annotations

from pathlib import Path

from tests.fixtures.node_js import call_js, requires_node

MODULE = Path(__file__).resolve().parents[2] / "app" / "webapp" / "static" / "js" / "app" / "snapshot.js"

pytestmark = requires_node

# Each call is a scenario script body; it sees ``mod`` and a fake ``store``.
RUNNER = """
const mod = await import(process.argv[1]);
function makeStore(opts = {}) {
  const m = new Map();
  return {
    getItem: (k) => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => { if (opts.full) throw new Error('QuotaExceededError'); m.set(k, v); },
    removeItem: (k) => { m.delete(k); },
    raw: m,
  };
}
const DATA = { viewer: 'me', members: [{ id: 'me', name: 'Me' }], onPc: true, people: [], projects: [],
  tree: [{ id: 1 }], items: [{ id: 1 }], total: 3, calendar: null };
let input = '';
for await (const chunk of process.stdin) input += chunk;
const out = JSON.parse(input).map(([body]) => (new Function('mod', 'makeStore', 'DATA', body))(mod, makeStore, DATA));
process.stdout.write(JSON.stringify(out));
"""


def _run(*bodies: str) -> list:
    return call_js(MODULE, RUNNER, [[b] for b in bodies])


def test_a_saved_read_comes_back_for_the_build_that_wrote_it_only() -> None:
    same, other, unstamped = _run(
        "const s = makeStore(); mod.saveSnapshot(s, 'abc', 'k', DATA);"
        " const r = mod.readSnapshot(s, 'abc'); return [r.key, r.items.length, r.viewer];",
        "const s = makeStore(); mod.saveSnapshot(s, 'abc', 'k', DATA); return mod.readSnapshot(s, 'def');",
        "const s = makeStore(); mod.saveSnapshot(s, '', 'k', DATA); return mod.readSnapshot(s, '') !== null;",
    )
    assert same == ["k", 1, "me"]
    assert other is None
    assert unstamped is True


def test_a_missing_corrupt_or_empty_read_is_nothing_to_paint() -> None:
    absent, corrupt, empty, shapeless = _run(
        "return mod.readSnapshot(makeStore(), 'a');",
        "const s = makeStore(); s.setItem('task-os.snapshot', '{not json'); return mod.readSnapshot(s, 'a');",
        "const s = makeStore(); mod.saveSnapshot(s, 'a', 'k', Object.assign({}, DATA, { total: 0 }));"
        " return mod.readSnapshot(s, 'a');",
        "const s = makeStore(); s.setItem('task-os.snapshot', JSON.stringify({ stamp: 'a', items: 5 }));"
        " return mod.readSnapshot(s, 'a');",
    )
    assert absent is None and corrupt is None and empty is None and shapeless is None


def test_no_storage_is_a_quiet_no_op() -> None:
    saved, read = _run(
        "return mod.saveSnapshot(null, 'a', 'k', DATA);",
        "return mod.readSnapshot(null, 'a');",
    )
    assert saved is False and read is None


def test_a_failed_or_oversized_write_drops_the_older_read() -> None:
    quota, big, kept = _run(
        "const s = makeStore(); mod.saveSnapshot(s, 'a', 'k1', DATA);"
        " const full = makeStore({ full: true }); full.raw.set('task-os.snapshot', 'stale');"
        " const ok = mod.saveSnapshot(full, 'a', 'k2', DATA); return [ok, full.raw.has('task-os.snapshot')];",
        "const s = makeStore(); mod.saveSnapshot(s, 'a', 'k1', DATA);"
        " const huge = Object.assign({}, DATA, { items: new Array(300000).fill({ title: 'padding padding' }) });"
        " const ok = mod.saveSnapshot(s, 'a', 'k2', huge); return [ok, s.raw.has('task-os.snapshot')];",
        "const s = makeStore(); return [mod.saveSnapshot(s, 'a', 'k', DATA), s.raw.has('task-os.snapshot')];",
    )
    assert quota == [False, False]
    assert big == [False, False]
    assert kept == [True, True]


def test_the_key_names_the_day_and_the_exact_list_request() -> None:
    a, b, c, same = _run(
        "return mod.snapshotKey({ owner: 'me', status: ['todo'] }, '2026-12-02');",
        "return mod.snapshotKey({ owner: 'me', status: ['todo'] }, '2026-12-03');",
        "return mod.snapshotKey({ owner: 'sam', status: ['todo'] }, '2026-12-02');",
        "return mod.snapshotKey({ owner: 'me', status: ['todo'], q: undefined }, '2026-12-02');",
    )
    assert len({a, b, c}) == 3
    assert same == a  # an undefined parameter is no parameter


def test_the_build_stamp_is_the_v_on_the_module_url() -> None:
    stamped, bare, junk = _run(
        "return mod.buildStamp('http://x/static/js/app/snapshot.js?v=abc123');",
        "return mod.buildStamp('http://x/static/js/app/snapshot.js');",
        "return mod.buildStamp('not a url');",
    )
    assert (stamped, bare, junk) == ("abc123", "", "")


def test_clearing_removes_the_read() -> None:
    (gone,) = _run(
        "const s = makeStore(); mod.saveSnapshot(s, 'a', 'k', DATA); mod.clearSnapshot(s);"
        " return [mod.readSnapshot(s, 'a'), mod.clearSnapshot(null) === undefined];",
    )
    assert gone == [None, True]
