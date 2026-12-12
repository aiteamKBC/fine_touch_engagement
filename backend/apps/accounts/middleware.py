"""Session policy enforcement (B013 option A, approved 2026-12-12).

For every authenticated request: the Django session must be the user's single registered
active UserSession, within the role's idle and absolute limits, and MFA-verified for roles that
require MFA. Otherwise the user is signed out before the view runs.
"""

from django.contrib.auth import logout

from apps.accounts.services import validate_active_session


class SessionEnforcementMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if (
            user is not None
            and user.is_authenticated
            and validate_active_session(user, request.session.session_key) is None
        ):
            logout(request)
        return self.get_response(request)
