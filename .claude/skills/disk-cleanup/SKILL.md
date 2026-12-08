---
name: disk-cleanup
description: "Diagnose a low-space Windows disk from folder-explorer's index, then clean it only after an exact, per-category confirmed plan. Use for free up disk space, C: is full, what is taking space, or /disk-cleanup. Confirmation-first: reads before it asks, asks before it acts."
---

# disk-cleanup

An ordered checklist that turns a low-space disk into a reviewed cleanup plan and only then acts. **This skill owns the prompts, the confirmation contract and the evidence.** It owns no disk walker and no delete code: folder-explorer owns the disk index, `src/disk_cleanup` (read-only) turns its answers into a report and a plan, and the actions use tools that already exist and guard themselves.

Run the stages in order. Stop at the first stage whose fact is not established and say so; never carry on past a `not confirmed`.

## 1. Start and identify the disk

Ask exactly one question: **Which disk do you want to diagnose?** Default `C:`. Accept a drive letter or an exact folder-explorer root key.

Then run the report (stage 2). It confirms folder-explorer answers, has a finished scan root for that disk, the latest scan did not fail or stop, and the scan is not older than 24 h. Any other state prints `DISK_REPORT=not-confirmed state=<state> reason=<reason>` and exits 3:

| `state` | Meaning | Next action to offer |
| --- | --- | --- |
| `unreachable`, `failed`, `not-configured` | folder-explorer is not running, not on its contract, or `search.folder_explorer_url` is blank | start folder-explorer / fix the address |
| `no-index`, `indexing` | no root for that disk, or its first scan has not finished | run the folder-explorer scan for that root |
| `failed`, `interrupted`, `unknown` | the latest scan did not finish (or its lock cannot be read) | rerun the scan |
| `stale` | the newest finished scan is too old | rescan, or pass `--max-scan-age-hours` if the owner accepts an older index |
| `changed` | a scan finished while the report was being read | run the report again |
| `unknown` | free space could not be measured | fix the volume, then rerun |

Offer the folder-explorer scan as the next action. **Do not fall back to another disk walker** (`dir /s`, `Get-ChildItem -Recurse`, WizTree, a script): a second scan would be a second source of truth.

## 2. Diagnose (read-only)

```
& .\.venv\Scripts\python.exe -m src.disk_cleanup report --disk C:
```

Show the report as printed. It carries free and allocated capacity, the top-level folder totals, candidates ranked by **allocated** bytes with the category and why each may or may not be safe, **logical** against **allocated** bytes, the **online-only** (cloud-only) files and bytes, and the paths never cleaned (system and installed-program state). Online-only content is listed but is never counted as recoverable: its allocated bytes are 0 and deleting it deletes the cloud copy.

The report only reads. It asks folder-explorer's HTTP API (`/api/roots`, `/api/tree`, `/api/top`, `/api/reclaim`) and the operating system's free-space figure for the root. `--json` gives the same facts for a program; `--cutoff-days` (default 7) sets the age a backup must reach to be a candidate at all; `--top-files` (default 100) sets how many of the largest files are read.

It lists the largest files plus folder-explorer's own reclaim rules (Python caches, `node_modules`, pip and npm caches, temp, old installers, older Playwright browsers). A cache of many small files shows through the reclaim rules, not the largest-files list; say so when the totals look low.

## 3. Ask where to act

Ask which categories to clean (any number), listing the categories the report found with their offered bytes. Examples: `pip-cache`, a named temporary environment (`environment`, by exact target), `copilot-session-backup`, `browser-cache`, `downloads`, a reclaim rule such as `python-caches`, or an exact named file or folder from the report.

Categories marked `named-only` in the report (`environment`, `model-cache` and `other`, the files no rule classifies) are never selected as a whole: the owner names each exact target and the plan takes it through `--target`. The report's offered total counts only what a category can select.

**Default: no category.** A diagnosis request is not destructive approval. If the answer names nothing, stop here with the report as the deliverable.

## 4. Build the exact dry-run plan

```
& .\.venv\Scripts\python.exe -m src.disk_cleanup plan --disk C: --category pip-cache --category copilot-session-backup --target "<exact path from the report>" --json
```

Each selected category (or exact `--target`) becomes a section: the exact target, its kind and category, allocated and logical bytes, modified time and age, risk and reason, the intended action (the existing tool that performs it), the recheck key (size and modified time), exclusions, a `target_set_digest` and the expected bytes. A selector that is a wildcard, a broad name or not an exact target in the report is `unresolved` in the output, never widened. A category's age rule (a backup older than the cutoff) selects candidates; it is not approval.

Save the JSON to the scratchpad (never into the repo tree) if stage 6 needs it.

## 5. Confirm before execution

Show every target and the expected recovery bytes. Then, per category:

- Ask for a confirmation that names the category and quotes its `target_set_digest`. Keep a separate approval for each category; one "yes" never covers a second.
- Ask a second time for sections marked `reconfirm` (`copilot-session-backup`, `environment`, `database-backup`, `model-cache`, `named-target`).
- A wildcard, a broad name or an unresolved path is not approval.

Never delete: system directories, the page file, `WinSxS`, Windows Installer state, application installation directories, any `session.db` or active session metadata database, an environment that is not named exactly and not known to be unshared, or anything under a OneDrive folder. These come out of the plan by rule; if one reaches you anyway, stop.

## 6. Execute only approved targets

First recheck: `python -m src.disk_cleanup recheck <plan.json>` re-stats each target and prints `unchanged`, `changed`, `missing`, `out-of-scope` or `unknown` (exit 1 unless every target is `unchanged`). Stop if a target changed, is out of scope or cannot be read. A `missing` target is reported as already absent, not as a failure and not as a success of this run. A folder's contents are not re-measured here: it reads `unknown`, so rescan in folder-explorer and plan again, or rely on the mover's own recheck below.

Then act with the tool the plan names, one category at a time, only for the confirmed set:

| Category | Existing tool |
| --- | --- |
| `pip-cache` | `pip cache purge` through the resolved interpreter's pip; it purges only that pip's own cache |
| a folder-explorer reclaim rule (`python-caches`, `node-modules`, temp, old installers …) | folder-explorer's Largest → Reclaimable sheet: it rechecks each item by listing, moves to the Recycle Bin, and answers `moved` / `refused` / `failed` / `not_confirmed` per item |
| `browser-cache` | the browser's own clear-cache action |
| an exact named file, folder or environment (`copilot-session-backup`, `environment`, `named-target`, `downloads`) | the owner removes it with the OS (or you do, only the exact confirmed target, after a fresh `recheck`); one target at a time |

There is deliberately **no generic recursive-delete helper** here. If a category has no existing guarded tool, say so and leave it to the owner. An open or in-use target is reported as failed, never skipped silently.

## 7. Verify and report

1. Record free space and the offered total before (the report's `capacity.free` and `offered_disk`).
2. Record one result per target: `successful`, `failed`, `already-absent`, `skipped` or `unknown`. An answer you could not observe is `unknown`.
3. If folder-explorer moved items to the Recycle Bin, the bytes are still on the disk until the Recycle Bin is emptied; say so, and ask before emptying it.
4. Rescan (folder-explorer) and run `report` again for the after figures: free space and the remaining candidate totals.
5. State **released bytes only from a measured before/after free-space difference**. If the after measurement cannot be established, say `not confirmed`, not a number.
6. Report failed and unknown targets beside the successes; never fold them in.

Rerunning the whole playbook on a clean disk reports the same candidates as already absent or empty.

## Evidence rules

- Reports, plans and rechecks go to the scratchpad, never into the repo. They hold real paths.
- Anything written to GitHub (an issue, a PR, a comment) uses invented example paths and no real file names, session content or machine identity.
- State what was not run and why. Silence is not a pass.

## Gotchas

- A report can be `confirmed` and still short of the real top consumers: the largest-files list is capped. Raise `--top-files` before concluding a candidate is missing.
- `unknown` on a folder in `recheck` is expected; it is the honest answer, not a defect.
- This skill needs the venv: `& .\.venv\Scripts\python.exe`; never a bare `python`.
