from django.urls import path

from . import views

urlpatterns = [
    path("files", views.FileListCreateView.as_view()),
    path("files/local/<str:token>", views.LocalContentView.as_view()),
    path("files/<uuid:file_id>", views.FileDetailView.as_view()),
    path("files/<uuid:file_id>/complete", views.FileCompleteView.as_view()),
    path("files/<uuid:file_id>/download", views.FileDownloadView.as_view()),
    path("missions/<uuid:mission_id>/files", views.MissionFilesView.as_view()),
    path("events/<uuid:event_id>/files", views.EventFilesView.as_view()),
]
