import type { PendingSlot } from "../lib/types";

/** A launch route may initially read the previous run's cached progress doc.
 *  Only a document created at or after the click belongs to this launch. */
export function progressBelongsToLaunch(
  startedAt: string | undefined,
  launchMs: number | null,
): boolean {
  if (launchMs == null) return true;
  if (!startedAt) return false;
  const startedMs = Date.parse(startedAt);
  return Number.isFinite(startedMs) && startedMs >= launchMs;
}

/** Completion is not enough for handoff: the pending packet must be the one
 *  named by the completed progress document, never a leftover slot. */
export function pendingPacketMatches(
  slot: PendingSlot | undefined,
  completedTraceId: string | null,
  requireTrace: boolean,
): boolean {
  if (!slot || slot.pending === false) return false;
  if (completedTraceId) return slot.trace_id === completedTraceId;
  return !requireTrace;
}
