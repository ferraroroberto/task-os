#!/usr/bin/env python3
"""Install / remove the task-os folder opener on this PC (Windows, per user).

The same steps ``install.txt``'s one-liner does, through ``winreg`` — for a PC
that has Python (the server itself, a dev box):

    1. copy ``opener.js`` + ``opener.ps1`` + ``opener.cmd`` (next to this script)
       to ``%LOCALAPPDATA%\\task-os\\``
    2. create ``opener.env`` there when missing (placeholder lines, ``name=path``)
    3. register ``HKCU\\Software\\Classes\\taskos`` — ``URL Protocol``, ``DefaultIcon``,
       ``shell\\open\\command``

**Which command gets registered is decided by a probe, not assumed.** In order
of preference:

``launcher``
    ``wscript.exe //nologo //E:JScript "<dest>\\opener.js" "%1"`` — a windowless
    host that does the whole job itself, so no console appears and no shell starts.
``powershell``
    ``opener.ps1`` behind a headless console, where Windows Script Host is off.
    No console either, but every link waits for PowerShell to start.
``fallback``
    ``opener.cmd`` directly, where a policy blocks both. Windows then hands the
    URL to a command interpreter as a *string*, which re-parses it: a quote in
    the URL ends the argument and starts a second command (measured on Windows
    11 against every cmd registration shape, all of them injectable). It also
    shows a console, which cannot be hidden: the headless console drops the
    quotes around the URL, so a plain ``&`` in it would start a second command.

A shape other than ``launcher`` is announced — a degraded install is a visible
state, never a silent one.

No admin: everything lives under the current user. ``--dry-run`` prints the plan
and touches nothing; ``--uninstall`` removes the key and the handler files (the
``opener.env`` you may have edited stays). Stdlib only.

    python opener\\install_opener.py --dry-run
    python opener\\install_opener.py
    python opener\\install_opener.py --uninstall
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HANDLER_NAME = "opener.cmd"
POWERSHELL_NAME = "opener.ps1"
LAUNCHER_NAME = "opener.js"
FILE_NAMES = (LAUNCHER_NAME, POWERSHELL_NAME, HANDLER_NAME)
ENV_NAME = "opener.env"
SCHEME = "taskos"
SELFTEST_URL = "taskos://selftest"
LAUNCHER_OK = "TASKOS_OPENER_JS_OK"
POWERSHELL_OK = "TASKOS_OPENER_PS_OK"
MODE_NOTES = {
    "launcher": "launcher (no console; the URL reaches the handler as an argument)",
    "powershell": "POWERSHELL — Windows Script Host is off on this PC, so each link waits for PowerShell to start",
    "fallback": "FALLBACK — this PC cannot run either launcher, so the URL reaches a command interpreter "
                "as a string and a console shows on every link (see assets/opener/README.md 'Caveats')",
}


def key_path(scheme: str = SCHEME) -> str:
    return rf"Software\Classes\{scheme}"
ENV_TEMPLATE = (
    "# task-os opener placeholders — one name=path line per placeholder, no quotes.\n"
    "#   docs=C:\\Users\\me\\Tenant\\docs - Documents     → {sharepoint:docs} and {docs}\n"
    "#   onedrive=D:\\OneDrive                            → overrides {onedrive} (else %OneDriveCommercial% / %OneDrive%)\n"
    "# A value may use %VARS%, e.g. docs=%USERPROFILE%\\Tenant\\docs - Documents\n"
)


def default_dest() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "task-os"


def system_exe(name: str) -> str:
    """Full path of a Windows system program, so no folder on PATH can stand in for it."""
    return str(Path(os.environ.get("SystemRoot", "")) / "System32" / name)


def launcher_command_line(dest: Path) -> str:
    """The preferred registration: a windowless host that takes the URL as an argument."""
    return f'{system_exe("wscript.exe")} //nologo //E:JScript "{dest / LAUNCHER_NAME}" "%1"'


def powershell_command_line(dest: Path) -> str:
    """Where Windows Script Host is off. ``conhost.exe --headless`` because
    ``ShellExecute`` gives plain ``powershell.exe`` a visible console, even with
    ``-WindowStyle Hidden``."""
    return (
        'conhost.exe --headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File '
        f'"{dest / POWERSHELL_NAME}" -Url "%1"'
    )


def fallback_command_line(dest: Path) -> str:
    """Used only where neither launcher can run — see the module docstring."""
    return f'cmd.exe /c ""{dest / HANDLER_NAME}" "%1""'


def command_line(dest: Path, mode: str) -> str:
    return {"launcher": launcher_command_line, "powershell": powershell_command_line,
            "fallback": fallback_command_line}[mode](dest)


def _probe(argv: list[str], token: str) -> bool:
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=60,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"note: launcher probe could not run ({exc})", file=sys.stderr)
        return False
    return token in proc.stdout.decode("utf-8", "replace")


def launcher_runs(launcher: Path) -> bool:
    """Can this PC run ``opener.js``? Ask it, don't assume: Windows Script Host can
    be switched off. Probed under ``cscript`` — the console twin of the registered
    ``wscript``, under the same switch — because only that one can print."""
    if sys.platform != "win32" or not launcher.exists():
        return False
    return _probe([system_exe("cscript.exe"), "//nologo", "//E:JScript", str(launcher), SELFTEST_URL], LAUNCHER_OK)


def powershell_runs(script: Path) -> bool:
    """Can this PC run ``opener.ps1``? A machine policy can block script files
    outright. Probed without the headless console the registration adds, which
    swallows the output read here."""
    if sys.platform != "win32" or not script.exists():
        return False
    return _probe(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                   "-File", str(script), "-Url", SELFTEST_URL], POWERSHELL_OK)


def pick_mode(folder: Path) -> str:
    """The best shape this PC can run, from the files in ``folder``."""
    if launcher_runs(folder / LAUNCHER_NAME):
        return "launcher"
    return "powershell" if powershell_runs(folder / POWERSHELL_NAME) else "fallback"


def plan(dest: Path, *, uninstall: bool, mode: str, scheme: str = SCHEME) -> list[str]:
    """Human-readable steps — what --dry-run prints and the real run follows."""
    key = rf"HKCU\{key_path(scheme)}"
    if uninstall:
        return [
            f"delete registry key {key} (recursive)",
            *(f"delete {dest / name}" for name in FILE_NAMES),
            f"keep   {dest / ENV_NAME} (your placeholders)",
        ]
    return [
        f"mkdir  {dest}",
        *(f"copy   {HERE / name} -> {dest / name}" for name in FILE_NAMES),
        f"create {dest / ENV_NAME} (only when missing)",
        f"set    {key} (default) = 'URL:task-os opener' · 'URL Protocol' = ''",
        f"set    {key}\\DefaultIcon (default) = 'explorer.exe,0'",
        f"set    {key}\\shell\\open\\command (default) = {command_line(dest, mode)}",
        "mode   " + MODE_NOTES[mode],
    ]


def install(dest: Path, scheme: str = SCHEME) -> str:
    """Copy the handler files, register the scheme. Returns the registered mode."""
    import winreg  # Windows only — imported here so --dry-run works anywhere

    for name in FILE_NAMES:
        if not (HERE / name).exists():
            raise SystemExit(f"error: {HERE / name} not found (run from the repo's assets/opener/ folder)")
    # runtime-write-exempt: the install folder is the user's own per-user choice outside the checkout; this installer is stdlib-only and cannot import the repo's guarded writer
    dest.mkdir(parents=True, exist_ok=True)
    for name in FILE_NAMES:
        # runtime-write-exempt: copies into the same user-chosen install folder (stdlib-only installer)
        shutil.copyfile(HERE / name, dest / name)
    env_file = dest / ENV_NAME
    if not env_file.exists():
        # runtime-write-exempt: seeds the env file in the same user-chosen install folder (stdlib-only installer)
        env_file.write_text(ENV_TEMPLATE, encoding="utf-8")
    mode = pick_mode(dest)
    key = key_path(scheme)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        winreg.SetValueEx(k, None, 0, winreg.REG_SZ, "URL:task-os opener")
        winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + r"\DefaultIcon") as k:
        winreg.SetValueEx(k, None, 0, winreg.REG_SZ, "explorer.exe,0")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + r"\shell\open\command") as k:
        winreg.SetValueEx(k, None, 0, winreg.REG_SZ, command_line(dest, mode))
    return mode


def _delete_tree(root: int, path: str) -> None:
    import winreg

    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_ALL_ACCESS) as k:
            names = []
            while True:
                try:
                    names.append(winreg.EnumKey(k, len(names)))
                except OSError:
                    break
        for name in names:
            _delete_tree(root, path + "\\" + name)
        winreg.DeleteKey(root, path)
    except FileNotFoundError:
        return


def uninstall(dest: Path, scheme: str = SCHEME) -> None:
    import winreg

    _delete_tree(winreg.HKEY_CURRENT_USER, key_path(scheme))
    for name in FILE_NAMES:
        try:
            (dest / name).unlink()
        except FileNotFoundError:
            pass


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="install the task-os folder opener for this user")
    p.add_argument("--dest", type=Path, default=default_dest(), help="handler folder (default: %%LOCALAPPDATA%%\\task-os)")
    p.add_argument("--scheme", default=SCHEME, help=f"URL scheme to register (default: {SCHEME}); the tests use a throwaway one")
    p.add_argument("--uninstall", action="store_true", help="remove the URL scheme and the handler files")
    p.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    args = p.parse_args(argv)
    dest = args.dest.expanduser()
    # dry run has nothing copied yet, so probe the repo's own copy — same file
    mode = "launcher" if args.uninstall else pick_mode(HERE)
    steps = plan(dest, uninstall=args.uninstall, mode=mode, scheme=args.scheme)
    print(("uninstall" if args.uninstall else "install") + " plan" + (" (dry run)" if args.dry_run else "") + ":")
    for step in steps:
        print("  " + step)
    if args.dry_run:
        return 0
    if sys.platform != "win32":
        print("error: the opener registers a Windows URL scheme — nothing to do on this OS", file=sys.stderr)
        return 1
    if args.uninstall:
        uninstall(dest, args.scheme)
        print(f"removed: {args.scheme}:// scheme + " + " + ".join(str(dest / name) for name in FILE_NAMES))
    else:
        used = install(dest, args.scheme)
        print(f"installed: {dest} — placeholders in {dest / ENV_NAME}")
        print(f"mode:      {MODE_NOTES[used]}")
        print(f"try it:    start {args.scheme}://open?ref=%7Bonedrive%7D")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
