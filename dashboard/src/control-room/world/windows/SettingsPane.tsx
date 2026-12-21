// Desk settings: collapsed groups, review before and after, then save. Same fields, checks and calls as Classic.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { crApi } from "../../lib/api";
import { usePmModels, usePortfolioConfig } from "../../lib/hooks";
import { to } from "../../router";
import { derivationToSave, proposalPlan, type DnaProposal } from "../../settings/dnaProposal";
import { changesToSave, inactiveNote, readPath, savesWithRescan, settingsChanges, switchValue, writePath, type FieldDef } from "../../settings/settingsDraft";
import { GROUPS, type GroupDef } from "../../settings/settingsGroups";
import { SourceError } from "../sections/common";
import ClearMemoryPane from "./ClearMemoryPane";
import DnaHistoryPane from "./DnaHistoryPane";

/** Title Case for a label, leaving initials such as PM and DNA alone. */
const label = (s: string) => s.replace(/(^|[\s(])([a-z])/g, (_, a: string, b: string) => a + b.toUpperCase());

function shown(value: unknown, field?: FieldDef): string {
  if (value === undefined) return "Unavailable";
  if (typeof value === "boolean") return value ? "On" : "Off";
  if (value === null) return field?.kind === "limit" ? "No Limit" : "Not Set";
  return String(value);
}

export default function SettingsPane({ pid, name, universe }: { pid: string; name: string; universe?: string }) {
  const qc = useQueryClient();
  const config = usePortfolioConfig(pid);
  const pmModels = usePmModels();
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [nameDraft, setNameDraft] = useState<string | null>(null);
  const [reviewing, setReviewing] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [proposal, setProposal] = useState<DnaProposal | null>(null);
  const [proposalFor, setProposalFor] = useState<string | null>(null);
  const [accepted, setAccepted] = useState<Set<string>>(new Set());
  const nameAfter = nameDraft?.trim() ?? "";
  const nameChanged = nameDraft != null && nameAfter !== name;
  const nameError = nameChanged && !nameAfter ? "The name cannot be empty." : null;

  const groups = useMemo<GroupDef[]>(() => {
    const list = pmModels.data?.models ?? [];
    const current = readPath(config.data ?? {}, "ai_model");
    const options = list.map((m) => ({ value: m.id, label: m.label }));
    if (typeof current === "string" && current && !options.some((o) => o.value === current)) options.push({ value: current, label: current });
    const providerOf = (id: unknown) => list.find((m) => m.id === id)?.provider ?? (String(id).startsWith("gpt-") ? "openai" : "anthropic");
    const modelField: FieldDef = {
      path: "ai_model",
      label: "PM model",
      detail: "Used from the next Analyze run.",
      kind: "model",
      options,
      fallback: pmModels.data?.default,
      writes: (after) => ({ ai_model: after, ai_provider: providerOf(after) }),
    };
    return GROUPS.map((g) => (g.id === "model" ? { ...g, fields: pmModels.data ? [modelField] : [] } : g));
  }, [pmModels.data, config.data]);
  const changed = useMemo(() => settingsChanges(config.data, draft, groups.flatMap((g) => g.fields)), [config.data, draft, groups]);
  const firstError = changed.find((c) => c.error);
  const hasErrors = !!firstError || !!nameError;
  const count = changed.length + (nameChanged ? 1 : 0);
  const dnaEdit = changed.find((c) => c.field.path === "strategy_dna" && !c.error);
  const draftDna = dnaEdit ? String(dnaEdit.after) : undefined;
  const fresh = proposal && draftDna != null && proposalFor === draftDna ? proposal : null;
  const plan = fresh ? proposalPlan(fresh, accepted, new Set(changed.map((c) => c.field.path))) : { apply: [], overridden: [] };
  // The config body Save would send, to say whether it starts a rescan.
  const body = changesToSave(changed);
  plan.apply.forEach((c) => writePath(body, c.path, c.after));
  const rescan = savesWithRescan(body);

  const alignment = useQuery({ queryKey: ["cr", "dna-alignment", pid], queryFn: () => crApi.dnaAlignment(pid), staleTime: 60_000 });
  const propose = useMutation({
    mutationFn: async (dna: string) => ({ dna, result: await crApi.proposeDnaSettings(pid, dna) }),
    onSuccess: ({ dna, result }) => {
      setProposal(result);
      setProposalFor(dna);
      setAccepted(new Set(result.changes.map((c) => c.path)));
    },
  });
  const save = useMutation({
    mutationFn: async () => {
      if (!count || hasErrors) throw new Error("No valid settings changes to save.");
      let message = "";
      if (changed.length) {
        const changes = changesToSave(changed);
        plan.apply.forEach((c) => writePath(changes, c.path, c.after));
        const derivation = derivationToSave(fresh, proposalFor, draftDna);
        if (derivation) changes.dna_derivation = { ...derivation, derived_at: new Date().toISOString() };
        message = (await crApi.updateConfig(pid, changes)).message;
      }
      if (nameChanged) {
        await crApi.renamePortfolio(pid, nameAfter);
        message = [message, `Renamed to ${nameAfter}.`].filter(Boolean).join(" ");
      }
      return { message };
    },
    onSuccess: async (r) => {
      setSaved(r.message);
      setReviewing(false);
      setDraft({});
      setNameDraft(null);
      setProposal(null);
      setProposalFor(null);
      await Promise.all(
        [["config", pid], ["state", pid], ["overview"], ["intelligence-brief", pid], ["dna-profile", pid], ["watchlist", pid], ["scan-status", pid], ["fleet-health"], ["dna-alignment", pid], ["mandate", pid], ["mandate-pass", pid]].map((k) =>
          qc.invalidateQueries({ queryKey: ["cr", ...k] }),
        ),
      );
    },
  });
  const edit = (path: string, value: string) => setDraft((d) => ({ ...d, [path]: value }));

  if (config.isLoading) return <div className="pscroll"><p className="lm-empty">Loading current settings…</p></div>;
  if (config.isError) return <div className="pscroll"><SourceError title="Settings Unavailable" error={config.error} onRetry={() => config.refetch()} /></div>;

  if (reviewing)
    return (
      <>
        <div className="pscroll">
          <h3 style={{ marginTop: 0 }}>Review {count} Change{count === 1 ? "" : "s"}</h3>
          <p className="lm-lead">
            {rescan
              ? "Saving writes these changes, then rescans the watchlist in the background."
              : changed.length
                ? "Saving writes these changes. They take effect at the next Analyze, with no rescan."
                : "Saving renames the desk, with no rescan."}
          </p>
          {nameChanged ? (
            <div className="lm-diff">
              <b>Desk Name</b>
              <div><span>Before</span>{name}</div>
              <div><span>After</span>{nameAfter || "Empty"}</div>
              {nameError ? <p className="neg">{nameError}</p> : null}
            </div>
          ) : null}
          {changed.map((c) => (
            <div key={c.field.path} className="lm-diff">
              <b>
                {label(c.field.label)}{" "}
                <small>{(c.field.writes ? Object.keys(c.field.writes(c.after)) : c.field.paths ?? [c.field.path]).join(", ")}</small>
              </b>
              <div><span>Before</span>{shown(c.before, c.field)}</div>
              <div><span>After</span>{shown(c.after, c.field)}</div>
              {c.error ? <p className="neg">{c.error}</p> : null}
            </div>
          ))}
          {dnaEdit && draftDna != null ? (
            <section className="lm-group">
              <h3>Settings That Follow From The New DNA</h3>
              {fresh ? (
                fresh.changes.length ? (
                  fresh.changes.map((c) => {
                    const manual = plan.overridden.some((x) => x.path === c.path);
                    return (
                      <label key={c.path} className="lm-check">
                        <input
                          type="checkbox"
                          disabled={manual}
                          checked={!manual && accepted.has(c.path)}
                          onChange={(e) =>
                            setAccepted((paths) => {
                              const next = new Set(paths);
                              if (e.target.checked) next.add(c.path);
                              else next.delete(c.path);
                              return next;
                            })
                          }
                        />
                        <span>
                          <b>{label(c.label)}</b> {shown(c.before)} To {shown(c.after)}
                          <small>{manual ? "You edited this field, so your value is kept." : c.why ?? ""}</small>
                        </span>
                      </label>
                    );
                  })
                ) : (
                  <p className="lm-lead">The current settings already fit the new DNA.</p>
                )
              ) : (
                <>
                  <p className="lm-lead">Changing the DNA does not change discovery filters or limits. You can propose matching settings from the new DNA (one AI call, about a minute), then choose which to include. Nothing is saved until you confirm.</p>
                  <button type="button" className="lm-btn" disabled={propose.isPending} onClick={() => propose.mutate(draftDna)}>
                    {propose.isPending ? "Reading The New DNA…" : "Propose Matching Settings"}
                  </button>
                </>
              )}
              {propose.isError ? <p className="lm-warn"><b>That Proposal Failed</b> {(propose.error as Error).message}</p> : null}
            </section>
          ) : null}
          {save.isError ? <p className="lm-warn" role="alert"><b>The Server Rejected This Update</b> {(save.error as Error).message}</p> : null}
        </div>
        <div className="lm-foot">
          <button type="button" className="lm-btn" onClick={() => setReviewing(false)}>Back To Settings</button>
          <button type="button" className="lm-btn pri" disabled={hasErrors || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? "Saving…" : plan.apply.length ? `Confirm And Save, Plus ${plan.apply.length} From DNA` : "Confirm And Save"}
          </button>
        </div>
      </>
    );

  const conf = config.data ?? {};
  const start = readPath(conf, "starting_capital");
  return (
    <>
      <div className="pscroll">
        {saved ? <p className="lm-saved" role="status"><b>Settings Saved</b> {saved}</p> : null}
        {alignment.data?.warnings.length ? (
          <p className="lm-warn" role="status">
            <b>DNA And Settings Disagree</b>
            {alignment.data.warnings.map((w) => `${w.message}${w.examples?.length ? ` e.g. ${w.examples.join(", ")}` : ""}`).join(" ")}
          </p>
        ) : null}
        <section className="lm-group">
          <h3>Desk</h3>
          <label className="lm-fld">
            <span>Desk Name</span>
            <input className="lm-input" type="text" value={nameDraft ?? name} onChange={(e) => setNameDraft(e.target.value)} />
            {nameError ? <small className="neg">{nameError}</small> : null}
          </label>
          <div className="lm-ro"><span>Universe</span><b>{universe ?? "Unavailable"}</b></div>
          <div className="lm-ro"><span>Starting Capital</span><b>{typeof start === "number" ? `$${start.toLocaleString("en-US")}` : "Unavailable"}</b></div>
        </section>
        {groups.map((g) => (
          <details key={g.id} className="lm-group lm-gd" open={g.id === "mandate" || undefined}>
            <summary>{label(g.label)}</summary>
            <p className="lm-lead">{g.detail}</p>
            {g.fields.map((f) => {
              const issue = changed.find((c) => c.field.path === f.path)?.error;
              const note = issue ? <small className="neg">{issue}</small> : <small>{f.detail}</small>;
              if (f.kind === "switch") {
                const on = draft[f.path] != null ? draft[f.path] === "true" : switchValue(conf, f);
                const idle = inactiveNote(conf, draft, f);
                return (
                  <div key={f.path} className={`lm-fld sw${idle ? " inactive" : ""}`}>
                    <div>
                      <span>{label(f.label)}</span>
                      {idle ? <small className="lm-inactive-note">{idle}</small> : null}
                      {note}
                    </div>
                    <button type="button" className={`lm-sw ${on ? "on" : ""}`} role="switch" aria-checked={on} aria-label={f.label} onClick={() => edit(f.path, String(!on))}>
                      <i />
                    </button>
                  </div>
                );
              }
              const current = readPath(conf, f.path);
              if (f.kind === "limit") {
                const val = typeof current === "number" && current !== 999 ? String(current) : "";
                return (
                  <label key={f.path} className="lm-fld">
                    <span>{label(f.label)}</span>
                    <input className="lm-input" type="number" min={f.min} max={f.max} step={f.step} placeholder="No Limit" value={draft[f.path] ?? val} onChange={(e) => edit(f.path, e.target.value)} />
                    {note}
                  </label>
                );
              }
              if (f.kind === "model") {
                const val = typeof current === "string" && current ? current : f.fallback ?? "";
                return (
                  <label key={f.path} className="lm-fld">
                    <span>{label(f.label)}</span>
                    <select className="lm-input" value={draft[f.path] ?? val} onChange={(e) => edit(f.path, e.target.value)}>
                      {(f.options ?? []).map((o) => (
                        <option key={o.value} value={o.value}>
                          {o.label}
                          {!current && o.value === f.fallback ? " (Default)" : ""}
                        </option>
                      ))}
                    </select>
                    {note}
                  </label>
                );
              }
              if (current === undefined || current === null) return null;
              return (
                <label key={f.path} className="lm-fld">
                  <span>{label(f.label)}</span>
                  {f.kind === "textarea" ? (
                    <textarea className="lm-input" rows={9} value={draft[f.path] ?? String(current)} onChange={(e) => edit(f.path, e.target.value)} />
                  ) : (
                    <input className="lm-input" type={f.kind} min={f.min} max={f.max} step={f.step} value={draft[f.path] ?? String(current)} onChange={(e) => edit(f.path, e.target.value)} />
                  )}
                  {note}
                </label>
              );
            })}
            {g.id === "mandate" ? <DnaHistoryPane pid={pid} config={config.data} blocked={count > 0} /> : null}
            {g.id === "memory" ? <ClearMemoryPane pid={pid} name={name} /> : null}
          </details>
        ))}
        <section className="lm-group">
          <h3>Lifecycle</h3>
          <p className="lm-lead">Pausing, promoting and deleting a desk live with the rest of the fleet.</p>
          <a className="lm-btn" href={to.fleetManage} style={{ textDecoration: "none" }}>Open Lifecycle</a>
        </section>
      </div>
      <div className="lm-foot">
        <span className={hasErrors ? "neg" : undefined}>
          {nameError ?? (firstError ? `${label(firstError.field.label)}: ${firstError.error}` : count ? `${count} Unsaved Change${count === 1 ? "" : "s"}` : "No Unsaved Changes")}
        </span>
        <button type="button" className="lm-btn pri" disabled={!count || hasErrors} onClick={() => setReviewing(true)}>Review Changes</button>
      </div>
    </>
  );
}
