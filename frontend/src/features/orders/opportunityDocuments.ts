/**
 * Native sales documents prepared for one opportunity (quotations, reservations and orders),
 * as the server lists them with the same visibility as the document lists (B044).
 */
import { z } from "zod";

import { requestJson } from "../../lib/http";
import { orderSummarySchema, quotationSummarySchema, reservationSummarySchema } from "./api";

export const opportunityDocumentsSchema = z.object({
  quotations: z.array(quotationSummarySchema),
  reservations: z.array(reservationSummarySchema),
  orders: z.array(orderSummarySchema),
});
export type OpportunityDocuments = z.infer<typeof opportunityDocumentsSchema>;

export function fetchOpportunityDocuments(opportunityId: string) {
  return requestJson(
    `/api/v1/crm/opportunities/${opportunityId}/documents/`,
    opportunityDocumentsSchema,
  );
}
