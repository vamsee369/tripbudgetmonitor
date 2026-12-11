from django.contrib import admin

from .models import Notification, NotificationPreference, PushSubscription


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "kind", "title", "trip", "in_inbox", "read_at", "pushed_at")
    list_filter = ("kind", "in_inbox", "created_at")
    search_fields = ("title", "body", "user__username", "dedupe_key")
    raw_id_fields = ("user", "trip")
    date_hierarchy = "created_at"


@admin.register(PushSubscription)
class PushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "device_label", "created_at", "last_success_at", "failures")
    search_fields = ("user__username", "user_agent")
    raw_id_fields = ("user",)
    readonly_fields = ("endpoint", "p256dh", "auth")


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = ("user", "push_enabled", "quiet_start", "quiet_end", "updated_at")
    search_fields = ("user__username",)
    raw_id_fields = ("user",)
