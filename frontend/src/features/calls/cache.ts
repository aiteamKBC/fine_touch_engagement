/**
 * Applying a call returned by the server to the cached workspace and overview, so the screen
 * shows the confirmed state at once instead of waiting for the next poll. Only fields the server
 * has just confirmed are changed; everything else (figures, the presence state an agent returns
 * to after a call) is left to the background refresh that always follows.
 */
import { type QueryClient, type QueryKey, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { type ActiveCall, type Call, isOpen, type Overview, type Workspace } from "./api";

/** Insert or replace by id, keeping the list ordered by start time (newest first). */
function upsertNewestFirst(calls: Call[], call: Call): Call[] {
  if (calls.some((item) => item.id === call.id)) {
    return calls.map((item) => (item.id === call.id ? call : item));
  }
  const index = calls.findIndex((item) => item.started_at < call.started_at);
  return index === -1 ? [...calls, call] : [...calls.slice(0, index), call, ...calls.slice(index)];
}

export function withCallInWorkspace(workspace: Workspace, call: Call): Workspace {
  if (isOpen(call)) {
    // A started or updated call is the agent's current call; starting one puts the agent on call.
    const presence =
      workspace.presence.state === "on_call"
        ? workspace.presence
        : {
            ...workspace.presence,
            state: "on_call" as const,
            since: call.started_at,
            wrap_up_until: null,
            wrap_up_call_id: null,
          };
    // Transfer details are not part of a call response: keep the known ones for the same call.
    const previous = workspace.active_call?.id === call.id ? workspace.active_call : null;
    const active: ActiveCall = {
      ...call,
      transfer: previous?.transfer ?? null,
      transferred_from: previous?.transferred_from ?? null,
    };
    return { ...workspace, active_call: active, presence };
  }
  return {
    ...workspace,
    active_call: workspace.active_call?.id === call.id ? null : workspace.active_call,
    recent_calls: upsertNewestFirst(workspace.recent_calls, call),
  };
}

export function withCallInOverview(overview: Overview, call: Call): Overview {
  const open = isOpen(call);
  const others = overview.live_calls.filter((item) => item.id !== call.id);
  const live_calls = open
    ? overview.live_calls.some((item) => item.id === call.id)
      ? overview.live_calls.map((item) => (item.id === call.id ? call : item))
      : [...others, call]
    : others;
  const agent_rows = overview.agent_rows.map((row) => {
    if (row.id !== call.agent?.id) return row;
    if (open) {
      const state =
        row.state === "on_call" ? row : { state: "on_call" as const, state_since: call.started_at };
      return { ...row, ...state, current_call: call };
    }
    return row.current_call?.id === call.id ? { ...row, current_call: null } : row;
  });
  return {
    ...overview,
    live_calls,
    agent_rows,
    recent_calls: overview.recent_calls.some((item) => item.id === call.id)
      ? overview.recent_calls.map((item) => (item.id === call.id ? call : item))
      : overview.recent_calls,
  };
}

/**
 * Write a confirmed call into a cached query, then refresh it in the background.
 * Polls already in flight are cancelled first (and their browser request aborted), so a response
 * produced before the change cannot overwrite it. Cancelling does not stop work the server has
 * already started; it only discards the outdated answer.
 */
export async function applyConfirmedCall<T>(
  queryClient: QueryClient,
  queryKey: QueryKey,
  call: Call,
  merge: (data: T, call: Call) => T,
) {
  await queryClient.cancelQueries({ queryKey });
  queryClient.setQueryData<T>(queryKey, (data) => (data === undefined ? data : merge(data, call)));
  void queryClient.invalidateQueries({ queryKey });
}

/** Mutation handlers for a call-changing request: apply the response, or refresh after an error. */
export function useCallUpdates<T>(queryKey: QueryKey, merge: (data: T, call: Call) => T) {
  const queryClient = useQueryClient();
  const applied = useCallback(
    (call: Call) => applyConfirmedCall(queryClient, queryKey, call, merge),
    [queryClient, queryKey, merge],
  );
  // After a failure the current state is unknown: refresh without holding the button busy.
  const failed = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey });
  }, [queryClient, queryKey]);
  return { applied, failed };
}
