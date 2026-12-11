import hmac
import json
from datetime import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, HttpResponseNotAllowed, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_time
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.views.decorators.http import require_POST

from trip.views import visible_trips_for

from . import kinds, scheduler, services
from .models import Notification, NotificationPreference, PushSubscription

PAGE_SIZE = 25


def _item(n):
    return {
        "id": n.id, "kind": n.kind, "icon": n.icon, "level": n.level, "title": n.title,
        "body": n.body, "url": f"/notifications/go/{n.id}/", "read": n.is_read,
        "created": n.created_at.isoformat(), "category": n.category,
    }


def _json_body(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return {}


# ── Pages ─────────────────────────────────────────────────────────────────────

@login_required
@never_cache
def inbox(request):
    qs = Notification.objects.filter(user=request.user, in_inbox=True).select_related("trip")
    cat = request.GET.get("cat", "")
    if cat in kinds.CATEGORIES:
        qs = qs.filter(kind__in=[k for k, v in kinds.KINDS.items() if v[0] == cat])
    else:
        cat = ""
    only_unread = request.GET.get("unread") == "1"
    if only_unread:
        qs = qs.filter(read_at__isnull=True)
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))

    # Group the visible page by day for the "Today / Yesterday" headings.
    today = timezone.localdate()
    groups, current = [], None
    for n in page:
        day = timezone.localtime(n.created_at).date()
        label = ("Today" if day == today else "Yesterday" if (today - day).days == 1
                 else day.strftime("%d %b %Y"))
        if current is None or current["label"] != label:
            current = {"label": label, "items": []}
            groups.append(current)
        current["items"].append(n)

    return render(request, "notifications/inbox.html", {
        "page": page, "groups": groups, "cat": cat, "only_unread": only_unread,
        "categories": kinds.CATEGORIES, "unread": services.unread_count(request.user),
    })


@login_required
@never_cache
def settings_page(request):
    prefs = NotificationPreference.for_user(request.user)
    trips = list(visible_trips_for(request.user).order_by("-created_at")[:30])

    if request.method == "POST":
        prefs.push_enabled = request.POST.get("push_enabled") == "on"
        prefs.categories = {
            key: {"inapp": request.POST.get(f"{key}__inapp") == "on",
                  "push": request.POST.get(f"{key}__push") == "on"}
            for key in kinds.CATEGORIES
        }
        valid_ids = {t.id for t in trips}
        prefs.muted_trip_ids = sorted(
            int(v) for v in request.POST.getlist("muted") if v.isdigit() and int(v) in valid_ids
        ) + [i for i in (prefs.muted_trip_ids or []) if i not in valid_ids]      # keep mutes for trips not listed
        start, end = parse_time(request.POST.get("quiet_start") or ""), parse_time(request.POST.get("quiet_end") or "")
        if request.POST.get("quiet_on") == "on" and start and end:
            prefs.quiet_start, prefs.quiet_end = start, end
        else:
            prefs.quiet_start = prefs.quiet_end = None
        prefs.save()
        messages.success(request, "Notification settings saved.")
        return redirect("notifications:settings")

    rows = [{
        "key": key, "label": c["label"], "icon": c["icon"], "hint": c["hint"],
        "inapp": prefs.channel_on(key, "inapp"), "push": prefs.channel_on(key, "push"),
    } for key, c in kinds.CATEGORIES.items()]
    return render(request, "notifications/settings.html", {
        "prefs": prefs, "rows": rows, "trips": [(t, prefs.trip_muted(t.id)) for t in trips],
        "devices": request.user.push_subscriptions.all(),
        "push_configured": services.push_configured(),
        "quiet_on": bool(prefs.quiet_start and prefs.quiet_end),
        "quiet_start": (prefs.quiet_start or time(22, 0)).strftime("%H:%M"),
        "quiet_end": (prefs.quiet_end or time(7, 0)).strftime("%H:%M"),
        "unread": services.unread_count(request.user),
    })


@login_required
def go(request, pk):
    """Open a notification: mark it read and go to where it points."""
    n = get_object_or_404(Notification, pk=pk, user=request.user)
    if n.read_at is None:
        n.read_at = timezone.now()
        n.save(update_fields=["read_at"])
    return redirect(n.url or "notifications:inbox")


@login_required
@require_POST
def clear(request):
    """Delete read notifications (or everything with ?all=1)."""
    qs = Notification.objects.filter(user=request.user)
    if request.POST.get("all") != "1":
        qs = qs.filter(read_at__isnull=False)
    qs.delete()
    messages.success(request, "Notifications cleared.")
    return redirect("notifications:inbox")


# ── JSON API used by notifications.js ─────────────────────────────────────────

@login_required
@ensure_csrf_cookie
@never_cache
def api_state(request):
    prefs = NotificationPreference.for_user(request.user)
    return JsonResponse({
        "unread": services.unread_count(request.user),
        "uid": request.user.id,
        "csrf": get_token(request),
        "push": {
            "configured": services.push_configured(),
            "public_key": settings.VAPID_PUBLIC_KEY if services.push_configured() else "",
            "enabled": prefs.push_enabled,
            "devices": request.user.push_subscriptions.count(),
        },
    })


@login_required
@never_cache
def api_list(request):
    try:
        limit = max(1, min(int(request.GET.get("limit", 10)), 50))
        after = int(request.GET.get("after", 0))
    except ValueError:
        return JsonResponse({"error": "bad parameters"}, status=400)
    qs = Notification.objects.filter(user=request.user, in_inbox=True)
    if after:
        qs = qs.filter(id__gt=after)
    return JsonResponse({
        "unread": services.unread_count(request.user),
        "items": [_item(n) for n in qs[:limit]],
    })


@login_required
@require_POST
def api_read(request):
    data = _json_body(request)
    qs = Notification.objects.filter(user=request.user, read_at__isnull=True)
    if not data.get("all"):
        ids = [i for i in data.get("ids", []) if isinstance(i, int)]
        qs = qs.filter(id__in=ids)
    qs.update(read_at=timezone.now())
    return JsonResponse({"ok": True, "unread": services.unread_count(request.user)})


@login_required
@require_POST
def api_subscribe(request):
    data = _json_body(request)
    keys = data.get("keys") or {}
    endpoint, p256dh, auth = data.get("endpoint"), keys.get("p256dh"), keys.get("auth")
    if not (isinstance(endpoint, str) and isinstance(p256dh, str) and isinstance(auth, str)):
        return JsonResponse({"ok": False, "error": "Invalid subscription."}, status=400)
    if not endpoint.startswith("https://") or len(endpoint) > 1000:
        return JsonResponse({"ok": False, "error": "Invalid endpoint."}, status=400)
    # The same browser can be re-registered by another account after a log-out / log-in:
    # the endpoint is unique, so it moves to whoever is signed in now.
    sub, _ = PushSubscription.objects.update_or_create(
        endpoint=endpoint,
        defaults={"user": request.user, "p256dh": p256dh[:200], "auth": auth[:100],
                  "user_agent": request.META.get("HTTP_USER_AGENT", "")[:300], "failures": 0},
    )
    return JsonResponse({"ok": True, "devices": request.user.push_subscriptions.count()})


@login_required
@require_POST
def api_unsubscribe(request):
    data = _json_body(request)
    endpoint = data.get("endpoint")
    if endpoint:
        PushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
    elif data.get("id"):
        PushSubscription.objects.filter(user=request.user, id=data["id"]).delete()
    return JsonResponse({"ok": True, "devices": request.user.push_subscriptions.count()})


@login_required
@require_POST
def api_test(request):
    rows = services.notify(
        [request.user], "test", "Test notification 🔔",
        "If you can read this on your lock screen, push is working.",
        url="/notifications/", include_actor=True,
    )
    return JsonResponse({
        "ok": True, "created": len(rows),
        "push_configured": services.push_configured(),
        "devices": request.user.push_subscriptions.count(),
    })


# ── Scheduler entry point for an external cron ────────────────────────────────

@csrf_exempt
def cron_run(request):
    """
    GET/POST /notifications/cron/run/?key=<CRON_SECRET>
    (or header  Authorization: Bearer <CRON_SECRET>).
    Call it every 30-60 minutes from cron-job.org, Render Cron Jobs, GitHub Actions ...
    """
    secret = getattr(settings, "CRON_SECRET", "")
    if not secret:
        raise Http404()                                   # feature off: pretend it isn't there
    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(["GET", "POST"])
    supplied = request.GET.get("key", "")
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        supplied = header[7:].strip()
    if not hmac.compare_digest(supplied.encode(), secret.encode()):
        raise Http404()
    return JsonResponse({"ok": True, "result": scheduler.run()}, json_dumps_params={"default": str})
