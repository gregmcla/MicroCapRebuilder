import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import ContextDrawer from "../shell/ContextDrawer";
import { crApi } from "../lib/api";
import { usePmModels, usePortfolioConfig } from "../lib/hooks";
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
import { RISK_CONTROL_FIELDS } from "./riskControls";
import ClearMemory from "./ClearMemory";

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
      {
        path: "max_positions",
        label: "Maximum positions",
        detail: "Most names the desk may hold at once. Leave blank for no limit.",
        kind: "limit",
        min: 1,
        max: 998,
        step: 1,
        writes: (after) =>
          after == null
            ? { max_positions: null, enforce_max_positions: false, "constraint_enforcement.max_positions": "disabled" }
            : { max_positions: after, enforce_max_positions: true, "constraint_enforcement.max_positions": "hard" },
      },
      {
        path: "max_loss_at_stop_pct",
        label: "Maximum loss at stop (%)",
        detail: "Most any one position may lose, as a share of equity, if its stop fills.",
        kind: "number",
        min: 0.01,
        max: 100,
        step: 0.05,
        writes: (after) => ({ max_loss_at_stop_pct: after, max_loss_at_stop_source: "explicit" }),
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
      {
        path: "regime.enabled",
        label: "Market Regime",
        detail:
          "On: the PM sees the market regime, and a regime stop can tighten a position's stop. " +
          "Off: both are removed, so a position's stop comes from the PM's stop, the trailing stop or the volatility stop. " +
          "The label is still recorded on trades for comparison.",
        kind: "switch",
      },
    ],
  },
  {
    id: "risk-controls",
    label: "Risk controls",
    detail: "Optional trading rules, each off by default. Off means the desk trades exactly as before.",
    fields: RISK_CONTROL_FIELDS,
  },
  {
    id: "model",
    label: "Model",
    detail: "The model that runs this desk’s Analyze.",
    // Filled in from the server's model list (modelField below).
    fields: [],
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

function displayValue(value: unknown, field?: FieldDef): string {
  if (value === undefined) return "Unavailable";
  if (typeof value === "boolean") return value ? "On" : "Off";
  if (value === null) return field?.kind === "limit" ? "No limit" : "null";
  return String(value);
}

function money(value: unknown): string {
  return typeof value === "number" && Number.isFinite(value) ? `$${value.toLocaleString()}` : "Unavailable";
}

export default function PortfolioSettings({
  pid,
  portfolioName,
  universe,
}: {
  pid: string;
  portfolioName: string;
  universe?: string;
}) {
  const queryClient = useQueryClient();
  const config = usePortfolioConfig(pid);
  const [draft, setDraft] = useState<Record<string, string>>({});
  // The display name lives in the portfolio registry, not desk config, so it
  // saves through the rename endpoint alongside the config write.
  const [nameDraft, setNameDraft] = useState<string | null>(null);
  const nameAfter = nameDraft?.trim() ?? "";
  const nameChanged = nameDraft != null && nameAfter !== portfolioName;
  const nameError = nameChanged && !nameAfter ? "The name cannot be empty." : null;
  const [reviewing, setReviewing] = useState(false);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);
  const [proposal, setProposal] = useState<DnaProposal | null>(null);
  const [proposalFor, setProposalFor] = useState<string | null>(null);
  const [accepted, setAccepted] = useState<Set<string>>(new Set());

  const pmModels = usePmModels();
  const groups = useMemo<GroupDef[]>(() => {
    const list = pmModels.data?.models ?? [];
    const current = readPath(config.data ?? {}, "ai_model");
    const options = list.map((model) => ({ value: model.id, label: model.label }));
    // A desk on a model outside the list keeps it as a choice.
    if (typeof current === "string" && current && !options.some((o) => o.value === current)) {
      options.push({ value: current, label: current });
    }
    const providerOf = (id: unknown) =>
      list.find((model) => model.id === id)?.provider ?? (String(id).startsWith("gpt-") ? "openai" : "anthropic");
    const modelField: FieldDef = {
      path: "ai_model",
      label: "PM model",
      detail: "Used from the next Analyze run.",
      kind: "model",
      options,
      fallback: pmModels.data?.default,
      writes: (after) => ({ ai_model: after, ai_provider: providerOf(after) }),
    };
    return GROUPS.map((group) =>
      group.id === "model" ? { ...group, fields: pmModels.data ? [modelField] : [] } : group,
    );
  }, [pmModels.data, config.data]);
  const changed = useMemo(
    () => settingsChanges(config.data, draft, groups.flatMap((group) => group.fields)),
    [config.data, draft, groups],
  );

  const hasErrors = changed.some((item) => item.error) || Boolean(nameError);
  const changeCount = changed.length + (nameChanged ? 1 : 0);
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
      if (!changeCount || hasErrors) throw new Error("No valid settings changes to save.");
      let message = "";
      if (changed.length) {
        const changes = changesToSave(changed);
        plan.apply.forEach((change) => writePath(changes, change.path, change.after));
        const derivation = derivationToSave(freshProposal, proposalFor, draftDna);
        if (derivation) changes.dna_derivation = { ...derivation, derived_at: new Date().toISOString() };
        message = (await crApi.updateConfig(pid, changes)).message;
      }
      if (nameChanged) {
        await crApi.renamePortfolio(pid, nameAfter);
        message = [message, `Renamed to ${nameAfter}.`].filter(Boolean).join(" ");
      }
      return { message };
    },
    onSuccess: async (response) => {
      setSavedMessage(response.message);
      setReviewing(false);
      setDraft({});
      setNameDraft(null);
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
          <h3>Review {changeCount} configuration change{changeCount === 1 ? "" : "s"}</h3>
          <p>
            Saving writes these exact keys, then starts the existing background watchlist rescan.
          </p>
          <div className="config-diff">
            {nameChanged ? (
              <article className={nameError ? "invalid" : ""}>
                <div>
                  <b>Portfolio name</b>
                  <code>registry name</code>
                </div>
                <dl>
                  <div><dt>Before</dt><dd>{portfolioName}</dd></div>
                  <div><dt>After</dt><dd>{nameAfter || "—"}</dd></div>
                </dl>
                {nameError ? <p>{nameError}</p> : null}
              </article>
            ) : null}
            {changed.map((item) => (
              <article key={item.field.path} className={item.error ? "invalid" : ""}>
                <div>
                  <b>{item.field.label}</b>
                  <code>
                    {(item.field.writes
                      ? Object.keys(item.field.writes(item.after))
                      : item.field.paths ?? [item.field.path]).join(" + ")}
                  </code>
                </div>
                <dl>
                  <div><dt>Before</dt><dd>{displayValue(item.before, item.field)}</dd></div>
                  <div><dt>After</dt><dd>{displayValue(item.after, item.field)}</dd></div>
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
            <section className="settings-group">
              <header>
                <span className="microlabel">Desk</span>
                <p>What the desk was set up with when it was created.</p>
              </header>
              <div className="settings-fields">
                <label>
                  <span>Portfolio name</span>
                  <input
                    type="text"
                    value={nameDraft ?? portfolioName}
                    onChange={(event) => setNameDraft(event.target.value)}
                  />
                  <small>{nameError ?? "The display name used across the Control Room."}</small>
                  <code>registry name</code>
                </label>
                <label>
                  <span>Universe</span>
                  <input type="text" value={universe ?? "Unavailable"} readOnly disabled />
                  <small>The preset chosen at creation. The market-cap range below sets what is scanned now.</small>
                  <code>registry universe</code>
                </label>
                <label>
                  <span>Starting capital</span>
                  <input type="text" value={money(readPath(config.data ?? {}, "starting_capital"))} readOnly disabled />
                  <small>Set at creation. Changing it would restate the desk’s returns, so it is read-only.</small>
                  <code>starting_capital</code>
                </label>
              </div>
            </section>
            {groups.map((group) => (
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
                        <div key={field.path} className="settings-switch">
                          <span>{field.label}</span>
                          <div className="settings-switch-row">
                            <button
                              type="button"
                              className={"switch" + (on ? " on" : "")}
                              role="switch"
                              aria-checked={on}
                              aria-label={field.label}
                              onClick={() =>
                                setDraft((values) => ({ ...values, [field.path]: String(!on) }))
                              }
                            />
                            <b className={on ? "on" : ""}>{on ? "On" : "Off"}</b>
                          </div>
                          <small>{field.detail}</small>
                          <code>{(field.paths ?? [field.path]).join(" + ")}</code>
                        </div>
                      );
                    }
                    const current = readPath(config.data ?? {}, field.path);
                    const issue = changed.find((item) => item.field.path === field.path)?.error;
                    if (field.kind === "limit") {
                      const shown = typeof current === "number" && current !== 999 ? String(current) : "";
                      return (
                        <label key={field.path}>
                          <span>{field.label}</span>
                          <input
                            type="number"
                            min={field.min}
                            max={field.max}
                            step={field.step}
                            placeholder="No limit"
                            value={draft[field.path] ?? shown}
                            onChange={(event) =>
                              setDraft((values) => ({ ...values, [field.path]: event.target.value }))
                            }
                          />
                          <small>{issue ?? field.detail}</small>
                          <code>{field.path}</code>
                        </label>
                      );
                    }
                    if (field.kind === "model") {
                      const shown = typeof current === "string" && current ? current : field.fallback ?? "";
                      return (
                        <label key={field.path}>
                          <span>{field.label}</span>
                          <select
                            value={draft[field.path] ?? shown}
                            onChange={(event) =>
                              setDraft((values) => ({ ...values, [field.path]: event.target.value }))
                            }
                          >
                            {(field.options ?? []).map((option) => (
                              <option key={option.value} value={option.value}>
                                {option.label}
                                {!current && option.value === field.fallback ? " (default)" : ""}
                              </option>
                            ))}
                          </select>
                          <small>{issue ?? field.detail}</small>
                          <code>ai_model + ai_provider</code>
                        </label>
                      );
                    }
                    if (current === undefined || current === null) return null;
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
                  {group.id === "memory" ? <ClearMemory pid={pid} portfolioName={portfolioName} /> : null}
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
              {changeCount
                ? `${changeCount} unsaved change${changeCount === 1 ? "" : "s"}`
                : "No unsaved changes"}
            </span>
            <button
              type="button"
              disabled={!changeCount || hasErrors}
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
