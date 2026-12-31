from django.http import JsonResponse
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView


def health(request):
    return JsonResponse({"status": "ok"})


api = [
    path("", include("apps.accounts.urls")),
    path("", include("apps.organizations.urls")),
    path("", include("apps.agenda.urls")),
    path("", include("apps.missions.urls")),
    path("", include("apps.notifications.urls")),
    path("", include("apps.audit.urls")),
    path("", include("apps.assistant.urls")),
    path("", include("apps.files.urls")),
    path("", include("apps.privacy.urls")),
    path("schema", SpectacularAPIView.as_view(), name="schema"),
]

urlpatterns = [
    path("healthz", health),
    path("api/v1/", include(api)),
]

handler404 = "common.errors.handler404"
handler500 = "common.errors.handler500"
