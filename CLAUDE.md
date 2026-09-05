# Claude instructions — MicroCapRebuilder

Read and follow [AGENTS.md](AGENTS.md), the shared repository safety, verification,
and completion policy. Read `PROJECT_STATE.md` before substantial work; small
edits do not require a project-wide reading pass.

For dashboard changes, also follow [dashboard/AGENTS.md](dashboard/AGENTS.md).
For subsystem-specific implementation details, read only the relevant section of
[docs/development-notes.md](docs/development-notes.md): architecture and bar-price
basis, data-model gotchas, execution, caching, scans, worktrees, learning, scoring.

Start the dashboard with `./run_dashboard.sh` (API 8001, Vite 5173).
The repository Stop hook is currently unconfigured in `.claude/settings.json`;
verification follows `AGENTS.md`. Do not enable the legacy hook as a substitute:
it classifies all uncommitted files, not changes attributable to the current task.
