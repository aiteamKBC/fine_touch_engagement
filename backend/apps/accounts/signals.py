"""Signals published by the accounts module (T002: other modules subscribe; accounts never
imports them).

`sessions_ended` fires when a user no longer has an active application session: sign-out,
session expiry, revocation by an administrator, suspension, role change, password or MFA reset.
It is sent inside the transaction that ended the session, so receivers that write must use the
same transaction (T020 R4) and must never perform external I/O.

Arguments: `user` (the account) and `reason` (a `RevokedReason` value).
"""

from django.dispatch import Signal

sessions_ended = Signal()
