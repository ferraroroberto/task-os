"""Run every enabled gate ratchet, in stage order, on any OS -- one pass/fail.

    python scripts/run_ratchets.py                              # the ratchet stages
    python scripts/run_ratchets.py --tests python -m pytest -q  # + the runtime write probe around the tests
    python scripts/run_ratchets.py --files src/app.py           # per-file stages on the named files only

Reads `.fleet.toml` beside `scripts/` and runs each `[<name>_ratchet]` table
with `enabled = true` through its `scripts/<name>_ratchet.py`. With `--tests`,
everything after it is the test command: the runtime write ratchet's
`--snapshot` is taken before it and `--probe` after it, so a file the tests
leave under a code folder fails the run (the same bracket the scaffold's own
gate draws). Without `--tests` the probe is reported as OFF, never as clean.

With `--files`, only the enabled per-file stages (static's ruff part, comment,
structure, conventions, glossary) run, in this process, on the named files: a
file at or under its own baseline entries passes. Each new hit prints as
`file:line rule message`, then one `PER_FILE=pass|fail|unknown` line. It is
the quick answer right after an edit; the gate still runs every stage, and the
whole-tree checks (duplicates, cross-module state rules, request budget, test
value, runtime write) run only there.

Exit codes (a state is never folded into a pass):

  0  every enabled stage passed
  1  a stage found a new hit, or the test command failed
  2  a configuration error, or no ratchet is enabled at all
  3  NOT CONFIRMED: a stage could not establish its result (its own exit 3, a
     script missing beside this one, a stage that could not start or timed out)

`--files` exits 0 (`PER_FILE=pass`), 1 (`fail`), 2 (`unknown`: `.fleet.toml`
unusable) or 3 (`unknown`: a stage could not answer for a file).

Copied into adopters by scripts/adopt_ratchets.py; stdlib-only, Python 3.11+.
Procedure: docs/adopting-ratchets.md in project-scaffolding.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any

REPO_ROOT = next((p for p in Path(__file__).resolve().parents if (p / ".fleet.toml").is_file()), Path(__file__).resolve().parent.parent)
#: Where a repo keeps the ratchet scripts: flat in `scripts/`, or in `scripts/ratchets/` where the scaffold files them.
SCRIPT_FOLDERS = ("scripts", "scripts/ratchets")
#: Gate stage order: the cheap whole-tree checks first, the runtime write ratchet last.
STAGES = ("static", "comment", "docs", "structure", "instruction", "doc_refs",
          "dead_code", "conventions", "runtime_write", "usage_track", "ux_surface", "design_lint", "request_budget",
          "windows_only", "probe_fake", "port_host", "install_standard", "clean_tree",
          "personal_data", "glossary", "unknown_state", "start_here", "security")
#: The stages `--files` runs: each can judge one file from that file's own baseline entries.
PER_FILE_STAGES = ("static", "comment", "structure", "conventions", "glossary")
STAGE_TIMEOUT_S = 1800
EXIT_PASS, EXIT_FAIL, EXIT_CONFIG, EXIT_NOT_CONFIRMED = 0, 1, 2, 3
STATE = {EXIT_PASS: "PASS", EXIT_FAIL: "FAIL", EXIT_CONFIG: "CONFIG ERROR", EXIT_NOT_CONFIRMED: "NOT CONFIRMED"}
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def enabled_stages(root: Path) -> list[str]:
    """Stage names whose table says `enabled = true`; raises ValueError on an unusable file."""
    path = root / ".fleet.toml"
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path} is not valid TOML: {exc}") from exc
    return [s for s in STAGES if isinstance(data.get(f"{s}_ratchet"), dict)
            and data[f"{s}_ratchet"].get("enabled") is True]


def run_step(label: str, cmd: list[str], root: Path, timeout: float) -> int:
    """Run one step with its output streaming through; an unstartable or hung step is exit 3."""
    print(f"\n>> {label}", flush=True)
    try:
        code = subprocess.run(cmd, cwd=root, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW,
                              timeout=timeout, check=False).returncode
    except OSError as exc:
        print(f"{label}: could not start: {exc}")
        code = EXIT_NOT_CONFIRMED
    except subprocess.TimeoutExpired:
        print(f"{label}: still running after {timeout:.0f}s -- stopped")
        code = EXIT_NOT_CONFIRMED
    print(f"[{STATE.get(code, f'exit {code}')}] {label}", flush=True)
    return code


def stage(root: Path, name: str, *extra: str) -> int:
    candidates = [root / folder / f"{name}_ratchet.py" for folder in SCRIPT_FOLDERS]
    script = next((c for c in candidates if c.is_file()), candidates[0])
    label = f"{name.replace('_', ' ')} ratchet" + (f" {extra[0]}" if extra else "")
    if not script.is_file():
        print(f"\n>> {label}\n{label}: scripts/{script.name} is missing though [{name}_ratchet] is enabled")
        print(f"[NOT CONFIRMED] {label}")
        return EXIT_NOT_CONFIRMED
    return run_step(label, [sys.executable, str(script), *extra], root, STAGE_TIMEOUT_S)


def worst(codes: list[int]) -> int:
    """A new hit outranks a config error, which outranks an unknown; anything else is a failure."""
    for code in (EXIT_FAIL, EXIT_CONFIG, EXIT_NOT_CONFIRMED):
        if code in codes:
            return code
    return EXIT_PASS if all(c == EXIT_PASS for c in codes) else EXIT_FAIL


def run(root: Path, tests: list[str] | None, tests_timeout: float) -> int:
    try:
        stages = enabled_stages(root)
    except ValueError as exc:
        print(f"run ratchets: CONFIG ERROR: {exc}")
        return EXIT_CONFIG
    if not stages:
        print("run ratchets: CONFIG ERROR: no [<name>_ratchet] table has enabled = true in .fleet.toml")
        return EXIT_CONFIG
    results: list[tuple[str, int]] = [(s, stage(root, s)) for s in stages]
    probe = "runtime_write" in stages
    if tests:
        if probe:
            fd, snap = tempfile.mkstemp(prefix="runtime-write-snapshot-", suffix=".json")
            os.close(fd)
            try:
                results.append(("runtime write snapshot", stage(root, "runtime_write", "--snapshot", snap)))
                results.append(("tests", run_step("tests: " + " ".join(tests), tests, root, tests_timeout)))
                results.append(("runtime write probe", stage(root, "runtime_write", "--probe", snap)))
            finally:
                Path(snap).unlink(missing_ok=True)
        else:
            results.append(("tests", run_step("tests: " + " ".join(tests), tests, root, tests_timeout)))
    elif probe:
        print("\n[OFF] runtime write probe -- no --tests command given, so the test run was not checked")
    print("\nsummary:")
    for name, code in results:
        print(f"  {STATE.get(code, f'exit {code}'):<13} {name}")
    final = worst([c for _, c in results])
    print(f"run ratchets: {STATE.get(final, 'FAIL')}")
    return final


# ---------------------------------------------------------------- per file

class Unknown(RuntimeError):
    """A per-file stage could not answer, so its result is unknown, never a pass."""


@dataclass(frozen=True)
class Hit:
    path: str
    line: int
    rule: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line} {self.rule} {self.message}"


def _sibling(name: str) -> ModuleType:
    """A ratchet module beside this script, loaded once; `Unknown` when it or one of its siblings is missing."""
    try:
        if __package__:  # imported as a package member (the tests)
            return importlib.import_module(f"{__package__}.{name}")
        if name in sys.modules:
            return sys.modules[name]
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
        if spec is None or spec.loader is None:
            raise ImportError(f"no loader for {name}.py")
        module = sys.modules[name] = importlib.util.module_from_spec(spec)  # a dataclass resolves its module by name
        spec.loader.exec_module(module)
        return module
    except SystemExit as exc:  # the module's own sibling is missing; it printed which
        sys.modules.pop(name, None)
        raise Unknown(f"scripts/{name}.py could not load its siblings") from exc
    except (ImportError, OSError, SyntaxError) as exc:
        sys.modules.pop(name, None)
        raise Unknown(f"scripts/{name}.py could not be loaded: {exc}") from exc


def _baseline_file(root: Path, configured: str, default: str) -> Path:
    """The committed baseline, read where it is: per-file mode never moves a legacy copy into `.ratchets/`."""
    path = root / configured
    if not path.is_file() and configured == default:
        legacy = root / _sibling("ratchet_baseline").legacy_of(default)
        path = legacy if legacy.is_file() else path
    if not path.is_file():
        raise Unknown(f"baseline {configured} is missing -- the stage's --init writes it")
    return path


def _read(root: Path, path: str) -> bytes | None:
    """The file's bytes; None when it is not a file on disk (deleted, or a folder): nothing to check."""
    full = root / path
    try:
        return full.read_bytes() if full.is_file() else None
    except OSError as exc:
        raise Unknown(f"{path}: cannot be read: {exc}") from exc


def _def_line(raw: bytes, key: str) -> int:
    """The line a `fn:` finding's function is defined on, found by its name; 1 when it cannot be placed."""
    if not key.startswith("fn:"):
        return 1
    path, qualname = key.removeprefix("fn:").rsplit(":", 1)
    name = re.escape(qualname.split("~")[0].rsplit(".", 1)[-1])
    text = raw.decode("utf-8", "replace")
    pattern = (rf"^[ \t]*(?:async[ \t]+)?def[ \t]+{name}\b" if path.endswith(".py")
               else rf"\bfunction[ \t]*\*?[ \t]*{name}\b|^[ \t]*(?:async[ \t]+)?{name}[ \t]*[(=:]")
    found = re.search(pattern, text, re.M)
    return text.count("\n", 0, found.start()) + 1 if found else 1


def _structure(root: Path, paths: list[str], mod: ModuleType) -> list[Hit]:
    cfg, vendored = mod.load_config(root)
    if cfg is None:
        return []
    baseline = mod.read_baseline(_baseline_file(root, cfg.baseline, mod.DEFAULT_BASELINE))
    hits: list[Hit] = []
    measured: list[str] = []
    for path in paths:
        raw = _read(root, path)
        if raw is None or not mod.in_scope(path, cfg, vendored) or mod.is_generated(raw):
            continue
        measured.append(path)
        hits += [Hit(path, _def_line(raw, f.key), f"structure:{f.key.split(':', 1)[0]}", f"{f.detail} -- {f.advice}")
                 for f in mod.measure_file(path, raw, cfg) if f.value > baseline.get(f.key, 0)]
    return hits + _structure_dirs(root, measured, cfg, vendored, baseline, mod)


def _structure_dirs(root: Path, measured: list[str], cfg: Any, vendored: tuple[str, ...],
                    baseline: dict[str, int], mod: ModuleType) -> list[Hit]:
    """The module count of each folder an edited file sits in, so a new module in a full folder fails at once."""
    folders = {str(PurePosixPath(p).parent): p for p in sorted(measured, reverse=True)}  # folder -> first edited file
    if not folders:
        return []
    members = []
    for path in sorted(set(mod.tracked_files(root)) | set(measured)):
        if str(PurePosixPath(path).parent) in folders and mod.in_scope(path, cfg, vendored):
            raw = _read(root, path)
            members += [path] if raw is not None and not mod.is_generated(raw) else []
    return [Hit(folders[f.key.removeprefix("dir:")], 1, "structure:dir", f"{f.detail} -- {f.advice}")
            for f in mod.dir_findings(members, cfg.max_dir_modules) if f.value > baseline.get(f.key, 0)]


def _comment(root: Path, paths: list[str], mod: ModuleType) -> list[Hit]:
    cfg, vendored = mod.load_config(root)
    if cfg is None:
        return []
    baseline = mod.read_baseline(_baseline_file(root, cfg.baseline, mod.DEFAULT_BASELINE))
    hits: list[Hit] = []
    for path in paths:
        raw = _read(root, path) if mod.in_scope(path, cfg, vendored) else None
        if raw is None:
            continue
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise Unknown(f"{path}: is not valid UTF-8: {exc}") from exc
        if mod.is_generated(text):
            continue
        for suffix, refs in mod.scan_file(text, mod.language_for(path), cfg).items():
            had = baseline.get(path + suffix, 0)
            if len(refs) > had:
                rule = "comment" + suffix.replace("::", ":")
                hits += [Hit(path, r.line, rule, f"{r.text} ({len(refs)} in the file, baseline {had})") for r in refs]
    return hits


def _conventions(root: Path, paths: list[str], mod: ModuleType) -> list[Hit]:
    cfg, vendored = mod.load_config(root)
    if cfg is None:
        return []
    baseline = mod.read_baseline(_baseline_file(root, cfg.baseline, mod.DEFAULT_BASELINE))
    tracked = mod.tracked_files(root)
    armed = _sibling("conventions_readers").armed_rules
    out: list[Hit] = []
    for path in paths:
        source = _read(root, path) if mod.in_scope(path, cfg, vendored) else None
        if source is None:
            continue
        rules = armed(mod.rules_for(path, cfg), tracked) - mod.STATE_RULES  # the state rules need every module
        if mod.is_web_file(path):
            hits = mod.scan_web(source, path, rules)
        elif path.endswith(".py"):
            hits = mod.scan_source(source, path, rules, mod.entries_for(path, cfg) if "must-use" in rules else ())
        else:
            hits = mod.scan_text(source, path, rules)
        extra = Counter(h.rule for h in hits) - baseline.get(path, Counter())
        out += [Hit(path, h.line, f"conventions:{h.rule}", h.message) for h in hits if extra[h.rule]]
    return out


def _static(root: Path, paths: list[str], mod: ModuleType) -> list[Hit]:
    cfg = mod.load_config(root)
    if cfg is None or not cfg.ruff:  # duplicates span files, so they stay at the gate
        return []
    files = tuple(p for p in paths if p.endswith((".py", ".pyi")) and (root / p).is_file())
    if not files:
        return []
    baseline = mod.read_baseline(_baseline_file(root, cfg.baseline, mod.DEFAULT_BASELINE))
    return [Hit(f.files[0], f.line, f"static:{f.kind}", f.detail)
            for f in mod.run_ruff(root, cfg, files) if f.key not in baseline]


def _glossary(root: Path, paths: list[str], mod: ModuleType) -> list[Hit]:
    cfg, vendored = mod.load_config(root)
    if cfg is None:
        return []
    baseline = mod.read_baseline(_baseline_file(root, cfg.baseline, mod.DEFAULT_BASELINE))
    fleet, repo = mod.load_glossaries(root, cfg)
    avoided = mod.avoided_words([g for g in (fleet, repo) if g is not None])
    hits = [Hit(p, n, f"glossary:{rule}", what) for p, n, rule, what in mod.strict_findings(fleet, repo) if p in paths]
    pattern = mod.avoided_pattern(avoided)
    if pattern is None:
        return hits
    tree = mod.Tree()
    for path in paths:
        text = mod.read_text(root, path) if mod.in_scope(path, cfg, vendored) else None
        if text is not None:
            mod.scan_source(text, path, pattern, tree)
    state = mod.Run(cfg, tree, [], avoided, baseline, repo is not None)
    for path, found in sorted(tree.found.items()):
        if len(found) > baseline[path]:
            hits += [Hit(path, n, f"glossary:{mod.BASELINED}", f"`{m}` -- say `{state.instead(m)}` "
                         f"({len(found)} in the file, baseline {baseline[path]})") for n, m in found]
    return hits


PER_FILE_CHECKS: dict[str, Callable[[Path, list[str], ModuleType], list[Hit]]] = {
    "static": _static, "comment": _comment, "structure": _structure,
    "conventions": _conventions, "glossary": _glossary,
}


def repo_paths(root: Path, files: list[str]) -> tuple[list[str], list[str]]:
    """(repo-relative forward-slash paths, the named files outside `root`); a relative name is read from the cwd."""
    inside: list[str] = []
    outside: list[str] = []
    for name in files:
        try:
            rel = os.path.relpath(Path(name).resolve(), root)
        except ValueError:  # another drive
            rel = os.pardir
        posix = Path(rel).as_posix()
        if posix == os.pardir or posix.startswith(os.pardir + "/") or Path(rel).is_absolute():
            outside.append(name)
        elif posix not in inside:
            inside.append(posix)
    return inside, outside


def run_files(root: Path, files: list[str]) -> int:
    """The enabled per-file stages over `files`: each new hit, then `PER_FILE=<state>`."""
    try:
        stages = [s for s in enabled_stages(root) if s in PER_FILE_STAGES]
    except ValueError as exc:
        print(f"unknown: {exc}\nPER_FILE=unknown")
        return EXIT_CONFIG
    paths, outside = repo_paths(root, files)
    for name in outside:
        print(f"note: {name} is outside {root}, not checked")
    hits: list[Hit] = []
    unknown: list[str] = []
    for name in stages if paths else []:
        try:
            hits += PER_FILE_CHECKS[name](root, paths, _sibling(f"{name}_ratchet"))
        except Unknown as exc:
            unknown.append(f"{name}: {exc}")
        except Exception as exc:  # a ratchet's ConfigError or NotConfirmed, or any other failure: it did not answer
            unknown.append(f"{name}: {type(exc).__name__}: {exc}")
    for hit in sorted(hits, key=lambda h: (h.path, h.line, h.rule)):
        print(hit)
    for reason in unknown:
        print(f"unknown: {reason}")
    if not stages:
        print("note: no per-file ratchet is enabled in .fleet.toml")
    state = "fail" if hits else "unknown" if unknown else "pass"
    print(f"PER_FILE={state}")
    return {"pass": EXIT_PASS, "fail": EXIT_FAIL}.get(state, EXIT_NOT_CONFIRMED)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repo root (default: the folder above scripts/)")
    parser.add_argument("--tests-timeout", type=float, default=3600, help="seconds the test command may run")
    parser.add_argument("--files", nargs="+", metavar="PATH", help="run only the per-file stages, on these files")
    parser.add_argument("--tests", nargs=argparse.REMAINDER, help="the test command; must come last")
    args = parser.parse_args(argv)
    if args.files and args.tests:
        parser.error("--files and --tests are separate modes")
    if args.files:
        return run_files(args.root.resolve(), args.files)
    return run(args.root.resolve(), args.tests or None, args.tests_timeout)


if __name__ == "__main__":
    # A per-file hit quotes source text; a cp1252 console would otherwise crash on its first non-ASCII character.
    for _stream in (sys.stdout, sys.stderr):
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # real console streams are TextIOWrapper
    sys.exit(main())
