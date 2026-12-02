# Static assets and the cold load

The PWA is plain files under `app/webapp/static/`, served by `CachingStaticFiles` (`app/webapp/server.py`) with the build's fleet hash stamped on every `.js` / `.css` URL (`src/static_versioning.py`): one SHA-256 over every asset, so an edit to any file rotates every stamp and the year-long `immutable` cache can never serve a stale module graph.

## One stylesheet request

`index.html` keeps one `<link rel="stylesheet">` per sheet in the source, in cascade order, because each sheet is its own file (the vendored components stay byte-for-byte and `static/styles/` stays split by concern). The served page does not ask for them one by one: `BuildInfo.stamp_html` replaces the run with a single link to `/static/bundle.css?v=<fleet hash>`, where the first link stood, and `CachingStaticFiles.get_response` answers that path with the sheets concatenated in link order, each under a `/* path */` header.

The reason is the phone's cold load, not bytes. A relaunch is served from the HTTP cache either way, but a first launch over a 4G-class link fetches around 160 files through the browser's six connections to the host; thirty of them were stylesheets that also block first paint. One request for the sheets cut the measured cold ready time by about 14% and first contentful paint by more than half, with the same cascade.

Rules that keep it honest:

- The bundle is built once at startup from the links in `index.html`, so adding a sheet is still one `<link>` line there.
- A page whose links are not exactly index.html's (the sign-in card links a different set) keeps its own links.
- A sheet missing from the hash map disables the bundle (the links stay as written) rather than sit stale behind the immutable cache.
- `/static/` is public on any client, so the bundle needs no credential, as before.

`tests/runtime/test_sheet_bundle.py` pins all of this without a clock. Module scripts are not bundled (no bundler by design); a `modulepreload` hint for the import graph was measured and made no difference, because the cost is request count, not chain depth.

## The saved boot read

A warm relaunch has its page ready in well under a quarter second, then waits for the boot reads (the open tree, the shared list, today's calendar). So `js/app/snapshot.js` keeps the last good answer of those reads in `localStorage` (`task-os.snapshot`, one entry, written 400 ms after a render so a burst of edits writes once) and `js/app/savedread.js` draws it before the first request, through the same `renderAll()` the live answer uses; the live answer then replaces it, so the saved read never decides what is true. With the server unreachable the saved lists stay up under the "Server unreachable" header note.

A saved read is drawn only when it answers the question the page is asking now, and is otherwise ignored:

- the same build: the entry carries the `?v=` fleet hash stamped on the module's own URL, so a changed row shape is never drawn by new code (an unstamped dev server uses an empty stamp);
- the same day and the same `/api/tasks` parameters (filters, scope, whose tasks), because Today's horizons and "done today" are relative to the day;
- at least one task: an empty install has nothing worth drawing.

It is dropped on sign-out and on a 401 (`api.js`), so a device someone else signs in on never paints the previous person's tasks, and it is not kept past 1.5 million characters or when the quota refuses it. `tests/runtime/test_boot_snapshot_js.py` pins the rules under node; the walk in `tests/e2e/_saved_read_steps.py` reloads with every boot read held and sees the rows. It adds no request, so the request budget is unchanged.
