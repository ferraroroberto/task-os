"""Team sync: several copies of task-os share their tasks through one folder.

Each copy keeps its own database. The shared folder holds, per copy, a queue of
change batches that never change once written; no file there is ever written by two
copies. ``docs/integrations/team-sync.md`` has the design.

Nothing here is imported while the ``team_sync`` block is off
(``app/webapp/team_sync.py`` is the one door).

- ``events``    one change, as a JSON line
- ``store``     this copy's bookkeeping tables
- ``state``     a local row as the fields every copy shares
- ``triggers``  the database triggers that notice a local edit
- ``capture``   local edits turned into events
- ``merge``     other copies' events merged into the shared state
- ``graph``     what the shared state says is alive, and under what
- ``materialise`` the local tables brought to the shared state, through ``writes``
- ``conflicts`` the list of what met, and the choices in it
- ``share``     every file call on the shared folder
- ``snapshot``  one copy's shared state, for someone joining or long offline
- ``housekeeping`` this copy's old batches removed, and the folder counted
- ``engine``    one sync cycle
- ``service``   the background thread and the status Settings shows
"""
