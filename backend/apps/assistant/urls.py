from django.urls import path

from . import views

urlpatterns = [
    path("assistant/messages", views.AssistantMessageView.as_view()),
    path("assistant/transcriptions", views.TranscriptionView.as_view()),
    path("assistant/actions/<uuid:action_id>", views.AssistantActionView.as_view()),
    path("assistant/actions/<uuid:action_id>/decision", views.AssistantDecisionView.as_view()),
    path("assistant/profile", views.AssistantProfileView.as_view()),
    path("conversations", views.ConversationListView.as_view()),
    path("conversations/<uuid:conversation_id>", views.ConversationDetailView.as_view()),
]
