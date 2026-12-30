# Glossary

This app's own words. Read it, and the fleet glossary (`docs/fleet-glossary.md`), before naming anything. A fleet term is used as the fleet glossary defines it and never defined here again. Add a term when a decision settles it, in the PR that applies it. Format: docs/glossary.md in project-scaffolding.

<!-- One entry per term, replacing the example below:

**Widget pane**: The panel that shows one widget. It opens from the home view.\
_Avoid_: gizmo panel\
_Spellings_: widget sheet
-->

**Copy**: One person's task-os with its own database, among those sharing one folder.\
_Avoid_: sync node, sync replica

**Batch**: A file of one copy's changes on the shared folder; it never changes once written.\
_Avoid_: sync segment

**List**: This app's first tab: every open task by when it is due. Its internal ids and route stay `today`; "today" in user-facing text means the date.

**Planner**: This app's own task view: a week planner, with the status columns behind a segment.\
_Avoid_: task board, board tab, board view
