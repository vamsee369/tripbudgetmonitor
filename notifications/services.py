"""
The one place that creates notifications and delivers push messages.

    notify(users, kind, title, body, trip=..., url=..., actor=..., dedupe_key=...)

* skips the person who caused the event (`actor`) unless include_actor=True
* honours each user's settings (category on/off for the inbox and for push,
  muted trips, quiet hours, master push switch)
* never sends the same `dedupe_key` to the same person twice
* pushes in a background thread after the database transaction commits, so a
  slow push service can never slow down or break the page the user is on
"""
import json
import logging
import threading
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.utils import timezone

from . import kinds
from .models import Notification, NotificationPreference, PushSubscription

log = logging.getLogger(__name__)

PUSH_THROTTLE_WINDOW = timedelta(seconds=60)
PUSH_THROTTLE_MAX = 3            # more than this per user/kind/trip in a minute -> inbox only
MAX_PUSH_FAILURES = 5            # forget a device after this many failed sends in a row
COLLAPSING_KINDS = {"expense_added", "memory_links_added"}   # newer replaces older on the phone

_local = threading.local()


# ── Small helpers ─────────────────────────────────────────────────────────────

def push_configured():
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def safe_internal_url(url):
    """Only same-site paths are allowed, so a notification can never open another site."""
    url = (url or "").strip()
    if url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return url[:300]
    return ""


def inr(value):
    """₹12,34,567 (Indian grouping, paise only when there are some)."""
    try:
        v = Decimal(str(value)).quantize(Decimal("0.01"))
    except Exception:
        return f"₹{value}"
    sign = "-" if v < 0 else ""
    whole, frac = f"{abs(v):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}₹{whole}" + ("" if frac == "00" else f".{frac}")


def display_name(user):
    if user is None:
        return "Someone"
    return (user.get_full_name() or user.username).strip()


@contextmanager
def synchronous_push():
    """Deliver push in the calling thread (cron / management command / tests)."""
    previous = getattr(_local, "sync", False)
    _local.sync = True
    try:
        yield
    finally:
        _local.sync = previous


# ── Who should hear about a trip ──────────────────────────────────────────────

def trip_audience(trip, editors_only=False):
    """Owner + people with access (+ linked travellers). Superusers are not
    included just because they can open every trip."""
    ids = {trip.created_by_id}
    collabs = trip.collaborators.all()
    if editors_only:
        collabs = collabs.filter(permission="edit")
    ids.update(collabs.values_list("user_id", flat=True))
    if not editors_only:
        ids.update(trip.members.exclude(user__isnull=True).values_list("user_id", flat=True))
    return list(User.objects.filter(id__in=ids, is_active=True))


def user_for_person(trip, name):
    """The login linked to a participant name, or None."""
    member = trip.members.filter(name__iexact=(name or "").strip()).select_related("user").first()
    return member.user if member and member.user_id and member.user.is_active else None


# ── Creating notifications ────────────────────────────────────────────────────

def notify(users, kind, title, body="", *, trip=None, url="", actor=None,
           include_actor=False, dedupe_key="", exclude=()):
    """Returns the Notification rows that were created (possibly none)."""
    if kind not in kinds.KINDS:
        raise ValueError(f"Unknown notification kind: {kind}")
    category = kinds.category_of(kind)

    skip = {getattr(u, "id", u) for u in exclude}
    if actor is not None and not include_actor:
        skip.add(actor.id)

    seen, targets = set(), []
    for user in users or []:
        if user is None or user.id in seen or user.id in skip or not user.is_active:
            continue
        seen.add(user.id)
        targets.append(user)

    created, to_push = [], []
    for user in targets:
        prefs = NotificationPreference.for_user(user)
        muted = trip is not None and prefs.trip_muted(trip.id)
        want_inbox = prefs.channel_on(category, "inapp") and not muted
        want_push = prefs.push_enabled and prefs.channel_on(category, "push") and not muted
        if not (want_inbox or want_push):
            continue

        row = Notification(
            user=user, trip=trip, kind=kind, title=title[:160], body=(body or "")[:400],
            url=safe_internal_url(url), dedupe_key=dedupe_key, in_inbox=want_inbox,
        )
        try:
            with transaction.atomic():
                row.save()
        except IntegrityError:
            if dedupe_key:
                continue                      # this person already got it
            raise
        created.append(row)

        if want_push and not prefs.in_quiet_hours() and _push_allowed_by_throttle(row):
            to_push.append(row.id)

    if to_push:
        schedule_push(to_push)
    return created


def _push_allowed_by_throttle(row):
    recent = Notification.objects.filter(
        user_id=row.user_id, kind=row.kind, trip_id=row.trip_id,
        created_at__gte=timezone.now() - PUSH_THROTTLE_WINDOW,
    ).exclude(pk=row.pk).count()
    return recent < PUSH_THROTTLE_MAX


# ── Push delivery ─────────────────────────────────────────────────────────────

def schedule_push(notification_ids):
    if not push_configured():
        return

    def run():
        try:
            close_old_connections()
            send_push_for(notification_ids)
        except Exception:
            log.exception("push delivery failed")
        finally:
            if threading.current_thread() is not threading.main_thread():
                connection.close()

    if getattr(_local, "sync", False) or not getattr(settings, "NOTIFICATIONS_PUSH_ASYNC", True):
        run()
    else:
        transaction.on_commit(lambda: threading.Thread(target=run, daemon=True).start())


def push_payload(row):
    collapse = row.kind in COLLAPSING_KINDS
    return {
        "title": row.title,
        "body": row.body,
        "nid": row.id,
        "url": row.url or "/notifications/",
        "tag": f"{row.kind}:{row.trip_id or 0}" if collapse else f"n{row.id}",
        "icon": "/static/trip/images/icon-192x192-v2.png",
        "badge": "/static/trip/images/icon-192x192-v2.png",
        "ts": int(row.created_at.timestamp() * 1000),
    }


def send_push_for(notification_ids):
    rows = Notification.objects.filter(id__in=notification_ids).select_related("user")
    for row in rows:
        subs = list(PushSubscription.objects.filter(user_id=row.user_id))
        if not subs:
            continue
        payload = push_payload(row)
        delivered = False
        for sub in subs:
            delivered = _send_one(sub, payload) or delivered
        if delivered:
            Notification.objects.filter(pk=row.pk).update(pushed_at=timezone.now())


def _send_one(sub, payload):
    """True when the push service accepted the message."""
    from pywebpush import WebPushException, webpush
    try:
        webpush(
            subscription_info={"endpoint": sub.endpoint,
                               "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
            data=json.dumps(payload),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": "mailto:" + settings.VAPID_ADMIN_EMAIL},   # fresh dict: pywebpush edits it
            ttl=60 * 60 * 24,
            timeout=10,
        )
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (404, 410):              # the browser unsubscribed / app was uninstalled
            sub.delete()
        else:
            _record_failure(sub)
        log.info("push to %s failed (%s): %s", sub.pk, status, exc)
        return False
    except Exception:
        _record_failure(sub)
        log.exception("push to %s crashed", sub.pk)
        return False
    PushSubscription.objects.filter(pk=sub.pk).update(last_success_at=timezone.now(), failures=0)
    return True


def _record_failure(sub):
    sub.failures += 1
    if sub.failures >= MAX_PUSH_FAILURES:
        sub.delete()
    else:
        PushSubscription.objects.filter(pk=sub.pk).update(failures=sub.failures)


# ── Reading helpers used by the views ─────────────────────────────────────────

def unread_count(user):
    return Notification.objects.filter(user=user, in_inbox=True, read_at__isnull=True).count()


def prune_old(now=None):
    """Keep the table small: read items after 60 days, anything after 120."""
    now = now or timezone.now()
    n1, _ = Notification.objects.filter(read_at__isnull=False, created_at__lt=now - timedelta(days=60)).delete()
    n2, _ = Notification.objects.filter(created_at__lt=now - timedelta(days=120)).delete()
    return n1 + n2
