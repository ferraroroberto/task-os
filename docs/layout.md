# Layout

```
tray.bat                  tray lifecycle (from the fleet template)
app/webapp/               FastAPI app: server.py (create_app, CachingStaticFiles, AuthMiddleware, JSON error envelope),
                          manager.py (adopt-or-spawn the serve.py launch with the host and --ssl-* the bind rule chose)
app/webapp/routers/       misc (shell, /healthz, /api/version, /opener/opener.{js,ps1,cmd}) · auth (/login, /api/login|logout, /api/team…) · tasks
                          (/api/tasks…, /api/activity) · labels (/api/labels… — Settings → Labels, and a task's own labels) · prep (/api/labels/{id}/prep… — a label's prep: buckets, placement, notes) · people · members (/api/members…, /api/you) · views (/api/board, /api/today)
                          · mirror (/api/status — install status incl. https + auth + folders + opener, /api/mirror/export|import,
                          GET/DELETE /api/mirror/events, /api/backup) · folders (/api/resolve, /api/folders/search)
                          · issues (/api/issues/status|sync, GET/POST /api/tasks/{id}/issue)
                          · capture (/api/capture/email/run — one flagged-email pass now; 409 + the reason when the poller is off)
                          · voice (/api/transcribe — audio → a quick-add line, /api/enrich — the transcript → title + description)
                          · capabilities (GET /api/capabilities — the voice connector's manifest, and /api/voice/tasks/<id>, one thin route per capability over tasks_repo; docs/integrations/voice-capabilities.md)
                          · ai (/api/ai/triage, staged suggestion list + individual accept/reject)
                          · archive (/api/archive/run, /api/archive/runs[/{id}], per-item revert|move|accept|retry)
                          · search (/api/search — federated, /api/search/status)
                          · digest_sections (GET /api/digest/sections, PUT /api/digest/sections/{key} — Settings → Period digest: the machine-local section switches, src/settings/digest.py)
                          · conversations (GET/PUT /api/conversations/settings — Settings → Conversations, src/settings/conversations.py; GET /api/conversations/resolve — a claude.ai session id → this PC's conversation id, src/conversations/transcripts.py)
                          · data_structure (GET /api/schema — Settings → Data structure; the reading is the vendored src/schema_routes.py)
                          · security (/api/security/password — Settings → Security; the route is the vendored src/security_routes.py)
                          · features (GET /api/features, PUT /api/features/{key} — Settings → Available features: the machine-local switches, src/settings/features.py, applied live by app/webapp/features.py)
                          · team_sync (/api/team-sync… — Settings → Shared folder; mounted by app/webapp/team_sync.py only while the opt-in block is on)
                          · usage (/api/usage/events|summary — the vendored src/usage_log.py, see Usage log)
app/webapp/static/        the PWA: index.html, login.html, styles/ (fleet tokens in base.css, then one sheet per view or shared surface, linked in cascade order by both pages), app.js (state + routing — the composer: each part is a `js/app/<part>.js` taking `app` first), board.js,
                          today.js, drawer.js (the drawer's composer: open / close / refresh and the `ctx` its parts share; each part is a `js/drawer/<part>.js` taking `ctx` first; `js/drawer/multi.js` is the same panel over several ticked tasks, its writes in js/app/multidrawer.js), quickadd.js (the add dialog's composer — each part is a `js/quickadd/<part>.js` taking `ctx` first; its form is `js/quickadd/markup.js`), search.js (the Search tab's composer — each part is a `js/search/<part>.js` taking `ctx` first), time.js (the Time tab's composer, #457 — each part is a `js/time/<part>.js` taking `ctx` first) + time-dialogs.js · time-settings.js · time-format.js,
                          rows.js (the one task row), filters.js (the one filter state + its sheet; its multi-pick dropdown, label and person rows and Modified dates in js/filters/), labelpick.js (the one label picker) + js/labels/ (the label list every surface names labels from, and the chip), journal.js (the done journal),
                          selection.js + bulkbar.js (the one selection + its bulk actions), actions.js (the one table of row actions + their undo), rowmenu.js (the row's ⋯ menu), keys.js (the one keymap), snooze.js (the one date picker),
                          confirm.js + modal.js (the editor-modal card shell and backdrop close), folderpick.js, dueinput.js, voice.js + voice-worklet.js (the mic → 16 kHz mono WAV),
                          js/prep/ (a label's prep — `#prep/<id>`, a pane without a tab: view.js the composer, then board.js · sheet.js (the phone's run sheet) · walk.js (the walk-through) · parts.js, each taking the view's `ctx` first; js/app/prep.js routes it),
                          archive.js (Settings → Email archiving: the batch run + its report, retry a refused move — the composer; each part is a `js/archive/<part>.js` taking `ctx` first), js/tasks/openrow.js (the mark on the row of the task the drawer shows) · js/tasks/status.js (the task status words — the mirror of `TaskStatus`; docs/tasks/task-status.md) · js/shared/busy.js (the one writer of the in-flight `busy` flag) · js/shared/poll.js (the one repeating read: single-flight, silent while the tab is hidden, one catch-up on return), js/app/panes.js (only the open tab's list is drawn; a hidden one is drawn on its next visit), js/app/snapshot.js + js/app/savedread.js (the last good boot read kept in `localStorage` and drawn before the network answers: the storage rules, then the glue to the app's state; docs/reference/static-assets.md), settings.js (the Settings page's composer — the header gear, no tab: the vendored settings-group page and its row sheets — each card is a `js/settings/<part>.js` taking `ctx` first, and the row sheets' markup, which fills the empty `#settingsSheet` shell, is `js/settings/markup.js`),
                          calendar.js (the calendar lane beside List),
                          recurrence.js (the recurrence vocabulary — the picker's mirror of src/core/dates.py),
                          palette.js (Ctrl+K), format.js, api.js, toast.js, collapsible.js (the runtime disclosure cards),
                          manifest, icons/, _vendored/
app/tray/                 tray.py + vendored single_instance.py / watchdog.py
src/                      schema.py (versioned migrations) · db.py (get_db, WAL) · tasks/ (domain rules + write hooks: schema · queries · mutations · related · attachments (a comment's screenshots, filed in the task's folder) · labels · prep (a label's prep for a review) · folder_checks (the stored folder refs, a moved folder's heal and its "moved, pick" mark) · history, digest and digest_calendar, the read-only History feed, period digest and its calendar-time section) · tasks_repo.py (re-export shim over it)
                          members/ (people.py: a member, its id and name rules, the legacy your_name migration · edit.py: add, rename, remove, You are)
                          dates.py (natural dates, recurrence) · quick_add.py (one-line parser) · cli.py (the `tasks` parser + one handler per command) · cli_support/ (its HTTP / local backends · its text formatters) · config.py
                          hub_probe.py (the cached TCP reachability probe the AI, voice and enrich clients share) · voice.py (voice quick-add: the hub transcribes, local whisper only as fallback) · enrich.py (the
                          spoken sentence → title + description through the hub's light model; dates stay src/core/dates.py's)
                          clock.py (the one process clock, pinned by TASKOS_CLOCK) · runtime_data.py (resolves where the SQLite
                          file lives) · installer.py + installer_migrate.py · installer_declaration.py · installer_inplace.py · ports_scan.py (vendored: what setup.bat runs to install, and to move an existing install onto a fresh clone) · no_window.py (the one CREATE_NO_WINDOW flag for subprocess spawns) · compression.py (the vendored stream-safe gzip middleware, registered last so it is the outermost layer) · web/security_headers.py (the one ASGI layer that stamps the frame, nosniff and referrer headers on every response, registered inside the gzip layer and outside the sign-in gate) · schema_routes.py (vendored: the read-only structure of a SQLite file, behind Settings → Data structure)
                          mirror.py (markdown mirror: export / watcher import) · watch/ (dir_change.py, the OS folder-change signal the mirror watcher waits on) · mirror_format.py (the file format: render / parse, pure text) · backup.py (dated .db copies, daily job)
                          auth.py (loopback owner · bearer / cookie gate · team sign-in) · team.py (team mode's picked name + avatars) · certs.py (this app's inputs to the bind rule: the tailnet leaf's renewal and `resolve_app_bind`) · remote_bind.py (vendored: where the app listens, which certificate, who signs in)
                          issues/ (IssueProvider contract + the one CLI runner · github.py via gh · gitlab.py via glab api · fake.py for tests) · issue_sync.py (sync pass + scheduler) · poller.py (the one background-poller base both schedulers share) · hub_endpoint.py (vendored: where the local model hub is on this PC)
                          features.py (the coarse feature blocks and the config key a machine switches them off with) · placeholders.py (folder ref ↔ path) · folders/heal.py (a moved folder's ref healed through folder-explorer's resolve, the rest marked; the nightly link check) · opener.py
                          (install command / env template for Settings)
                          search/ (federated search: base.py adapter contract · tasks / folders / emails / issues adapters ·
                          federated.py — concurrent, grouped, unconfigured = visible) · ai/ (Anthropic-compatible hub client +
                          staged Inbox triage validation/application · json_payload.py, the one reply-unwrapping helper · digest_summary.py, History's period summary · priority_claims.py, its priority claims checked against the data) · email_capture.py (flagged mail → Inbox, through folder-explorer's API)
                          archive_batch.py (the archiver's batch CLI as a subprocess: plan → decide → apply → rescan)
                          archive_state.py (the run and item states, declared once and derived — every reader asks it; docs/tasks/archive-state.md)
                          archive_actions.py (revert · move · accept · retry on one item — mixed into the service)
                          archive_store.py (the run / item / correction rows — no subprocess, no service state)
                          archive_renumber.py (heals stored .msg paths from the archiver's renumber map)
                          archive_rank.py (the local model picks the folder among the candidates + the correction memory)
                          calendar_lane.py (the calendar lane: bounded ICS fetch, last good copy kept) · ics.py (just enough iCalendar
                          to say what is on today) · pooled_http.py (keep-alive outbound HTTP client, vendored verbatim)
                          imports/ (one-shot importers over an export file: sharepoint.py — `python -m src.imports.sharepoint`, `scripts\import_sharepoint.bat`)
                          settings/ (config blocks parsed into classes: hub.py — voice, enrichment, AI triage and archiving, what reaches the local hub, and `hub_target`, the one place an empty address becomes the hub's · digest.py — the period digest's sections and their switches · conversations.py — where a conversation link resumes and the launcher's loopback check)
                          conversations/ (transcripts.py: which local Claude Code conversation a claude.ai session link is, for the launcher's #resume link)
                          sharing/ (the host address, published to a shared-folder file: address.py — the source address of the route to the share's server · publisher.py — write only on change, last outcome, off-thread)
                          team_sync/ (opt-in, imported only while on: other copies' changes through a shared folder — its `__init__` names each module; docs/integrations/team-sync.md) · tasks/shared_rows.py (the raw writes it makes)
                          install/ (the per-PC install: config_merge.py — configs from samples, missing keys only when harmless · machine.py — opener + opt-in sign-in start · requirements.py · checklist.py · __main__.py)
                          ps_script.py (starts a repo .ps1 under any execution policy, AllSigned included, without overriding it)
                          disk_cleanup/ (the read-only half of the disk cleanup playbook — `python -m src.disk_cleanup report|plan|recheck`: source.py confirms folder-explorer's current scan and reads its API · classify.py the category of a path and what is never offered · report.py ranked candidates · plan.py the exact dry-run plan and the recheck · render.py the text views; it holds no delete code)
                          runtime/ (files.py: the one writer for runtime files whose path a caller names, refusing any path under a code folder at run time · checkout.py: whether this is a linked git worktree · recycle.py: a file to the Recycle Bin, never a hard delete) · logger.py · static_versioning.py
assets/opener/            the per-PC folder opener: opener.js (the registered launcher) · opener.ps1 (resume; the launcher without Script Host) · opener.cmd (the fallback) · install.txt (one-line PowerShell
                          install / uninstall) · install_opener.py (same via winreg) · README.md
assets/prompts/           the text an AI is handed: period-digest.toml (the parts of what History's Copy for AI puts in front of the digest, assembled per section; src/tasks/digest.py)
scripts/                  tasks.bat (the `tasks` CLI, python -m src.cli from the repo root), launcher.py (entrypoint: `tray` (default) | `webapp` | `port`), webapp.bat (the foreground dev server, a venv-finding wrapper over `launcher.py webapp`), verify-before-ship.ps1, unit_ledger.py + unit_ledger_pytest.py + spawn_probe/ (record the gate's unit run), weekly_burst.py (+ run-weekly-burst.bat, the test value ratchet's weekly job), classify_e2e.py, e2e_record_path.py (where the gate writes the e2e timing record), shot_determinism.py, gen_icons.py, import_notion.py (+ .bat), import_sharepoint.bat, import_time_prototype.py (#457),
                          gen_tailscale_cert.py (copy-to-adapt from the scaffold, not vendor-verbatim), gen_token.py, set_password.py (members), set_team_password.py,
                          apply_renumber_map.py (heal stored .msg paths from an archiver renumber map),
                          design_review_synthetic.py (a throwaway instance over the synthetic seed for /design-review: `URL=<base>` once up, exits on stdin EOF), clean_tree_smoke.py (the disposable start the clean-tree ratchet runs)
tests/                    unit (hermetic; domain folders archive/ · tasks/ · search/ · issues/ · runtime/ · gates/ · imports/ · probes/ keep the flat top under 40 modules) + fixtures/seed.py (synthetic dataset) + fixtures/emails_fixture.py (a tiny synthetic
                          email-archiver index) + e2e/ (Playwright, one story test per step; its tests tag every surface they open with
                          the vendored `surface(page, "<tab>.<surface>")` hook, a no-op unless `/design-review measure task-os --e2e` arms it); the longest stories call named step helpers kept in `e2e/_board_steps.py`, `_board_walks.py`, `_triage_steps.py` and `_archive_steps.py` (or beside the test in its own file), so the test function stays the readable outline and each `surface()` call stays in its body; the shared UI checks and openers (contrast, field boundaries, the row swipe, the filter and Settings sheets, More fields) live in `e2e/_ui.py`, the capture rules and the disposable instances in `e2e/conftest.py`; the harness's own HTTP calls to the instance under test and the `PORT POOL EXHAUSTED` failure report in `e2e/_port_pool.py`
.claude/skills/           verify-task-os: the project's launch-and-drive skill (SKILL.md + a features/ map per view), generated by the
                          scaffold's gen_verify_skill.py from `.fleet.toml [verify]` and the e2e `surface()` calls · disk-cleanup: the hand-written
                          confirmation-first disk cleanup playbook (SKILL.md); the rest of .claude/ is ignored
docs/                     validation.md (the story index + phase gates) + validation/ (each story's and UX round's full
                          write-up) + screenshots/ + architecture.mmd
config/                   config.sample.json (committed) → config.json (yours, gitignored) · sharepoint-mapping.sample.json → sharepoint-mapping.json (the SharePoint importer's column map)
brand/ assets/            Lucide list-checks master → favicon / touch icons / tray .ico
data/                     tasks.db, logs (task-os.log from the webapp and scripts, task-os-tray.log from the tray: one file per process), avatars, backups — gitignored, never committed
webapp/                   certificates/{cert,key}.pem (the Tailscale leaf), watchdog.log, webapp.log (the tray-spawned webapp's stdout/stderr — a boot traceback lands here) — gitignored
```

## Stylesheets

One stylesheet per view or shared surface under `app/webapp/static/styles/`, none over 1,000 lines (the structure ratchet's file cap, pinned by `tests/api/webapp/test_smoke.py`). `base.css` holds the tokens, the base rules, the layout and the cards; every other sheet opens with one comment saying what it owns. `index.html` and `login.html` link the same set in the same order, because rule order is the cascade: a later sheet overrides an earlier one, so a rule moves between sheets only with its order kept. A new view adds a sheet and a `<link>` in both pages (the content-hash `?v=` stamp is added at serve time).

## Structure ratchet

The tree above is held to the fleet's `webapp-tray` shape by the structure ratchet (`fleet_ratchets.structure_ratchet`, vendored byte-for-byte from the scaffold, never edited here; the gate runs it through `fleet_ratchets.run_ratchets`, which fails exit 3 as NOT CONFIRMED). It checks five things:

- **File size**: a file over 1,000 lines does not grow; code, stylesheets, markup and tests alike.
- **Function length**: a Python or JS function over 100 lines does not grow. A nested function counts inside its outer one, so a view's `mount<View>()` closure is held as a whole.
- **Flat directory**: a directory past 40 modules (`.py`, `.js`, `.mjs`, `.css`; `__init__.py` aside) takes no new module.
- **Layer contract**: `src/` never imports `app/`; a helper both need lives in `src/`.
- **Root layout**: the tracked root folders match the shape plus the declared extras below. This one is not baselined.

Every offender that existed on adoption is recorded in `.ratchets/structure.json` at its size that day, with nothing excluded. A baselined entry may shrink but never grow, and a new offender fails by name. After splitting or shortening one, lower the baseline with `fleet_ratchets.structure_ratchet --update-baseline`; only `--allow-additions` raises it, and that shows in review.

### Root folders

| Folder | Why it is there |
|---|---|
| `app/` · `src/` · `tests/` · `docs/` | the shape's required folders: the UI and tray, the logic, the suites, the reference |
| `scripts/` · `config/` · `assets/` · `brand/` | allowed by the shape: ops CLIs, committed config and its samples, static files the app ships (the per-PC folder opener among them), the icon masters |

`data/` and `webapp/` are gitignored runtime output and never tracked, so the check does not see them.

### Where new code goes

- A new endpoint: `app/webapp/routers/<concern>.py`, parsing the request and returning the response; the rule lives in `src/` (domain rules in `src/tasks/` — a read in `queries.py`, a task write in `mutations.py`, a comment / link / issue-ref / person write in `related.py`, a comment's pasted screenshots in `attachments.py`; callers import through the `src/tasks_repo.py` shim — time-tracker rules in `src/tasks/time_repo.py`).
- A new view: its own stylesheet under `app/webapp/static/styles/` linked from both `index.html` and `login.html`, and its own script beside the other views' scripts. Never a new block in `base.css` or another view's sheet.
- A new logic module: `src/` sits near its flat-directory cap (38 of 40), so a new module goes in a domain subpackage (`src/<domain>/`, as `src/search/`, `src/ai/` and `src/issues/` already are), not beside the flat ones.
- A new test: `tests/` sits one module under its cap (39 of 40), so a new file goes in a subfolder named for its subject (`tests/unit/gates/` for the gate's own tests, `tests/e2e/` for stories), with an `__init__.py`.
- A new ops script: `scripts/`; a helper the app imports belongs in `src/`.

### Baselined offenders and their way out

The baseline is empty — no file is over 1,000 lines, no function over 100, and no flat directory past its cap. A file, function or flat directory that later grows past its cap is recorded here at that size; shrink it with `fleet_ratchets.structure_ratchet --update-baseline`, and a new offender needs `--allow-additions`, which shows in review.
