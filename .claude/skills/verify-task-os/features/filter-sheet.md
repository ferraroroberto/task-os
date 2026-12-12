# filter-sheet

<!-- gen:begin feature -->
**Seeded from:** extra_steps

**How a user reaches it**

- From the `today` tab, click `#paneToday .filter-open`.

| Sub-feature | Surface name | Driving test node(s) |
| --- | --- | --- |
| filter-sheet | - | none: see Drive below |

**Drive:** no `surface()` name covers this view yet, so no test drives it. Launch an instance and reach it as described above; to make it testable, add a test that opens it and calls `surface()`.
<!-- gen:end feature -->

## Gotchas

Add one line per trap: the symptom, then the fix. Regeneration never touches this section.

- No status, person or label checkbox is found on the sheet: each is a dropdown; click `.filter-pick[data-name=status] .filter-pick-open` first.
