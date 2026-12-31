from django.urls import path

from . import views

urlpatterns = [
    path("me/export", views.ExportRequestView.as_view()),
    path("me/export/<str:token>", views.ExportDownloadView.as_view()),
]
