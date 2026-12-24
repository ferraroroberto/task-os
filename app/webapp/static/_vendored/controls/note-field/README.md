# `note-field` — a multi-line note box that is one line at rest

The fleet's canonical **note field**: a native `<textarea>` that is exactly as tall as a single-line input while it is empty or holds one line, with its text or placeholder vertically centred, then grows with what the person types and scrolls past a cap.

Why it exists: a bare `<textarea rows="2">` at rest is a two-line box with the text against the top edge and an empty line under it, so the text does not look centred. Apps hand-rolled that box for session notes and list notes; this is the one recipe.

## Files

| File | Role |
| --- | --- |
| `note-field.css` | Visual contract: the one-line box at the `.input-native` height, centred text, the growth cap, tokens only. |
| `note-field.js` | `bindNoteField(el)`, `bindNoteFields(root)`, `fitNoteField(el)` and the `noteFieldEl(opts)` builder: sizes the field to its content. |
| `note-field.html` | Markup skeleton to copy and adapt. |

## How to vendor

1. Copy this `note-field/` folder **verbatim** into your app's static dir (`app/webapp/static/_vendored/controls/note-field/`). Do **not** edit `note-field.css` or `note-field.js` per-app.
2. Link the CSS:
   ```html
   <link rel="stylesheet" href="/static/_vendored/controls/note-field/note-field.css">
   ```
3. Paste the skeleton and bind it:
   ```js
   import { bindNoteFields } from '/static/_vendored/controls/note-field/note-field.js';
   bindNoteFields(document);
   ```
   Or build one: `noteFieldEl({ label: 'Session note', placeholder: 'Add a note', value, onInput })`.

## Markup contract

```html
<textarea class="note-field" rows="1" aria-label="Session note" placeholder="Add a note"></textarea>
```

- **One line at rest.** The box is `--hit-min` (44px) tall with the 36px `--control-h` control inside it, the same geometry as `.input-native` in [`select-native`](https://github.com/ferraroroberto/project-scaffolding/tree/main/app/webapp/static/_vendored/controls/select-native), so a note field beside an input lines up. That box is also the 44px touch floor on every pointer. The vertical padding is derived from `--control-h` and the line height, so one line sits in the middle at every text size.
- **It grows with its content.** `note-field.js` sets the height on `input` and when the field's width changes (re-wrapping). A value set from script fires no `input` event: call `fitNoteField(el)` after setting `el.value`. Emptying the field returns it to one line.
- **Past the cap it scrolls.** `max-height` is `--note-field-max` (default `11rem`); set that property on the field or a wrapper to move the cap. Under the cap the overflow is hidden, so no scrollbar flashes while it grows.
- **Without script** the field stays one line and scrolls, so it is usable, just not self-sizing.
- **Native semantics.** It is a `<textarea>`: label, `value`, `maxlength`, `input`/`change` events and form submission are the browser's. An adopter swaps the class (`textarea.input-native.my-note` → `textarea.note-field`) or the builder, and keeps its own wiring.
- Width is `100%` of its container; a hidden field (a closed dialog) is sized when it is first shown.
- The focus ring is the app-wide tokenized one, offset to sit outside the 44px box.

## Required design tokens

| Token | Light value | Used for |
| --- | --- | --- |
| `--control-h` | `36px` | the visible control height |
| `--hit-min` (fallback `44px`) | `44px` | the box height (`hit-target.min`) |
| `--font-label` | `0.875rem` | text size |
| `--radius-md` | `12px` | corners |
| `--control-border` | `#818b98` (dark `#6e7681`) | boundary ring (WCAG 1.4.11) |
| `--input-bg` | `var(--card-off)` | fill |
| `--ink` / `--muted` | `#1f2328` / secondary | text / placeholder |

## Don't diverge

Both files are vendored verbatim: to change the contract, change it **here in `project-scaffolding`** and re-vendor downstream. Never give the field `rows="2"` or a taller resting `min-height` to "make room"; the growth is the room. If your own CSS declares `.note-field`, rename yours. Streamlit POC spikes are exempt.
