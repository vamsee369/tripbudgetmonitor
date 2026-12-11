from django.urls import path

from . import views

app_name = "notifications"

urlpatterns = [
    path("", views.inbox, name="inbox"),
    path("settings/", views.settings_page, name="settings"),
    path("go/<int:pk>/", views.go, name="go"),
    path("clear/", views.clear, name="clear"),
    path("api/state/", views.api_state, name="api_state"),
    path("api/list/", views.api_list, name="api_list"),
    path("api/read/", views.api_read, name="api_read"),
    path("api/subscribe/", views.api_subscribe, name="api_subscribe"),
    path("api/unsubscribe/", views.api_unsubscribe, name="api_unsubscribe"),
    path("api/test/", views.api_test, name="api_test"),
    path("cron/run/", views.cron_run, name="cron_run"),
]
