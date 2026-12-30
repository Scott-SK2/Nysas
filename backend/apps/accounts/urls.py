from django.urls import path

from . import views

urlpatterns = [
    path("auth/token", views.TokenView.as_view()),
    path("auth/refresh", views.RefreshView.as_view()),
    path("auth/logout", views.LogoutView.as_view()),
    path("auth/mfa/enroll", views.MfaEnrollView.as_view()),
    path("auth/mfa/verify", views.MfaVerifyView.as_view()),
    path("auth/password/reset", views.PasswordResetView.as_view()),
    path("auth/password/confirm", views.PasswordConfirmView.as_view()),
    path("me", views.MeView.as_view()),
]
