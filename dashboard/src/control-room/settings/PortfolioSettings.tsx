import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import ContextDrawer from "../shell/ContextDrawer";
import { crApi } from "../lib/api";
import { usePortfolioConfig } from "../lib/hooks";
import { to } from "../router";
import {
  changesToSave,
  readPath,
  settingsChanges,
  switchValue,
  writePath,
  type FieldDef,
} from "./settingsDraft";
import { derivationToSave, proposalPlan, type DnaProposal } from "./dnaProposal";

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
    id: "memory",
    label: "Memory",
    detail: "What the PM remembers between runs.",
    fields: [
      {
        path: "memory_enabled",
        paths: ["memory_enabled", "journal_enabled"],
        label: "Memory",
        detail:
          "Off: Analyze reads no journal, lessons, past trades, rejections or performance notes, " +
          "and nothing new is written. Nothing is deleted; turning it back on restores them.",
        kind: "switch",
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

function displayValue(value: unknown): string {
  if (value === undefined) return "Unavailable";
  if (typeof value === "boolean") return value ? "On" : "Off";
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
  const [proposal, setProposal] = useState<DnaProposal | null>(null);
  const [proposalFor, setProposalFor] = useState<string | null>(null);
  const [accepted, setAccepted] = useState<Set<string>>(new Set());

  const changed = useMemo(
    () => settingsChanges(config.data, draft, GROUPS.flatMap((group) => group.fields)),
    [config.data, draft],
  );

  const hasErrors = changed.some((item) => item.error);
  const dnaEdit = changed.find((item) => item.field.path === "strategy_dna" && !item.error);
  const draftDna = dnaEdit ? String(dnaEdit.after) : undefined;
  const freshProposal = proposal && draftDna != null && proposalFor === draftDna ? proposal : null;
  const plan = freshProposal
    ? proposalPlan(freshProposal, accepted, new Set(changed.map((item) => item.field.path)))
    : { apply: [], overridden: [] };

  const alignment = useQuery({
    queryKey: ["cr", "dna-alignment", pid],
    queryFn: () => crApi.dnaAlignment(pid),
    staleTime: 60_000,
  });

  const propose = useMutation({
    mutationFn: async (dna: string) => ({ dna, result: await crApi.proposeDnaSettings(pid, dna) }),
    onSuccess: ({ dna, result }) => {
      setProposal(result);
      setProposalFor(dna);
      setAccepted(new Set(result.changes.map((change) => change.path)));
    },
  });

  const mutation = useMutation({
    mutationFn: async () => {
      if (!changed.length || hasErrors) throw new Error("No valid settings changes to save.");
      const changes = changesToSave(changed);
      plan.apply.forEach((change) => writePath(changes, change.path, change.after));
      const derivation = derivationToSave(freshProposal, proposalFor, draftDna);
      if (derivation) changes.dna_derivation = { ...derivation, derived_at: new Date().toISOString() };
      return crApi.updateConfig(pid, changes);
    },
    onSuccess: async (response) => {
      setSavedMessage(response.message);
      setReviewing(false);
      setDraft({});
      setProposal(null);
      setProposalFor(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cr", "config", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "state", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "overview"] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "intelligence-brief", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "dna-profile", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "watchlist", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "scan-status", pid] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "fleet-health"] }),
        queryClient.invalidateQueries({ queryKey: ["cr", "dna-alignment", pid] }),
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
                  <code>{(item.field.paths ?? [item.field.path]).join(" + ")}</code>
                </div>
                <dl>
                  <div><dt>Before</dt><dd>{displayValue(item.before)}</dd></div>
                  <div><dt>After</dt><dd>{displayValue(item.after)}</dd></div>
                </dl>
                {item.error ? <p>{item.error}</p> : null}
              </article>
            ))}
          </div>
          {dnaEdit && draftDna != null ? (
            <section className="dna-proposal">
              <span className="microlabel">Settings that follow from the new DNA</span>
              {freshProposal ? (
                freshProposal.changes.length ? (
                  <ul>
                    {freshProposal.changes.map((change) => {
                      const manual = plan.overridden.some((item) => item.path === change.path);
                      return (
                        <li key={change.path} className={manual ? "overridden" : ""}>
                          <label>
                            <input
                              type="checkbox"
                              disabled={manual}
                              checked={!manual && accepted.has(change.path)}
                              onChange={(event) =>
                                setAccepted((paths) => {
                                  const next = new Set(paths);
                                  if (event.target.checked) next.add(change.path);
                                  else next.delete(change.path);
                                  return next;
                                })
                              }
                            />
                            <b>{change.label}</b>
                            <span>{displayValue(change.before)} → {displayValue(change.after)}</span>
                          </label>
                          <small>{manual ? "You edited this field above; your value is kept." : change.why ?? ""}</small>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <p>The current settings already fit the new DNA.</p>
                )
              ) : (
                <>
                  <p>
                    Changing the DNA does not change discovery filters or limits. Propose
                    matching settings from the new DNA (one AI call, about a minute), then
                    choose which to include. Nothing is saved until you confirm.
                  </p>
                  <button
                    type="button"
                    disabled={propose.isPending}
                    onClick={() => propose.mutate(draftDna)}
                  >
                    {propose.isPending ? "Reading the new DNA…" : "Propose Matching Settings"}
                  </button>
                </>
              )}
              {propose.isError ? (
                <p className="error" role="alert">
                  {propose.error instanceof Error ? propose.error.message : String(propose.error)}
                </p>
              ) : null}
            </section>
          ) : null}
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
              {mutation.isPending
                ? "Saving…"
                : plan.apply.length
                  ? `Confirm & Save (+${plan.apply.length} from DNA)`
                  : "Confirm & Save Settings"}
            </button>
          </div>
        </section>
      ) : (
        <>
          {alignment.data?.warnings.length ? (
            <div className="dna-alignment" role="status">
              <span className="led warn" />
              <div>
                <b>DNA and settings disagree</b>
                {alignment.data.warnings.map((warning) => (
                  <p key={warning.code}>
                    {warning.message}
                    {warning.examples?.length ? ` e.g. ${warning.examples.join(", ")}` : ""}
                  </p>
                ))}
              </div>
            </div>
          ) : null}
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
                    if (field.kind === "switch") {
                      const on = draft[field.path] != null
                        ? draft[field.path] === "true"
                        : switchValue(config.data ?? {}, field);
                      return (
                        <label key={field.path} className="switch">
                          <span>{field.label}</span>
                          <span className="switch-row">
                            <input
                              type="checkbox"
                              role="switch"
                              aria-checked={on}
                              checked={on}
                              onChange={(event) =>
                                setDraft((values) => ({
                                  ...values,
                                  [field.path]: String(event.target.checked),
                                }))
                              }
                            />
                            <b>{on ? "On" : "Off"}</b>
                          </span>
                          <small>{field.detail}</small>
                          <code>{(field.paths ?? [field.path]).join(" + ")}</code>
                        </label>
                      );
                    }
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
