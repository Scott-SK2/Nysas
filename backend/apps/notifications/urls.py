from django.urls import path

from . import views

urlpatterns = [
    path("notifications", views.NotificationListView.as_view()),
    path("notifications/<uuid:notification_id>/read", views.NotificationReadView.as_view()),
    path("me/preferences", views.PreferencesView.as_view()),
    path("devices", views.DeviceListView.as_view()),
    path("devices/<uuid:device_id>", views.DeviceDetailView.as_view()),
]
