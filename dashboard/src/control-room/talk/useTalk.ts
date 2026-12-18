/** Talk First: one chat with a desk's PM, shared by the Classic drawer and
 *  the Liquid Metal window. Opening starts a chat (no model call) unless this
 *  tab already has one for the desk; a reload reopens it. */

import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { crApi } from "../lib/api";
import { useTalkChat, useTalkProgress } from "../lib/hooks";
import type { OperatorPlan, PlanItems, TalkRecord } from "../lib/types";
import {
  asOfLine, ceilingMessage, latestDraft, storeChat, storedChat, talkErrorText, transcript, usageLine,
  type TranscriptItem,
} from "./talkModel";

export interface TalkState {
  /** starting: no chat yet; failed: the chat could not be opened. */
  phase: "starting" | "failed" | "ready";
  startError: string | null;
  asOf: string | null;
  usage: string | null;
  items: TranscriptItem[];
  /** Greg's message while the PM answers it. */
  pendingText: string | null;
  makingPlan: boolean;
  running: boolean;
  /** The PM's thinking summary so far, while a turn runs. */
  thinking: string;
  error: string | null;
  ceiling: string | null;
  draft: TalkRecord | null;
  approved: OperatorPlan | null;
  approving: boolean;
  approveError: string | null;
  /** The message box. A message that did not go through comes back here. */
  text: string;
}

export interface TalkActions {
  setText(text: string): void;
  send(): void;
  makePlan(): void;
  approve(plan: PlanItems, draftId: string): Promise<OperatorPlan>;
  newChat(): void;
}

const status = (err: unknown) => (err as { status?: number } | null)?.status;

export function useTalk(pid: string): { state: TalkState; actions: TalkActions } {
  const qc = useQueryClient();
  const [chatId, setChatId] = useState<string | null>(() => storedChat(pid));
  const [approvedDraft, setApprovedDraft] = useState<string | null>(null);
  const [text, setText] = useState("");
  const starting = useRef(false);

  const start = useMutation({
    mutationFn: () => crApi.startTalk(pid),
    onSuccess: (r) => {
      storeChat(pid, r.chat_id);
      setChatId(r.chat_id);
    },
    onSettled: () => {
      starting.current = false;
    },
  });
  const chat = useTalkChat(pid, chatId);

  // A chat this tab remembers but the server no longer has: start a new one,
  // which replaces it in this tab's memory.
  const gone = !!chatId && status(chat.error) === 404;
  const { isIdle: startIdle, mutate: startChat } = start;
  useEffect(() => {
    if ((!chatId || gone) && startIdle && !starting.current) {
      starting.current = true;
      startChat();
    }
  }, [chatId, gone, startIdle, startChat]);

  const refresh = () => qc.invalidateQueries({ queryKey: ["cr", "talk", pid, chatId] });
  const turn = useMutation({
    mutationFn: (message: string) => crApi.talkTurn(pid, chatId!, message),
    onMutate: () => setText(""),
    // The message did not go through: give it back unless something new was typed.
    onError: (_err, message) => setText((typed) => typed || message),
    onSettled: refresh,
  });
  const draft = useMutation({
    mutationFn: () => crApi.talkPlanDraft(pid, chatId!),
    onSettled: refresh,
  });
  const approve = useMutation({
    mutationFn: ({ plan, draftId }: { plan: PlanItems; draftId: string }) => crApi.approvePlan(pid, plan, chatId, draftId),
    onSuccess: (_plan, vars) => {
      setApprovedDraft(vars.draftId);
      void qc.invalidateQueries({ queryKey: ["cr", "operator-plan", pid] });
    },
  });

  const records = chat.data?.records ?? [];
  const running = turn.isPending || draft.isPending || !!chat.data?.busy;
  const progress = useTalkProgress(pid, chatId, running);
  const lastError = turn.error ?? draft.error ?? (gone ? null : chat.error);
  const latest = latestDraft(records);

  const state: TalkState = {
    phase: chatId && chat.data && !gone ? "ready" : start.isError || (chat.isError && !gone) ? "failed" : "starting",
    startError: start.error ? talkErrorText(start.error) : chat.isError && !gone && !chat.data ? talkErrorText(chat.error) : null,
    asOf: chat.data ? asOfLine(chat.data.as_of) : null,
    usage: chat.data ? usageLine(chat.data.spent_usd, chat.data.ceiling_usd) : null,
    items: transcript(records),
    // Greg's message while it is answered, unless a refresh already shows it.
    pendingText: turn.isPending && !(records.at(-1)?.type === "user" && records.at(-1)?.text === turn.variables) ? turn.variables ?? null : null,
    makingPlan: draft.isPending,
    running,
    thinking: running ? (progress.data?.status === "running" ? progress.data.thinking ?? "" : "") : "",
    error: lastError && !ceilingMessage(lastError) ? talkErrorText(lastError) : null,
    ceiling: ceilingMessage(turn.error) ?? ceilingMessage(draft.error),
    draft: latest && latest.draft_id !== approvedDraft ? latest : null,
    approved: approve.data && approvedDraft && approvedDraft === latest?.draft_id ? approve.data : null,
    approving: approve.isPending,
    approveError: approve.error ? talkErrorText(approve.error) : null,
    text,
  };

  const actions: TalkActions = {
    setText,
    send: () => {
      const t = text.trim();
      if (!t || running || !chatId) return;
      draft.reset();
      turn.mutate(t);
    },
    makePlan: () => {
      if (running || !chatId) return;
      turn.reset();
      approve.reset();
      draft.mutate();
    },
    approve: (plan, draftId) => approve.mutateAsync({ plan, draftId }),
    newChat: () => {
      if (running) return;
      storeChat(pid, null);
      turn.reset();
      draft.reset();
      approve.reset();
      start.reset();
      setApprovedDraft(null);
      setText("");
      setChatId(null);
    },
  };
  return { state, actions };
}
