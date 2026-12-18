"""Identity API (Phase 2). Views handle HTTP only and delegate to services (T003).

Contracts: Engineering/API_CONTRACTS.md §3.
"""

from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.pagination import CursorPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import selectors, services
from apps.accounts.api.serializers import (
    ChangePasswordSerializer,
    CreateUserSerializer,
    LoginSerializer,
    MfaCodeSerializer,
    MfaVerifySerializer,
    PreferencesSerializer,
    RoleSerializer,
    TokenPasswordSerializer,
    TokenSerializer,
    UpdateUserSerializer,
    UserDetailSerializer,
    UserListSerializer,
    current_user_payload,
)
from apps.accounts.permissions import CanManageUsers, CanViewAudit
from apps.audit.api.serializers import AuditEventSerializer
from apps.audit.selectors import events_about_user
from apps.core.api.throttling import AccountScopedRateThrottle
from apps.core.errors import NotFound
from apps.core.request_context import RequestContext


def _valid(serializer_class, request: Request) -> dict:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _no_store(response: Response) -> Response:
    response["Cache-Control"] = "no-store"
    return response


class AuthThrottleMixin:
    """Rate-limited, CSRF-protected endpoints usable before sign-in.

    DRF enforces CSRF only for authenticated sessions; these anonymous POSTs (login, MFA,
    links) enforce it explicitly to prevent login-CSRF. The SPA obtains the cookie from
    GET auth/session/ first.
    """

    throttle_scope = "auth"

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            SessionAuthentication().enforce_csrf(request)


# ------------------------------------------------------------------------------------------
# Authentication
# ------------------------------------------------------------------------------------------
@method_decorator(ensure_csrf_cookie, name="get")
class SessionView(APIView):
    """GET auth/session/ — current sign-in state; also sets the CSRF cookie."""

    permission_classes = [AllowAny]

    def get(self, request: Request) -> Response:
        pending = request.session.get(services.PENDING_LOGIN_KEY)
        if request.user.is_authenticated:
            body = {"state": "authenticated", "user": current_user_payload(request.user)}
        elif pending:
            stage = (
                "mfa_required" if pending.get("stage") == "verify" else "mfa_enrollment_required"
            )
            body = {"state": stage, "user": None}
        else:
            body = {"state": "anonymous", "user": None}
        return _no_store(Response(body))


class LoginView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]
    account_throttle_scope = "auth_account"

    def get_throttles(self):
        return [*super().get_throttles(), AccountScopedRateThrottle()]

    def post(self, request: Request) -> Response:
        data = _valid(LoginSerializer, request)
        result = services.begin_login(request, data["email"], data["password"])
        user = current_user_payload(result.user) if result.status == "authenticated" else None
        return _no_store(Response({"state": result.status, "user": user}))


class MfaVerifyView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        data = _valid(MfaVerifySerializer, request)
        user = services.verify_mfa(
            request, code=data.get("code", ""), recovery_code=data.get("recovery_code", "")
        )
        return _no_store(Response({"state": "authenticated", "user": current_user_payload(user)}))


class MfaEnrollmentView(AuthThrottleMixin, APIView):
    """POST starts (or restarts) enrollment and returns the secret once."""

    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        start = services.start_mfa_enrollment(request)
        return _no_store(
            Response(
                {
                    "secret": start.secret,
                    "provisioning_uri": start.provisioning_uri,
                    "qr_svg": start.qr_svg,
                }
            )
        )


class MfaEnrollmentConfirmView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        data = _valid(MfaCodeSerializer, request)
        user, codes = services.confirm_mfa_enrollment(request, data["code"])
        return _no_store(
            Response(
                {
                    "state": "authenticated",
                    "user": current_user_payload(user),
                    "recovery_codes": codes,
                }
            )
        )


class RecoveryCodesView(AuthThrottleMixin, APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        data = _valid(MfaCodeSerializer, request)
        codes = services.regenerate_recovery_codes(request, request.user, data["code"])
        return _no_store(Response({"recovery_codes": codes}))


class LogoutView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        services.logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    """GET auth/me/ — the signed-in user. PATCH — own preferences (language)."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        return _no_store(Response(current_user_payload(request.user)))

    def patch(self, request: Request) -> Response:
        data = _valid(PreferencesSerializer, request)
        user = services.set_own_language(request.user, data["preferred_language"])
        return Response(current_user_payload(user))


class ChangePasswordView(AuthThrottleMixin, APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        data = _valid(ChangePasswordSerializer, request)
        services.change_own_password(request, data["current_password"], data["new_password"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class InvitationInspectView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        user = services.inspect_invitation(_valid(TokenSerializer, request)["token"])
        return _no_store(Response({"email": user.email, "full_name": user.full_name}))


class InvitationAcceptView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        data = _valid(TokenPasswordSerializer, request)
        user = services.accept_invitation(request, data["token"], data["password"])
        return _no_store(Response({"email": user.email}))


class PasswordResetInspectView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        user = services.inspect_password_reset(_valid(TokenSerializer, request)["token"])
        return _no_store(Response({"email": user.email, "full_name": user.full_name}))


class PasswordResetCompleteView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        data = _valid(TokenPasswordSerializer, request)
        user = services.complete_password_reset(request, data["token"], data["password"])
        return _no_store(Response({"email": user.email}))


# ------------------------------------------------------------------------------------------
# User management (Super Admin: accounts.manage_users)
# ------------------------------------------------------------------------------------------
class UserPagination(CursorPagination):
    page_size = 25
    max_page_size = 100
    page_size_query_param = "page_size"
    # date_joined is not unique; the primary key (UUIDv7) breaks ties so pages never skip or
    # repeat rows.
    ordering = ("-date_joined", "-id")


def _detail(user_id) -> dict:
    user = selectors.user_detail(user_id)
    if user is None:
        raise NotFound()
    return UserDetailSerializer(user).data


def _link(issued) -> dict:
    return {"path": issued.path, "expires_at": issued.expires_at}


class UserListView(APIView):
    permission_classes = [CanManageUsers]

    def get(self, request: Request) -> Response:
        qs = selectors.search_users(
            search=request.query_params.get("search", "")[:100],
            role=request.query_params.get("role", ""),
            status=request.query_params.get("status", ""),
        )
        paginator = UserPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(UserListSerializer(page, many=True).data)

    def post(self, request: Request) -> Response:
        data = _valid(CreateUserSerializer, request)
        issued = services.create_user(
            request.user,
            email=data["email"],
            full_name=data["full_name"],
            role=data["role"],
            preferred_language=data["preferred_language"],
            context=RequestContext.from_request(request),
        )
        body = {"user": _detail(issued.user.pk), "invitation": _link(issued)}
        return _no_store(Response(body, status=status.HTTP_201_CREATED))


class UserDetailView(APIView):
    permission_classes = [CanManageUsers]

    def get(self, request: Request, user_id) -> Response:
        return Response(_detail(user_id))

    def patch(self, request: Request, user_id) -> Response:
        data = _valid(UpdateUserSerializer, request)
        services.update_user_profile(
            request.user, user_id, context=RequestContext.from_request(request), **data
        )
        return Response(_detail(user_id))


class _UserAction(APIView):
    """POST users/<id>/<action>/ — each subclass calls exactly one service."""

    permission_classes = [CanManageUsers]

    def act(self, request: Request, user_id, context: RequestContext):
        raise NotImplementedError

    def post(self, request: Request, user_id) -> Response:
        result = self.act(request, user_id, RequestContext.from_request(request))
        body = {"user": _detail(user_id)}
        if result is not None:
            body.update(result)
        return _no_store(Response(body))


class UserRoleView(_UserAction):
    def act(self, request, user_id, context):
        role = _valid(RoleSerializer, request)["role"]
        services.change_role(request.user, user_id, role, context=context)


class UserInvitationView(_UserAction):
    """POST reissues the invitation (new link); DELETE revokes the open invitation."""

    def act(self, request, user_id, context):
        return {
            "invitation": _link(services.reissue_invitation(request.user, user_id, context=context))
        }

    def delete(self, request: Request, user_id) -> Response:
        services.revoke_invitation(
            request.user, user_id, context=RequestContext.from_request(request)
        )
        return Response({"user": _detail(user_id)})


class UserSuspendView(_UserAction):
    def act(self, request, user_id, context):
        services.suspend_user(request.user, user_id, context=context)


class UserReactivateView(_UserAction):
    def act(self, request, user_id, context):
        services.reactivate_user(request.user, user_id, context=context)


class UserPasswordResetView(_UserAction):
    def act(self, request, user_id, context):
        issued = services.issue_password_reset(request.user, user_id, context=context)
        return {"password_reset": _link(issued)}


class UserMfaResetView(_UserAction):
    def act(self, request, user_id, context):
        services.reset_mfa(request.user, user_id, context=context)


class UserSessionsRevokeView(_UserAction):
    def act(self, request, user_id, context):
        return {"revoked": services.revoke_user_sessions(request.user, user_id, context=context)}


class UserUnlockView(_UserAction):
    def act(self, request, user_id, context):
        services.unlock_user(request.user, user_id, context=context)


class UserAuditView(APIView):
    """Audit events where the user is the actor or the target (manage_users + view audit)."""

    permission_classes = [CanManageUsers, CanViewAudit]

    def get(self, request: Request, user_id) -> Response:
        events = events_about_user(str(user_id))[:50]
        return Response({"results": AuditEventSerializer(events, many=True).data})
