"""Read-only disk cleanup report: what folder-explorer's index says is taking a disk's space.

This package only reads. It asks folder-explorer's HTTP API for the facts
(roots, scan state, folder totals, largest files, reclaim matches), ranks
candidates, builds an exact dry-run plan and re-stats a plan's targets. It
holds no delete, move or purge code and never opens an index file or walks a
disk: the cleanup itself is done by the tools the playbook names, after the
person confirms each category (``.claude/skills/disk-cleanup/SKILL.md``).
"""
