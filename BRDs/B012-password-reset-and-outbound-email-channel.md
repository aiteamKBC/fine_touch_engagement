# B012 — Password reset and outbound email channel

| Field | Value |
|---|---|
| **ID** | B012 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Priority** | P2 |
| **Approval basis** | Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”: “Manual invitation-link delivery” |

## 1. Business context
B011 (approved 2026-12-12) requires invitation-link activation and leaves the **delivery mechanism** to this BRD. Password reset also needs a trusted delivery channel. It is unknown whether Fine Touch has a business email domain and SMTP service.

## 2. Problem statement
Self-service reset needs a trusted delivery channel.

## 3. Business objective
Users can regain access securely.

## 4. Open question requiring a decision
How are invitation links and password-reset links delivered (email vs. the Super Admin copying a single-use link to a trusted channel)? Does Fine Touch have a business email domain/SMTP? May agents reset their own passwords?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Self-service email reset (single-use, short expiry) plus admin-initiated reset | Standard; low admin load | Needs an SMTP/email provider |
| B. Admin-initiated reset only (admin generates a single-use reset link) | No email dependency | Admin workload; slower for users |

## 6. Agent recommendation
Option B at first (only 4 users), then add A once an email channel is confirmed.

## 7. Reasoning
Avoids an email dependency at the start without weakening security.

## 8. Final owner-approved decision
**Approved 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). Option **C**: invitation and password-recovery links are generated in the application and delivered **manually** by the Super Admin (copy link). Email delivery may be added later through an email adapter (a separate decision). Self-service “forgot password” by email is therefore not available; users ask their Super Admin for a recovery link.

## 9. Acceptance criteria
- [ ] Reset tokens are single-use and expire within 1 hour.
- [ ] All reset events are audited.
- [ ] All sessions are revoked after a reset.

## 10. Dependencies and related BRDs
- **Depends on:** [B011](./B011-user-account-provisioning-and-onboarding.md)
- **Related:** [B032](./B032-notification-channels.md)

## 11. Related technical decisions
[T004](../TDR/T004-authentication-session-cookies-email-login-argon2.md)

## 12. Impact on existing requirements
T004 auth flows.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-12 | Context updated | B011 approved; the invitation-delivery question is now explicitly part of this BRD. Status unchanged (Open). |
| 2026-12-12 | Approved (option C) and Implemented | Previous: Open. Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”. |

## 14. Implementation and verification status
Not started.

**Implemented 2026-12-12 (Phase 2).** Single-use, hashed, expiring links (invitation 48 h, recovery 24 h), shown once; `delivery_channel` column supports a future email channel. Database-backed tests are written (tag `cloud`) but **not run**: the owner decided on 2026-12-12 not to create an isolated test database, and tests never run against the primary Neon database.

