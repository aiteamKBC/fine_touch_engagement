/**
 * System status: API contract (Engineering/API_CONTRACTS.md — GET /api/v1/system/status/).
 * Detailed diagnostics for MFA-verified Super Admins only; the public /api/v1/health/ probe
 * returns just the overall state and is not used by the application.
 */
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";

import { requestJson } from "../../lib/http";

// "not_configured": the cloud dependency is not provisioned yet (T016 rev. 2026-12-12).
const checkState = z.enum(["ok", "unavailable", "not_configured"]);

export const healthSchema = z.object({
  status: z.enum(["ok", "degraded"]),
  checks: z.object({ database: checkState, redis: checkState }),
  version: z.string(),
  time: z.iso.datetime(),
});

export type Health = z.infer<typeof healthSchema>;

export function fetchHealth(): Promise<Health> {
  // 503 carries a valid "degraded" report, so it is data, not an error.
  return requestJson("/api/v1/system/status/", healthSchema, { acceptStatuses: [503] });
}

export function useHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: fetchHealth,
    refetchInterval: 30_000,
    retry: false,
  });
}
