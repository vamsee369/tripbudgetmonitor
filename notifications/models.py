from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone

from . import kinds


class Notification(models.Model):
    """
    One message for one person.

    Every delivery attempt leaves a row, even when the person turned the in-app
    inbox off for that category (`in_inbox=False`): that row is also what stops
    a scheduled reminder from being pushed again on the next run (dedupe_key).
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    trip = models.ForeignKey("trip.Trip", null=True, blank=True, on_delete=models.CASCADE,
                             related_name="notifications")
    kind = models.CharField(max_length=40)
    title = models.CharField(max_length=160)
    body = models.CharField(max_length=400, blank=True)
    url = models.CharField(max_length=300, blank=True, help_text="Internal path to open on click")
    dedupe_key = models.CharField(max_length=160, blank=True, default="")
    in_inbox = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    pushed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "in_inbox", "read_at", "-created_at"])]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "dedupe_key"],
                condition=~models.Q(dedupe_key=""),
                name="uniq_notification_dedupe",
            ),
        ]

    def __str__(self):
        return f"{self.user.username}: {self.title}"

    @property
    def category(self):
        info = kinds.KINDS.get(self.kind)
        return info[0] if info else "reminders"

    @property
    def icon(self):
        return kinds.icon_of(self.kind)

    @property
    def level(self):
        return kinds.level_of(self.kind)

    @property
    def is_read(self):
        return self.read_at is not None


class PushSubscription(models.Model):
    """One browser / installed-PWA that agreed to receive push messages."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="push_subscriptions")
    endpoint = models.CharField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    failures = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.username} · {self.device_label}"

    @property
    def device_label(self):
        ua = (self.user_agent or "").lower()
        if "iphone" in ua or "ipad" in ua:
            return "iPhone / iPad"
        if "android" in ua:
            return "Android phone"
        if "windows" in ua:
            return "Windows PC"
        if "mac os" in ua or "macintosh" in ua:
            return "Mac"
        if "linux" in ua:
            return "Linux PC"
        return "Browser"


class NotificationPreference(models.Model):
    """
    Per-user switches. Missing keys mean "on", so new categories need no data
    migration.

    categories = {"budget": {"inapp": true, "push": false}, ...}
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="notification_prefs")
    push_enabled = models.BooleanField(default=True, help_text="Master switch for push on every device")
    categories = models.JSONField(default=dict, blank=True)
    muted_trip_ids = models.JSONField(default=list, blank=True)
    quiet_start = models.TimeField(null=True, blank=True, help_text="No push from this time ...")
    quiet_end = models.TimeField(null=True, blank=True, help_text="... until this time (local time)")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Preferences of {self.user.username}"

    # -- reading ---------------------------------------------------------------
    @classmethod
    def for_user(cls, user):
        prefs, _ = cls.objects.get_or_create(user=user)
        return prefs

    def channel_on(self, category, channel):
        """channel is 'inapp' or 'push'."""
        entry = (self.categories or {}).get(category) or {}
        return bool(entry.get(channel, True))

    def trip_muted(self, trip_id):
        return bool(trip_id) and trip_id in (self.muted_trip_ids or [])

    def in_quiet_hours(self, now=None):
        if not (self.quiet_start and self.quiet_end) or self.quiet_start == self.quiet_end:
            return False
        t = timezone.localtime(now or timezone.now()).time()
        if self.quiet_start < self.quiet_end:
            return self.quiet_start <= t < self.quiet_end
        return t >= self.quiet_start or t < self.quiet_end      # e.g. 22:00 -> 07:00
