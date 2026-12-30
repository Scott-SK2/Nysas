from django.urls import path

from . import views

urlpatterns = [
    path("events", views.EventListView.as_view()),
    path("events/<uuid:event_id>", views.EventDetailView.as_view()),
    path("events/<uuid:event_id>/cancel", views.EventCancelView.as_view()),
    path("events/<uuid:event_id>/responses", views.EventResponseView.as_view()),
    path("availability", views.AvailabilityView.as_view()),
    path("availability/<uuid:availability_id>", views.AvailabilityDetailView.as_view()),
    path("reminders", views.ReminderListView.as_view()),
    path("reminders/<uuid:reminder_id>", views.ReminderDetailView.as_view()),
]
