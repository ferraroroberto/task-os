/* task-os — whether a repaint of the drawer would throw work away, asked by a
 * read nobody requested (the catch-up on return to the tab). */

'use strict';

/** Note what is typed or picked in the drawer; a paint clears `ctx.typed`. */
export function watchTyping(ctx, el) {
  el.addEventListener('input', function () { ctx.typed = true; });
  // The phone's attach button leaves the page for the picker and comes back.
  el.addEventListener('click', function (ev) { if (ev.target.type === 'file') ctx.typed = true; });
}

/** An open editor, unsent text, staged screenshots or a focused field. */
export function hasUnsavedWork(ctx, el) {
  return ctx.typed || ctx.descEditing || ctx.pickerOpen || ctx.editingLinkId != null || ctx.editingCommentId != null
    || el.querySelector('.comment-staged:not([hidden])') != null
    || (el.contains(document.activeElement) && document.activeElement.matches('input, textarea, select'));
}
