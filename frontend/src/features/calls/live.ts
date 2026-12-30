/**
 * Live updates over `/ws/live/`: the server sends data-free hints ("something changed") and the
 * browser reloads through the authorised REST API. Polling always continues underneath, so a
 * missing channel layer, a closed socket or a blocked network never leaves the screen stale:
 * the socket only makes changes appear sooner.
 *
 * Close codes: 4401 = not allowed (no retry), 4503 = live updates unavailable on the server
 * (retry slowly). Other closes retry with back-off.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

export type LiveStatus = "connecting" | "live" | "polling";

const CLOSE_UNAUTHORISED = 4401;
const CLOSE_UNAVAILABLE = 4503;
const PING_MS = 25_000;
const RETRY_MS = [2_000, 5_000, 15_000, 30_000];
const UNAVAILABLE_RETRY_MS = 120_000;

function socketUrl(): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/ws/live/`;
}

/** Which hints a screen follows and which queries they refresh (default: the call screens). */
export interface LiveTarget {
  /** Query key prefix refreshed on a matching hint. */
  queryKey: readonly unknown[];
  /** Only hints with one of these topics refresh (every hint when omitted). */
  topics?: readonly string[];
}

const CALLS_TARGET: LiveTarget = { queryKey: ["calls"] };

/** Keeps a live-updates socket open while mounted; refreshes the `calls` queries on each hint. */
export function useLiveUpdates(enabled = true, target: LiveTarget = CALLS_TARGET): LiveStatus {
  const { queryKey, topics } = target;
  const keyId = JSON.stringify(queryKey);
  const topicId = topics ? topics.join(",") : "";
  const queryClient = useQueryClient();
  const supported = typeof window !== "undefined" && typeof window.WebSocket === "function";
  const [status, setStatus] = useState<LiveStatus>(enabled && supported ? "connecting" : "polling");

  useEffect(() => {
    if (!enabled || !supported) return;
    let socket: WebSocket | null = null;
    let ping: number | undefined;
    let retry: number | undefined;
    let attempt = 0;
    let stopped = false;
    const key = JSON.parse(keyId) as unknown[];
    const followed = topicId ? topicId.split(",") : null;
    const refresh = () => void queryClient.invalidateQueries({ queryKey: key });

    const connect = () => {
      if (stopped) return;
      setStatus("connecting");
      try {
        socket = new WebSocket(socketUrl());
      } catch {
        setStatus("polling");
        return;
      }
      socket.onmessage = (message: MessageEvent) => {
        let data: unknown;
        try {
          data = JSON.parse(String(message.data));
        } catch {
          return;
        }
        const type = (data as { type?: unknown } | null)?.type;
        if (type === "ready") {
          attempt = 0;
          setStatus("live");
          // Changes made while disconnected: catch up once.
          refresh();
        } else if (type === "refresh") {
          const topic = (data as { topic?: unknown }).topic;
          if (!followed || (typeof topic === "string" && followed.includes(topic))) refresh();
        }
      };
      socket.onclose = (event: CloseEvent) => {
        window.clearInterval(ping);
        if (stopped) return;
        setStatus("polling");
        if (event.code === CLOSE_UNAUTHORISED) return;
        const delay =
          event.code === CLOSE_UNAVAILABLE
            ? UNAVAILABLE_RETRY_MS
            : (RETRY_MS[Math.min(attempt, RETRY_MS.length - 1)] ?? 30_000);
        attempt += 1;
        retry = window.setTimeout(connect, delay);
      };
      ping = window.setInterval(() => {
        if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "ping" }));
      }, PING_MS);
    };

    connect();
    return () => {
      stopped = true;
      window.clearInterval(ping);
      window.clearTimeout(retry);
      socket?.close();
    };
  }, [enabled, supported, queryClient, keyId, topicId]);

  return enabled && supported ? status : "polling";
}
