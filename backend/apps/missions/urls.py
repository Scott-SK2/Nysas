from django.urls import path

from . import views

urlpatterns = [
    path("missions", views.MissionListView.as_view()),
    path("missions/<uuid:mission_id>", views.MissionDetailView.as_view()),
    path("missions/<uuid:mission_id>/transitions", views.MissionTransitionView.as_view()),
    path("missions/<uuid:mission_id>/assignments", views.MissionAssignmentListView.as_view()),
    path("missions/<uuid:mission_id>/comments", views.CommentListView.as_view()),
    path("missions/<uuid:mission_id>/tasks", views.TaskListView.as_view()),
    path("missions/<uuid:mission_id>/history", views.MissionHistoryView.as_view()),
    path("assignments", views.AssignmentListView.as_view()),
    path("assignments/<uuid:assignment_id>", views.AssignmentDetailView.as_view()),
    path("assignments/<uuid:assignment_id>/responses", views.AssignmentResponseView.as_view()),
    path("tasks/<uuid:task_id>", views.TaskDetailView.as_view()),
    path("organizations/<uuid:organization_id>/projects", views.ProjectListView.as_view()),
    path("projects/<uuid:project_id>", views.ProjectDetailView.as_view()),
    path("today", views.TodayView.as_view()),
]
