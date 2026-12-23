/* task-os — the value a `menu` action asks for before it runs (actions.js).
 *
 * `menu: 'due'` opens the date picker and hands back the phrase; `menu: 'labels'`
 * opens the label picker and hands back `{add, remove}`. The row menu, the
 * keymap and the bulk bar all ask through here, so an action means one picker
 * whichever surface started it. */

'use strict';

import { openLabelPicker } from '../quickadd/labelpick.js';
import { openDatePicker } from '../ui/snooze.js';

/**
 * @param {object} action                  an ACTIONS entry with a `menu`
 * @param {Array<object>} tasks            what it will act on (their summaries)
 * @param {Element} anchor                 what the date popover hangs off
 * @param {(arg: *) => void} onArg         runs once with the answer, never on a cancel
 */
export function askActionArg(action, tasks, anchor, onArg) {
  if (action.menu === 'labels') {
    openLabelPicker({
      title: tasks.length === 1 ? tasks[0].title : tasks.length + ' tasks',
      tasks: tasks,
      onDone: onArg,
    });
    return;
  }
  openDatePicker(tasks[0], anchor, onArg);
}
