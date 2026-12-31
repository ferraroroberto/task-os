/* task-os — quick-add: the dialog's markup. The `#quickAdd` shell in
 * index.html stays empty, like every other editor-modal dialog there, and
 * the composer fills it before it looks a field up.
 */

'use strict';

/** Fill the `#quickAdd` shell with its form. */
export function fillQuickAdd(dialog) {
  dialog.innerHTML = `
  <form class="detail-card quickadd-card" autocomplete="off">
    <div class="detail-header">
      <h2 id="quickAddTitle">Add task</h2>
      <button data-track="quick-add.close" type="button" class="icon-button detail-close" aria-label="Close">
        <svg class="icon" aria-hidden="true" focusable="false"><use href="#i-x"></use></svg>
      </button>
    </div>
    <div class="quick-add-row">
      <span class="quick-add-glyph">
        <svg class="icon" aria-hidden="true" focusable="false"><use href="#i-plus"></use></svg>
      </span>
      <input class="quick-add-input" type="text" enterkeyhint="done" aria-label="Task title"
             placeholder='e.g. "call mum friday"'
             title='A date at the end sets Due: "renew passport next friday". "order sensor &rsaquo; garden-bot" or "#12" nests.'>
      <!-- Click to dictate the line above, click again to stop — the glyph
           becomes a stop square while recording and the words appear on the
           line as they are heard. Never a dead button: when no transcription
           endpoint answers it stays visible, disabled, and the reason is
           spelled out in the hint below. -->
      <button type="button" class="icon-button quick-add-mic" data-feature="ai" data-track="quick-add.voice" aria-label="Dictate (click to start)"
              aria-pressed="false" disabled>
        <span class="quick-add-mic-glyph"><svg class="icon" aria-hidden="true" focusable="false"><use href="#i-mic"></use></svg></span>
      </button>
    </div>
    <p class="quick-add-voice-hint" aria-live="polite" hidden></p>
    <div class="quick-add-chips" aria-live="polite"></div>

    <!-- Where the task lives and whose it is lead the rows: the two fields
         almost every new task needs, one pick each on this first screen. Owner
         has no row for a single-member install (form.js::fillPeople shows it
         from two). -->
    <div class="row-control-group" data-row-surface="edit">
      ${selectRow('Project', `<select data-track="quick-add.project" id="quickAddProject" class="settings-row-select quick-add-project" aria-label="Project"></select>`)}
      ${selectRow('Owner', `<select data-track="quick-add.owner" id="quickAddOwner" class="settings-row-select quick-add-owner" aria-label="Owner"></select>`, 'quick-add-owner-row')}
      ${dateRow('Due', 'quickAddDue', 'quick-add-due', `<button type="button" class="icon-button" data-track="quick-add.due-pick" aria-label="Pick a due date">`)}
      ${dateRow('Starts', 'quickAddStarts', 'quick-add-starts', `<button type="button" class="icon-button" data-track="quick-add.starts-pick" aria-label="Pick a starts date">`)}
      ${selectRow('Status', `<select data-track="quick-add.status" id="quickAddStatus" class="settings-row-select quick-add-status" aria-label="Status"></select>`)}
      <label class="settings-row row-control">
        <span class="settings-row-label">Link</span>
        <input id="quickAddLink" class="row-control-input quick-add-link-url" type="text"
               aria-label="Link" placeholder="https://…">
      </label>
      <label class="settings-row row-control">
        <span class="settings-row-label">Link label</span>
        <input class="row-control-input quick-add-link-label" type="text"
               aria-label="Link label" placeholder="Optional">
      </label>
      ${folderRow()}
    </div>
    <!-- Free text, not a field in a row: it keeps its own box, like a composer. -->
    <div class="quick-add-block">
      <label for="quickAddDesc">Description</label>
      <textarea id="quickAddDesc" class="input-native quick-add-desc" rows="2"
                placeholder="Optional — markdown welcome"></textarea>
    </div>

    <div class="detail-actions">
      <!-- The dialog's one primary (design.md modal.primaryButton): the vendored
           button-primary — 48px, accent-fill, the AA disabled recipe. -->
      <button type="submit" class="button-primary detail-save-btn quick-add-submit" data-track="quick-add.submit" disabled>Add</button>
    </div>
  </form>
`;
}

/** A picker row: the native select lies over the whole row. */
function selectRow(label, select, rowClass) {
  return `<label class="settings-row row-control ${rowClass || ''}"${rowClass ? ' hidden' : ''}>
        <span class="settings-row-label">${label}</span>
        ${select}
        <svg class="icon settings-row-chevron" aria-hidden="true" focusable="false"><use href="#i-chevron-down"></use></svg>
      </label>`;
}

/** A date row: typed, or picked from the calendar the row opens. */
function dateRow(label, id, className, button) {
  return `<div class="settings-row row-control row-control-dated">
        <span class="settings-row-label">${label}</span>
        <input id="${id}" class="row-control-input ${className}" type="text" aria-label="${label}" placeholder="No date">
        ${button}
          <svg class="icon" aria-hidden="true" focusable="false"><use href="#i-calendar-days"></use></svg>
        </button>
        <input class="row-control-date" type="date" tabindex="-1" aria-hidden="true">
      </div>`;
}

/** The Folder row: the ref input, its two openers, and the picker host under it. */
function folderRow() {
  return `
      <div class="settings-row row-control quick-add-folder-row">
        <span class="settings-row-label">Folder</span>
        <input id="quickAddFolder" class="row-control-input quick-add-folder" type="text" aria-label="Folder"
               placeholder="None">
        <!-- the PC itself only (quickadd.js::open shows it); fills the field -->
        <button data-track="quick-add.folder-explorer" type="button" class="icon-button folder-pick quick-add-explorer"
                aria-label="From Explorer window" title="Use the folder open in the front File Explorer window" hidden>
          <svg class="icon" aria-hidden="true" focusable="false"><use href="#i-folder"></use></svg>
        </button>
        <button data-track="quick-add.folder-pick" type="button" class="icon-button folder-pick quick-add-pick"
                aria-label="Find in folder index" title="Find in folder index"
                aria-expanded="false" aria-controls="quickAddPicker">
          <svg class="icon" aria-hidden="true" focusable="false"><use href="#i-search"></use></svg>
        </button>
      </div>
      <div class="folder-picker quick-add-picker" id="quickAddPicker" hidden></div>
  `;
}
