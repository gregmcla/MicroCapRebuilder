import { to, type PortfolioPanel, type PortfolioWorkspace } from "../router";

export default function WorkspaceNav({
  portfolioId,
  workspace,
  panel,
}: {
  portfolioId: string;
  workspace: PortfolioWorkspace;
  panel: PortfolioPanel | null;
}) {
  const workspaceLinks: Array<[PortfolioWorkspace, string]> = [
    ["positions", "Positions"],
    ["watchlist", "Watchlist"],
    ["history", "History"],
  ];

  return (
    <nav className="workspace-nav" aria-label="Portfolio workspace">
      <span className="microlabel workspace-label">Portfolio workspace</span>
      <div className="workspace-links">
        {workspaceLinks.map(([key, label]) => (
          <a
            key={key}
            className={workspace === key && !panel ? "on" : ""}
            href={to.workspace(portfolioId, key)}
            aria-current={workspace === key && !panel ? "page" : undefined}
          >
            {label}
          </a>
        ))}
      </div>
      <div className="workspace-tools">
        <a
          className={panel === "commands" ? "on" : ""}
          href={to.commands(portfolioId)}
          title="Analyze, scan, update prices, manual trades, emergency actions"
          aria-current={panel === "commands" ? "page" : undefined}
        >
          Commands
        </a>
        <a
          className={panel === "settings" ? "on" : ""}
          href={to.settings(portfolioId)}
          aria-current={panel === "settings" ? "page" : undefined}
        >
          Settings
        </a>
        <a
          className={panel === "journal" ? "on" : ""}
          href={to.journal(portfolioId)}
          aria-current={panel === "journal" ? "page" : undefined}
        >
          Journal
        </a>
        <a
          className={panel === "intelligence" ? "on" : ""}
          href={to.intelligence(portfolioId)}
          aria-current={panel === "intelligence" ? "page" : undefined}
        >
          Intelligence
        </a>
        <a href={to.operations(portfolioId)}>Operations</a>
      </div>
    </nav>
  );
}
