from django.urls import path

from apps.accounts.api import views

app_name = "accounts"

urlpatterns = [
    # Authentication
    path("auth/session/", views.SessionView.as_view(), name="session"),
    path("auth/login/", views.LoginView.as_view(), name="login"),
    path("auth/logout/", views.LogoutView.as_view(), name="logout"),
    path("auth/mfa/verify/", views.MfaVerifyView.as_view(), name="mfa-verify"),
    path("auth/mfa/enrollment/", views.MfaEnrollmentView.as_view(), name="mfa-enroll"),
    path(
        "auth/mfa/enrollment/confirm/",
        views.MfaEnrollmentConfirmView.as_view(),
        name="mfa-enroll-confirm",
    ),
    path("auth/mfa/recovery-codes/", views.RecoveryCodesView.as_view(), name="mfa-codes"),
    path("auth/me/", views.MeView.as_view(), name="me"),
    path("auth/password/change/", views.ChangePasswordView.as_view(), name="password-change"),
    path("auth/invitations/inspect/", views.InvitationInspectView.as_view(), name="inv-inspect"),
    path("auth/invitations/accept/", views.InvitationAcceptView.as_view(), name="inv-accept"),
    path(
        "auth/password-reset/inspect/", views.PasswordResetInspectView.as_view(), name="pr-inspect"
    ),
    path(
        "auth/password-reset/complete/",
        views.PasswordResetCompleteView.as_view(),
        name="pr-complete",
    ),
    # User management (Super Admin)
    path("users/", views.UserListView.as_view(), name="users"),
    path("users/<uuid:user_id>/", views.UserDetailView.as_view(), name="user"),
    path("users/<uuid:user_id>/role/", views.UserRoleView.as_view(), name="user-role"),
    path(
        "users/<uuid:user_id>/invitation/",
        views.UserInvitationView.as_view(),
        name="user-invitation",
    ),
    path("users/<uuid:user_id>/suspend/", views.UserSuspendView.as_view(), name="user-suspend"),
    path(
        "users/<uuid:user_id>/reactivate/",
        views.UserReactivateView.as_view(),
        name="user-reactivate",
    ),
    path(
        "users/<uuid:user_id>/password-reset/",
        views.UserPasswordResetView.as_view(),
        name="user-password-reset",
    ),
    path(
        "users/<uuid:user_id>/mfa/reset/", views.UserMfaResetView.as_view(), name="user-mfa-reset"
    ),
    path(
        "users/<uuid:user_id>/sessions/revoke/",
        views.UserSessionsRevokeView.as_view(),
        name="user-sessions-revoke",
    ),
    path("users/<uuid:user_id>/unlock/", views.UserUnlockView.as_view(), name="user-unlock"),
    path("users/<uuid:user_id>/audit/", views.UserAuditView.as_view(), name="user-audit"),
]
