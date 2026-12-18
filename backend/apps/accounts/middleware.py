"""Session policy enforcement (B013 option A, approved 2026-12-12).

For every authenticated request: the Django session must be the user's single registered
active UserSession, within the role's idle and absolute limits, and MFA-verified for roles that
require MFA. Otherwise the user is signed out before the view runs.

A request the browser marks as made while the employee is not using the page (header
X-FTEC-Activity: idle, background refresh of an unattended screen) is checked like any other but
does not extend the idle timeout (S-02, 2026-12-18).
"""

from django.contrib.auth import logout

from apps.accounts import policy
from apps.accounts.services import validate_active_session


class SessionEnforcementMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if (
            user is not None
            and user.is_authenticated
            and validate_active_session(
                user,
                request.session.session_key,
                activity=request.headers.get(policy.CLIENT_IDLE_HEADER) != policy.CLIENT_IDLE_VALUE,
            )
            is None
        ):
            logout(request)
        return self.get_response(request)
