@echo off
chcp 65001 >nul
REM ============================================================================
REM  WEBAPP - standalone FastAPI dev launcher for task-os.
REM ----------------------------------------------------------------------------
REM  Daily use: launch tray.bat instead -- it adopt-or-spawns the webapp for
REM  you and self-heals it. This bat is for headless boxes and dev iteration.
REM
REM  It only finds the venv and hands over to scripts\launcher.py, which owns the
REM  port (config.json's `port`, NOT a literal here), the HTTPS decision
REM  (src/web/certs.py: the Tailscale pair under webapp\certificates\ when it is
REM  there, plain HTTP said loudly otherwise, --check auto-renew before the
REM  bind) and the event loop -- the same code path the tray's manager.py
REM  takes. Two spawn points that share one implementation cannot drift; a
REM  port literal here would: a second checkout on another port -- a
REM  worktree, a second install -- would silently fight the running instance
REM  for the wrong port.
REM ============================================================================

setlocal
for %%I in ("%~dp0..") do set "SCRIPT_DIR=%%~fI\"
set "VENV_PY=%SCRIPT_DIR%.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [ERROR] .venv missing. Run: py -m venv .venv ^&^& .venv\Scripts\python.exe -m pip install -r requirements.txt
    exit /b 1
)

cd /d "%SCRIPT_DIR%" || exit /b 1
"%VENV_PY%" "%SCRIPT_DIR%scripts\launcher.py" webapp
exit /b %ERRORLEVEL%
