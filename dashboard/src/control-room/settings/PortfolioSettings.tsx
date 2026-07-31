import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import ContextDrawer from "../shell/ContextDrawer";
import { crApi } from "../lib/api";
import { usePortfolioConfig } from "../lib/hooks";
import { to } from "../router";

type FieldKind = "text" | "textarea" | "number";

interface FieldDef {
  path: string;
  label: string;
  detail: string;
  kind: FieldKind;
  step?: number;
  min?: number;
  max?: number;
}

interface GroupDef {
  id: string;
  label: string;
  detail: string;
  fields: FieldDef[];
}

const GROUPS: GroupDef[] = [
  {
    id: "mandate",
    label: "Mandate",
    detail: "The PM’s governing objective and investing posture.",
    fields: [
      {
        path: "strategy_dna",
        label: "Strategy DNA",
        detail: "Used by the PM on the next Analyze run.",
        kind: "textarea",
      },
    ],
  },
  {
    id: "construction",
    label: "Portfolio construction",
    detail: "Target allocation and hard concentration controls.",
    fields: [
      {
        path: "risk_per_trade_pct",
        label: "Target allocation per trade (%)",
        detail: "Legacy key; this is a target allocation fraction, not loss at stop.",
        kind: "number",
        min: 0.1,
        max: 100,
        step: 0.1,
      },
      {
        path: "max_position_pct",
        label: "Maximum position (%)",
        detail: "Hard ceiling enforced by the canonical constraint policy.",
        kind: "number",
        min: 0.1,
        max: 100,
        step: 0.1,
      },
      {
        path: "max_invested_pct",
        label: "Maximum invested (%)",
        detail: "Portfolio-wide invested capital ceiling.",
        kind: "number",
        min: 0.1,
        max: 100,
        step: 0.1,
      },
    ],
  },
  {
    id: "risk",
    label: "Risk",
    detail: "Default protection written onto new positions.",
    fields: [
      {
        path: "default_stop_loss_pct",
        label: "Default stop loss (%)",
        detail: "Manual Buy and PM allocation use this when no override is supplied.",
        kind: "number",
        min: 0.1,
        max: 100,
        step: 0.1,
      },
      {
        path: "default_take_profit_pct",
        label: "Default take profit (%)",
        detail: "Default target distance for newly opened positions.",
        kind: "number",
        min: 0.1,
        max: 1000,
        step: 0.1,
      },
    ],
  },
  {
    id: "model",
    label: "Model",
    detail: "Exact configured PM model identifier.",
    fields: [
      {
        path: "ai_model",
        label: "AI model",
        detail: "Sent exactly as entered; no client-side aliasing.",
        kind: "text",
      },
    ],
  },
  {
    id: "discovery",
    label: "Discovery",
    detail: "The candidate universe’s explicit market and liquidity bounds.",
    fields: [
      {
        path: "universe.filters.min_market_cap_m",
        label: "Minimum market cap ($M)",
        detail: "Lower market-cap boundary for discovery.",
        kind: "number",
        min: 0,
        step: 1,
      },
      {
        path: "universe.filters.max_market_cap_m",
        label: "Maximum market cap ($M)",
        detail: "Upper market-cap boundary for discovery.",
        kind: "number",
        min: 0,
        step: 1,
      },
      {
        path: "universe.filters.min_avg_volume",
        label: "Minimum average volume",
        detail: "Minimum average daily share volume.",
        kind: "number",
        min: 0,
        step: 1000,
      },
      {
        path: "universe.filters.min_price",
        label: "Minimum price",
        detail: "Lower price boundary for discovery.",
        kind: "number",
        min: 0,
        step: 0.01,
      },
      {
        path: "universe.filters.max_price",
        label: "Maximum price",
        detail: "Upper price boundary for discovery.",
        kind: "number",
        min: 0,
        step: 0.01,
      },
    ],
  },
];

function readPath(root: Record<string, unknown>, path: string): unknown {
  return path.split(".").reduce<unknown>((value, key) => {
    if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
    return (value as Record<string, unknown>)[key];
  }, root);
}

function writePath(root: Record<string, unknown>, path: string, value: unknown) {
  const keys = path.split(".");
  let node = root;
  keys.forEach((key, index) => {
    if (index === keys.length - 1) {
      node[key] = value;
      return;
    }
    const current = node[key];
    if (!current || typeof current !== "object" || Array.isArray(current)) {
      node[key] = {};
    }
    node = node[key] as Record<string, unknown>;
  });
}

function displayValue(value: unknown): string {
  if (value === undefined) return "Unavailable";
  if (value === null) return "null";
  return String(value);
}

export default function PortfolioSettings({
  pid,
  portfolioName,
}: {
  pid: string;
  portfolioName: string;
}) {
  const queryClient = useQueryClient();
  const config = usePortfolioConfig(pid);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [reviewing, setReviewing] = useState(false);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);

  const changed = useMemo(() => {
    if (!config.data) return [];
    return GROUPS.flatMap((group) =>
      group.fields.flatMap((field) => {
        const before = readPath(config.data!, field.path);
        const raw = draft[field.path] ?? (before == null ? "" : String(before));
        let after: unknown = raw;
        let error: string | null = null;
        if (field.kind === "number") {
          const parsed = Number(raw);
          if (!raw.trim() || !Number.isFinite(parsed)) {
            error = "Enter a finite number.";
          } else if (field.min != null && parsed < field.min) {
            error = `Minimum ${field.min}.`;
          } else if (field.max != null && parsed > field.max) {
            error = `Maximum ${field.max}.`;
          }
          after = parsed;
        } else if (!raw.trim()) {
          error = "This value cannot be empty.";
        }
        return Object.is(before, after) ? [] : [{ field, before, after, error }];
      }),
    );
  }, [config.data, draft]);

  const hasErrors = changed.some((item) => item.error);

  const mutation = useMutation({
    mutationFn: async () => {
      if (!changed.length || hasErrors) throw new Error("No valid settings changes to save.");
      const changes: Record<string, unknown> = {};
      changed.forEach((item) => writePath(changes, item.field.path, item.after));
      return crApi.updateConfig(pid, changes);
    },
    onSuccess: async (response) => {
      setSavedMessage(response.message);
      setReviewing(false);
      setDraft({});
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cr", "config", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "state", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "overview"] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "intelligence-brief", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "dna-profile", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "watchlist", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "scan-status", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "fleet-health"] }),
      ]);
    },
  });

  return (
    <ContextDrawer
      eyebrow="Portfolio configuration"
      title="Settings"
      meta={portfolioName}
      backHref={to.commands(pid)}
      wide
      className="portfolio-settings-drawer"
    >
      <div className="settings-intro">
        <div>
          <span className="microlabel">Validated configuration contract</span>
          <h3>{portfolioName}</h3>
        </div>
        <p>
          Only the fields shown here are edited. Unknown and unsupported config values remain
          untouched, and the server remains the final validator.
        </p>
      </div>

      {config.isLoading ? (
        <div className="settings-loading"><span className="led warn" /> Loading current configuration…</div>
      ) : config.isError ? (
        <div className="settings-error" role="alert">
          <b>Configuration unavailable</b>
          <p>{config.error instanceof Error ? config.error.message : String(config.error)}</p>
          <button type="button" onClick={() => config.refetch()}>Retry</button>
        </div>
      ) : reviewing ? (
        <section className="settings-review">
          <span className="microlabel">Required before / after review</span>
          <h3>Review {changed.length} configuration change{changed.length === 1 ? "" : "s"}</h3>
          <p>
            Saving writes these exact keys, then starts the existing background watchlist rescan.
          </p>
          <div className="config-diff">
            {changed.map((item) => (
              <article key={item.field.path} className={item.error ? "invalid" : ""}>
                <div>
                  <b>{item.field.label}</b>
                  <code>{item.field.path}</code>
                </div>
                <dl>
                  <div><dt>Before</dt><dd>{displayValue(item.before)}</dd></div>
                  <div><dt>After</dt><dd>{displayValue(item.after)}</dd></div>
                </dl>
                {item.error ? <p>{item.error}</p> : null}
              </article>
            ))}
          </div>
          {mutation.isError ? (
            <div className="settings-server-error" role="alert">
              <b>Server rejected this update</b>
              <p>{mutation.error instanceof Error ? mutation.error.message : String(mutation.error)}</p>
            </div>
          ) : null}
          <div className="settings-actions">
            <button type="button" onClick={() => setReviewing(false)}>Back to settings</button>
            <button
              type="button"
              className="save"
              disabled={hasErrors || mutation.isPending}
              onClick={() => mutation.mutate()}
            >
              {mutation.isPending ? "Saving…" : "Confirm & Save Settings"}
            </button>
          </div>
        </section>
      ) : (
        <>
          {savedMessage ? (
            <div className="settings-saved" role="status">
              <span className="led ok" />
              <div><b>Settings saved</b><p>{savedMessage}</p></div>
            </div>
          ) : null}
          <div className="settings-groups">
            {GROUPS.map((group) => (
              <section key={group.id} className="settings-group">
                <header>
                  <span className="microlabel">{group.label}</span>
                  <p>{group.detail}</p>
                </header>
                <div className="settings-fields">
                  {group.fields.map((field) => {
                    const current = readPath(config.data ?? {}, field.path);
                    if (current === undefined || current === null) return null;
                    const issue = changed.find((item) => item.field.path === field.path)?.error;
                    return (
                      <label key={field.path} className={field.kind === "textarea" ? "wide" : ""}>
                        <span>{field.label}</span>
                        {field.kind === "textarea" ? (
                          <textarea
                            rows={7}
                            value={draft[field.path] ?? String(current)}
                            onChange={(event) =>
                              setDraft((values) => ({ ...values, [field.path]: event.target.value }))
                            }
                          />
                        ) : (
                          <input
                            type={field.kind}
                            min={field.min}
                            max={field.max}
                            step={field.step}
                            value={draft[field.path] ?? String(current)}
                            onChange={(event) =>
                              setDraft((values) => ({ ...values, [field.path]: event.target.value }))
                            }
                          />
                        )}
                        <small>{issue ?? field.detail}</small>
                        <code>{field.path}</code>
                      </label>
                    );
                  })}
                </div>
              </section>
            ))}
            <section className="settings-group lifecycle">
              <header>
                <span className="microlabel">Lifecycle</span>
                <p>Status is registry-owned and cannot be written through desk config.</p>
              </header>
              <a href={to.fleetManage}>Open Fleet Portfolio Management →</a>
            </section>
          </div>
          <div className="settings-footer">
            <span>
              {changed.length
                ? `${changed.length} unsaved change${changed.length === 1 ? "" : "s"}`
                : "No unsaved changes"}
            </span>
            <button
              type="button"
              disabled={!changed.length || hasErrors}
              onClick={() => setReviewing(true)}
            >
              Review Changes →
            </button>
          </div>
        </>
      )}
    </ContextDrawer>
  );
}
