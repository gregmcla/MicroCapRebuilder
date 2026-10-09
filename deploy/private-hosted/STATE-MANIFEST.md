# State and recovery manifest

Whole-state capture is byte-preserving and inventories hidden files recursively. It does not infer the desk set from lifecycle or configs. Unregistered, retired and paused history is included. Trading reads for semantic verification go only through portfolio_state; raw copying/hash inventory never normalizes CSVs.

| Root / category | Treatment |
|---|---|
| data/portfolios.json and every portfolios/** subtree | Required canonical state: configs, trading books, journals, scores, learning/evaluation, approvals, pending drafts, executing/retry claims and execution_recovery; include unknown durable files. |
| data/telegram/pending/** and other hidden/shared state | Included recursively; callbacks stay tied to original message/chat/trace/mode, old or trace-less callbacks fail closed. |
| data/shared caches, market_store, yf_cache, metadata | Included as a whole tree; scan-only store remains excluded from execution decision paths. |
| data/backups/** | Excluded from routine snapshots to avoid recursion; preserve every existing directory in a separately verified legacy archive at the later authorized migration. Never prune it. |
| data/backups/watchlist/{id}/watchlist_DATE.jsonl | First pre-save watchlist safety copy each day, using `_global` for the legacy no-desk path. Excluded with data/backups/**; current portfolios/**/watchlist.jsonl (or data/watchlist.jsonl) remains in every native whole-state capture. These copies are supplementary, not the whole-state recovery authority, and are not enrolled into managed rotation by this path change. Existing copies/legacy archives are never moved or pruned. |
| data/reports/** | Derived CLI report output, included with the whole data tree. The API report endpoint returns text without creating this output file. |
| cron/logs/** | Required operational/catch-up receipts. Logs may contain sensitive history; 0700/0600 backup permissions and restricted server access required. |
| recovery/BUILD-MANIFEST.json | Required final implementation provenance. |
| recovery/source-package.tar.gz | Required exact code/frontend recovery artifact. |
| recovery/runtime.env | Required nonsecret installed runtime configuration. Never include credentials.env here. |
| credentials.env, API tokens, SSH/Tailscale credentials | Not in code or native snapshots; owner supplies through an interactive secure channel and re-enters/revokes as appropriate during recovery. Never paste values into chat. |
| nginx/unit/policy templates and dependency pins | In source package. Preserve any approved installed deviations in recovery/config/ during the server phase; do not silently assume templates match installed settings. |
| /run/mcr/** | Ephemeral admission/cgroup coordination; never recover armed/fenced/writer locks as authority. Canonical admission is recreated by offline root startup checks after an ordinary reboot; restore/clone/migration need explicit fencing and manual activation. |
| /etc/mcr/activation.json, instance-id, operator-fenced | Root-controlled persistent authority; install/review separately. A copied image may copy these records, so they cannot prove continuity. Restore/clone procedures must fence writers before boot. |
| /etc/mcr/retention/** and managed backup namespace | Root-only seal key and protected policy; exclude the key from native payload and source package. NEW receipts confer eligibility; preserve legacy/incomplete/unknown archives. Provider image recovery requires enrollment/key review and inode validation before rotation. |
| empty .write.lock/.worker.lock/*.slot.lock/*.pending.lock | Classified ephemeral locks excluded. Unknown or nonempty locks remain included for inspection. |
| external processes/paths | Stop gate: inventory mcr UID, root/operator writers, open descriptors, running jobs and external state before first server snapshot. Unclassified writer or state root blocks migration. |

Internal symlinks and special state files are rejected rather than followed. Root data may be the approved installed symlink into /var/lib/mcr/data. Backup/control output overlap with sources is rejected. A source change detected during capture leaves an incomplete copy, never a completed receipt. Completed snapshot manifest validates archive SHA-256 plus each file's exact bytes and safe paths before fresh-target extraction. Semantic restore checks holdings/transaction reconciliation, cash sanity, evaluation hash chain, registry/config readability and pending-state structure without fetching prices or invoking providers.

Native recovery includes all current state. A book snapshot is a supplementary pre-execution recovery point, not a complete system restore. The source package contains no desk data, live state or credentials. File hash receipts and logs are local artifacts; do not upload them without the next approval.
