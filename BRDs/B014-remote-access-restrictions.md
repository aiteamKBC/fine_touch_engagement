# B014 — Remote access restrictions

| Field | Value |
|---|---|
| **ID** | B014 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Approved** |
| **Priority** | P2 |
| **Approval basis** | Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”: “Application access from anywhere. Mandatory MFA for Super Admin accounts.” |

## 1. Business context
Remote work is approved (B004). Exposing the application to the internet increases the attack surface.

## 2. Problem statement
It is undecided whether the application is reachable from anywhere or only through approved networks.

## 3. Business objective
Remote agents can work securely.

## 4. Open question requiring a decision
From where may users access the system?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Internet-reachable over HTTPS, with strong auth (and later MFA for Super Admin) | Simple for remote staff | Largest exposure |
| B. Only via company VPN or an IP allowlist | Smallest exposure | Needs VPN infrastructure; home IPs change |
| C. Internet-reachable for Agents; Super Admin functions restricted to the office/VPN | Balanced | Slightly more config |

## 6. Agent recommendation
Option C, plus MFA for the Super Admin when the auth phase is designed.

## 7. Reasoning
Protects the most powerful role without forcing VPN onto every agent.

## 8. Final owner-approved decision
**Approved 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). The application is reachable **from anywhere** (no VPN or IP allowlist) for all roles, and **MFA is mandatory for Super Admin accounts**. This differs from the recommended option C (Super Admin restricted to office/VPN): the network restriction was not adopted; MFA was.

## 9. Acceptance criteria
- [ ] Access policy is documented and enforced server-side or at the reverse proxy.

## 10. Dependencies and related BRDs
- **Depends on:** [B004](./B004-office-based-and-remote-working.md), [B016](./B016-hosting-location-data-residency-and-regulatory-compliance.md)
- **Related:** [B013](./B013-session-and-login-policy.md)

## 11. Related technical decisions
[T014](../TDR/T014-security-baseline.md), [T016](../TDR/T016-deployment-environments-and-local-development.md)

## 12. Impact on existing requirements
Deployment topology (T016), security (T014). Telephony media may impose its own network rules (B018).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-12 | Approved (access from anywhere + mandatory Super Admin MFA) | Previous: Open. Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”. |
| 2026-12-12 | Implementation hardened: PyOTP, QR enrollment, account-level MFA lockout, break-glass-only Super Admin recovery | Decision unchanged. Owner message of 2026-12-12, “Phase 2 Final Fixes, Local Startup & Super Admin Bootstrap”. |

## 14. Implementation and verification status
Not started.

**Implemented 2026-12-12 (Phase 2).** TOTP MFA (RFC 6238, standard library), enforced at sign-in for the Super Admin role, secret encrypted at rest, 10 single-use recovery codes, replay protection, Super Admin reset of another user's MFA, break-glass recovery command. Network exposure depends on the server (not deployed).

**Updated 2026-12-12 (Phase 2 final fixes).** TOTP is now computed by PyOTP (same parameters; existing enrollments unaffected) and enrollment shows a QR code rendered on the server, plus the manual setup key. Wrong MFA codes count against the account lockout, and a locked account ends every open MFA challenge. MFA reset and password recovery for Super Admin accounts are break-glass only (`recover_super_admin`): the in-app reset of another Super Admin's MFA described above was removed to prevent account takeover. Source: Owner message of 2026-12-12, “Phase 2 Final Fixes, Local Startup & Super Admin Bootstrap”.

