from decimal import Decimal
import json
import os
import re
from collections import defaultdict
from datetime import date, timedelta, timezone as dt_timezone
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.http import Http404, JsonResponse, HttpResponse
from urllib.parse import urlencode
from io import BytesIO

from django.db import models as db_models
from django.db.models import Sum
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.contrib import messages
from django.db import transaction

from .models import (
    Trip, Expense, SplitBill, SplitEntry, SettlementPayment, TripCollaborator,
    TripChecklist, ChecklistItem, ChecklistConfirmation, MemoryLink, CategoryBudget,
    TripMember, TripInvite,
)
from . import members as members_svc
from notifications import events as notif
from .budget_utils import alert_for_pct
from .budget_service import budget_overview, save_budget_form, CATEGORY_ORDER
from .upi_utils import UpiError, build_app_links, build_upi_link, clean_utr, clean_vpa, qr_svg
from .settlement_utils import (
    SplitError, to_decimal, canonical_name, build_split_entries,
    compute_balances, connections, simplify, validate_payment,
)

import pytesseract
import platform as _platform
_tesseract_env = os.environ.get("TESSERACT_PATH", "")
if _tesseract_env:
    pytesseract.pytesseract.tesseract_cmd = _tesseract_env
elif _platform.system() == "Windows":
    pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
# On Linux/Render: tesseract is in $PATH — no override needed


# ── Access control helpers ─────────────────────────────────────────────────────
# The owner (trip.created_by) always has full access.
# Superusers (the developer/site owner) automatically have full access to
# every trip too, without needing a TripCollaborator row.
# Everyone else needs a TripCollaborator row: 'view' = read-only, 'edit' = full edit.

def _collab_permission(trip, user):
    if not user.is_authenticated:
        return None
    if user.is_superuser:
        return "owner"
    if trip.created_by_id == user.id:
        return "owner"
    collab = TripCollaborator.objects.filter(trip=trip, user=user).first()
    return collab.permission if collab else None


def user_can_view(trip, user):
    return _collab_permission(trip, user) in ("owner", "view", "edit")


def user_can_edit(trip, user):
    return _collab_permission(trip, user) in ("owner", "edit")


def visible_trips_for(user):
    """Trips a user owns, has been given view/edit access to, or — if they're
    a superuser (the developer) — every trip in the app."""
    if not user.is_authenticated:
        return Trip.objects.none()
    if user.is_superuser:
        return Trip.objects.all()
    return Trip.objects.filter(
        db_models.Q(created_by=user) | db_models.Q(collaborators__user=user)
    ).distinct()


def is_trip_owner(trip, user):
    """True for the trip's actual creator, or for a superuser (developer)."""
    return user.is_authenticated and (trip.created_by_id == user.id or user.is_superuser)



# ── Home ──────────────────────────────────────────────────────────────────────

def home(request):
    ongoing_trip = None
    ongoing_trips = []
    recent_trips = []
    checklist_badges = {}
    if request.user.is_authenticated:
        ongoing_trips = (
            visible_trips_for(request.user)
            .filter(end_date__gte=date.today())
            .order_by('-created_at')
        )
        ongoing_trip = ongoing_trips.first()
        recent_trips = visible_trips_for(request.user).order_by('-created_at')[:5]
        # Build checklist badge info: incomplete checklist before trip start
        for trip in recent_trips:
            if trip.start_date >= date.today():
                total, done = _checklist_progress(trip, request.user)
                if done < total:
                    checklist_badges[trip.id] = {'total': total, 'done': done}
    return render(request, 'trip/home.html', {
        'ongoing_trip': ongoing_trip,
        'ongoing_trips': ongoing_trips,
        'recent_trips': recent_trips,
        'checklist_badges': checklist_badges,
    })



# ── Login ─────────────────────────────────────────────────────────────────────
# login_view has been removed from trip/views.py — it was a duplicate of
# accounts/views.login_view. The trip/urls.py path('login/') now delegates
# to accounts.views so there is a single authoritative login implementation.


# ── Make trip ─────────────────────────────────────────────────────────────────

@login_required
def make_trip(request):
    if request.method == "POST":
        participants = []
        for i in range(1, 16):
            name = request.POST.get(f"friend{i}")
            if name:
                participants.append(name.strip())

        trip = Trip.objects.create(
            name=request.POST.get("trip_name"),
            destination=request.POST.get("destination"),
            start_date=request.POST.get("start_date"),
            end_date=request.POST.get("end_date"),
            participants=json.dumps(participants),
            budget=request.POST.get("budget") or 0,
            created_by=request.user,
        )
        members_svc.sync_members(trip)
        return redirect("trip_history")

    return render(request, "trip/make_trip.html", {"participant_range": range(1, 16)})


# ── Trip history ──────────────────────────────────────────────────────────────

@login_required
def trip_history(request):
    trips = visible_trips_for(request.user).order_by('-created_at', '-start_date')
    return render(request, "trip/trip_history.html", {"trips": trips})


# ── Completed trips — Travel Memories gallery ────────────────────────────────

def _image_url(expense):
    """Safe URL for an expense's stored image (None if missing/unavailable)."""
    try:
        return expense.receipt.url if expense.receipt else None
    except Exception:
        return None


def _financial_summary(budget, spent):
    """Budget maths for one trip. Never reports a negative amount as 'remaining'.

    remaining = budget - spent (only meaningful when budget > 0)
    pct       = spent / budget * 100 (None when there is no budget)
    """
    budget = Decimal(budget or 0)
    spent = Decimal(spent or 0)
    has_budget = budget > 0
    over = has_budget and spent > budget
    if has_budget:
        pct = (spent / budget * 100)
        remaining = max(budget - spent, Decimal(0))
        overspent_by = max(spent - budget, Decimal(0))
        state = "over" if over else ("full" if spent == budget and spent > 0 else
                                     "warn" if pct >= 85 else "good")
    else:
        pct = None
        remaining = None
        overspent_by = Decimal(0)
        state = "nobudget"
    return {
        "budget": budget, "spent": spent, "has_budget": has_budget,
        "remaining": remaining, "overspent_by": overspent_by,
        "pct": round(float(pct), 1) if pct is not None else None,
        "bar_pct": min(round(float(pct), 1), 100) if pct is not None else 0,
        "state": state, "no_expenses": spent == 0,
    }


def _fallback_hue(text):
    """Stable 0-359 hue derived from the destination for the placeholder cover."""
    return sum(ord(c) * (i + 1) for i, c in enumerate((text or "").lower())) % 360


@login_required
def trip_list(request):
    """Completed trips shown as a visual 'Travel Memories' gallery.

    Same visibility rules as before (visible_trips_for + ended before today).
    Trip History is a separate view/template and is not touched.

    The cover photo is ONLY the image the trip creator uploaded
    (Trip.cover_image). Expense photos are never used as a cover.
    """
    today = timezone.now().date()
    user = request.user
    trips = list(
        visible_trips_for(user)
        .filter(end_date__lt=today)
        .select_related("created_by")
        .order_by("-end_date", "-id")
    )

    trip_ids = [t.id for t in trips]

    # Spend is aggregated in its own query: visible_trips_for() LEFT JOINs
    # collaborators, so a Sum annotated on that queryset would be multiplied
    # by the number of collaborators.
    spent_by_trip = {}
    if trip_ids:
        for row in (Expense.objects.filter(trip_id__in=trip_ids)
                    .values("trip_id").annotate(total=db_models.Sum("amount"))):
            spent_by_trip[row["trip_id"]] = row["total"] or Decimal(0)

    # Number of Drive folders saved on each trip's Memories page.
    albums_by_trip = {}
    if trip_ids:
        for row in (MemoryLink.objects.filter(trip_id__in=trip_ids)
                    .values("trip_id").annotate(n=db_models.Count("id"))):
            albums_by_trip[row["trip_id"]] = row["n"]

    cards = []
    total_spent = Decimal(0)
    total_days = 0
    destinations = set()
    years = set()

    for t in trips:
        spent = spent_by_trip.get(t.id, Decimal(0))
        fin = _financial_summary(t.budget, spent)
        days = (t.end_date - t.start_date).days + 1
        participants = t.get_participants()

        cards.append({
            "trip": t,
            "days": max(days, 1),
            "participant_count": len(participants),
            "fin": fin,
            "cover_url": t.cover_url,
            "has_custom_cover": t.has_cover,
            "album_count": albums_by_trip.get(t.id, 0),
            # Only the trip creator (or the site superuser) manages the cover.
            "can_cover": is_trip_owner(t, user),
            "hue": _fallback_hue(t.destination),
            "year": t.end_date.year,
        })

        total_spent += spent
        total_days += max(days, 1)
        destinations.add((t.destination or "").strip().lower())
        years.add(t.end_date.year)

    destinations.discard("")
    return render(request, "trip/trip_list.html", {
        "cards": cards,
        "ring_cards": cards[:8],              # newest trips feed the 3D memory ring
        "ring_pad": list(range(max(0, 6 - len(cards[:8])))),   # "next stop" placeholders
        "ring_n": max(6, len(cards[:8])),
        "any_can_cover": any(c["can_cover"] for c in cards),
        "trips": trips,                       # kept for backward compatibility
        "stats": {
            "trips": len(cards),
            "spent": total_spent,
            "destinations": len(destinations),
            "days": total_days,
        },
        "years": sorted(years, reverse=True),
    })


# ── Cover photo (upload + adjust, stored in Cloudinary) ───────────────────────

COVER_MAX_BYTES = 10 * 1024 * 1024          # Cloudinary free plan limit per image
COVER_FORMATS = {"JPEG", "PNG", "WEBP", "MPO"}


def _clamp(value, lo, hi, default):
    try:
        return min(max(float(value), lo), hi)
    except (TypeError, ValueError):
        return default


def _cover_payload(trip):
    return {
        "ok": True,
        "has_cover": trip.has_cover,
        "cover_url": trip.cover_url,
        "cover_style": trip.cover_style if trip.has_cover else "",
        "pos_x": round(trip.cover_pos_x, 2),
        "pos_y": round(trip.cover_pos_y, 2),
        "zoom": round(trip.cover_zoom, 3),
    }


def _delete_cover_file(field_file):
    """Remove the old image from storage (Cloudinary). Never raises."""
    try:
        if field_file and field_file.name:
            field_file.storage.delete(field_file.name)
    except Exception:
        pass


@login_required
def trip_cover(request, trip_id):
    """Cover-photo management — only the trip creator (or superuser) may change it.

    GET  -> JSON with the current cover and its framing.
    POST -> action=upload (image + pos_x/pos_y/zoom) | adjust | remove.
    """
    trip = get_object_or_404(Trip, id=trip_id)

    if request.method != "POST":
        if not user_can_view(trip, request.user):
            return JsonResponse({"ok": False, "error": "No access."}, status=403)
        data = _cover_payload(trip)
        data["can_manage"] = is_trip_owner(trip, request.user)
        return JsonResponse(data)

    if not is_trip_owner(trip, request.user):
        return JsonResponse(
            {"ok": False, "error": "Only the person who created this trip can change its cover photo."},
            status=403,
        )

    action = request.POST.get("action", "upload")
    pos_x = _clamp(request.POST.get("pos_x"), 0, 100, trip.cover_pos_x)
    pos_y = _clamp(request.POST.get("pos_y"), 0, 100, trip.cover_pos_y)
    zoom = _clamp(request.POST.get("zoom"), 1, 3, trip.cover_zoom)

    if action == "upload":
        f = request.FILES.get("image")
        if not f:
            return JsonResponse({"ok": False, "error": "Choose an image to upload."}, status=400)
        if f.size > COVER_MAX_BYTES:
            return JsonResponse({"ok": False, "error": "That image is larger than 10 MB. Pick a smaller one."}, status=400)
        try:
            from PIL import Image
            img = Image.open(f)
            fmt = img.format
            img.verify()
            f.seek(0)
        except Exception:
            return JsonResponse({"ok": False, "error": "That file isn't a valid image."}, status=400)
        if fmt not in COVER_FORMATS:
            return JsonResponse({"ok": False, "error": "Use a JPG, PNG or WebP image."}, status=400)

        old = trip.cover_image if trip.cover_image else None
        old_name = old.name if old else None
        trip.cover_image = f
        trip.cover_pos_x, trip.cover_pos_y, trip.cover_zoom = pos_x, pos_y, zoom
        trip.save(update_fields=["cover_image", "cover_pos_x", "cover_pos_y", "cover_zoom"])
        if old and old_name and old_name != trip.cover_image.name:
            _delete_cover_file(old)
        notif.cover_changed(trip, actor=request.user)

    elif action == "adjust":
        if not trip.cover_image:
            return JsonResponse({"ok": False, "error": "Upload a cover photo first."}, status=400)
        trip.cover_pos_x, trip.cover_pos_y, trip.cover_zoom = pos_x, pos_y, zoom
        trip.save(update_fields=["cover_pos_x", "cover_pos_y", "cover_zoom"])

    elif action == "remove":
        old = trip.cover_image if trip.cover_image else None
        trip.cover_image = None
        trip.cover_pos_x, trip.cover_pos_y, trip.cover_zoom = 50.0, 50.0, 1.0
        trip.save(update_fields=["cover_image", "cover_pos_x", "cover_pos_y", "cover_zoom"])
        _delete_cover_file(old)

    else:
        return JsonResponse({"ok": False, "error": "Unknown action."}, status=400)

    return JsonResponse(_cover_payload(trip))


# ── Trip dashboard ────────────────────────────────────────────────────────────

@login_required
def trip_dashboard(request, trip_id):
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")
    can_edit = user_can_edit(trip, request.user)
    is_owner = is_trip_owner(trip, request.user)

    # Newest first — drives both the heatmap aggregation and "Recent Expenses"
    expenses = list(Expense.objects.filter(trip=trip).order_by('-created_at'))

    total_expenses   = sum(Decimal(str(exp.amount)) for exp in expenses)
    remaining_budget = trip.budget - total_expenses if trip.budget else Decimal('0')

    try:
        participants = trip.get_participants()
    except Exception:
        participants = []

    cost_per_person = round(total_expenses / len(participants), 2) if participants else None

    # ── Budget alert & percentage ─────────────────────────────────────────────
    budget_alert = get_budget_alert(trip, total_expenses)
    budget_pct = 0
    if trip.budget and trip.budget > 0:
        budget_pct = float(total_expenses) / float(trip.budget) * 100

    # ── Spending Heatmap ──────────────────────────────────────────────────────
    # FIX 1: Use IST (+05:30) when converting created_at to a date so that
    #         expenses logged after midnight IST land on the correct day.
    # FIX 2: Anchor the heatmap window to the trip's own dates, not to today.
    #         Without this, a completed trip (e.g. Aug 2025) always shows a
    #         blank grid because today's 30-day window has zero overlap.
    IST = dt_timezone(timedelta(hours=5, minutes=30))

    daily_totals = defaultdict(float)
    for exp in expenses:
        daily_totals[str(exp.expense_date)] += float(exp.amount)

    hmap_start = trip.start_date
    hmap_end   = trip.end_date
    hmap_days  = (hmap_end - hmap_start).days + 1

    if hmap_days > 60:          # cap at 60 cells so the grid stays readable
        hmap_start = hmap_end - timedelta(days=59)
        hmap_days  = 60

    heatmap_data = []
    for i in range(hmap_days):
        d = hmap_start + timedelta(days=i)
        heatmap_data.append({
            "date":   str(d),
            "amount": round(daily_totals.get(str(d), 0), 2),
        })

    # ── Spending by Category ──────────────────────────────────────────────────
    cat_totals = defaultdict(float)
    for exp in expenses:
        cat_totals[exp.category] += float(exp.amount)

    categories_ranked = sorted(cat_totals.items(), key=lambda x: x[1], reverse=True)
    top_category      = categories_ranked[0] if categories_ranked else None
    category_labels   = [c[0] for c in categories_ranked]
    category_amounts  = [round(c[1], 2) for c in categories_ranked]

    # ── Top Spending Member ───────────────────────────────────────────────────
    member_totals = defaultdict(float)
    for exp in expenses:
        if exp.paid_by:
            member_totals[exp.paid_by] += float(exp.amount)

    members_ranked = sorted(member_totals.items(), key=lambda x: x[1], reverse=True)

    # ── Smart suggestions ─────────────────────────────────────────────────────
    smart_suggestions = get_smart_suggestions(trip, expenses)

    context = {
        'trip':               trip,
        'expenses':           expenses,          # already newest-first
        'total_expenses':     total_expenses,
        'remaining_budget':   remaining_budget,
        'participants':       participants,
        'cost_per_person':    cost_per_person,
        'budget_alert':       budget_alert,
        'budget_pct':         budget_pct,
        'heatmap_data':       heatmap_data,
        'category_labels':    category_labels,
        'category_amounts':   category_amounts,
        'top_category':       top_category,
        'categories_ranked':  categories_ranked,
        'members_ranked':     members_ranked,
        'smart_suggestions':  smart_suggestions,
        'can_edit':           can_edit,
        'is_owner':           is_owner,
        'overview':           budget_overview(trip),
        'my_member':          members_svc.member_for_user(trip, request.user),
        # Budget Forecast and Savings Tracker have been removed.
    }
    return render(request, 'trip/trip_dashboard.html', context)


# ── OCR receipt ───────────────────────────────────────────────────────────────

@login_required
def ocr_receipt(request, trip_id):
    """POST an image → returns extracted amount, GST, merchant as JSON."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_edit(trip, request.user):
        return JsonResponse({"error": "You don't have edit access to this trip."}, status=403)
    if request.method != "POST":
        return JsonResponse({"error": "POST only"}, status=405)

    image_file = request.FILES.get("receipt")
    if not image_file:
        return JsonResponse({"error": "No file provided"}, status=400)

    try:
        from PIL import Image
        import io

        img = Image.open(io.BytesIO(image_file.read()))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        raw_text = pytesseract.image_to_string(img)

        # Amount
        amount = None
        for pat in [
            r'(?:total|amount|subtotal|grand\s*total|net\s*amount)[^\d]*(\d[\d,]*\.?\d*)',
            r'[₹Rs\.]+\s*(\d[\d,]*\.?\d*)',
            r'(\d[\d,]*\.\d{2})\s*(?:INR|Rs|₹)?',
        ]:
            m = re.search(pat, raw_text, re.IGNORECASE)
            if m:
                amount = m.group(1).replace(",", "")
                break

        # GST
        gst = None
        for pat in [
            r'(?:gst|cgst\s*\+\s*sgst|igst|tax)[^\d]*(\d[\d,]*\.?\d*)',
            r'(?:cgst|sgst)[^\d]*(\d[\d,]*\.?\d*)',
        ]:
            matches = re.findall(pat, raw_text, re.IGNORECASE)
            if matches:
                gst = str(round(sum(float(x.replace(",", "")) for x in matches), 2))
                break

        # Merchant
        merchant = None
        skip_words = {"invoice", "receipt", "bill", "tax", "gst", "date", "time"}
        lines = [l.strip() for l in raw_text.splitlines() if len(l.strip()) > 3]
        for line in lines[:5]:
            if not re.match(r'^[\d\s\-\/\.:,]+$', line) and line.lower() not in skip_words:
                merchant = line[:100]
                break

        return JsonResponse({
            "amount":   amount or "",
            "gst":      gst or "",
            "merchant": merchant or "",
            "raw_text": raw_text[:500],
        })

    except ImportError:
        return JsonResponse({"error": "pytesseract not installed."}, status=500)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


# ── Add expense ───────────────────────────────────────────────────────────────

def _parse_expense_date(raw, offline_iso=None, strict=True):
    """
    The date an expense belongs to.

    * a posted date wins (must not be in the future);
    * otherwise an offline-queued expense uses the moment it was queued, converted
      to IST - so it lands on the day it was spent, not the day it synced;
    * otherwise today (IST).
    strict=False (offline sync) never fails: a bad/future date falls back instead,
    so a queued expense can't get stuck on the device forever.
    """
    from django.utils.dateparse import parse_datetime
    today = timezone.localdate()
    raw = (raw or "").strip()
    if raw:
        try:
            d = date.fromisoformat(raw)
        except ValueError:
            if strict:
                raise ValueError("Enter a valid expense date.")
            d = None
        if d is not None:
            if d <= today:
                return d
            if strict:
                raise ValueError("The expense date can't be in the future.")
    if offline_iso:
        dt = parse_datetime(offline_iso.strip())
        if dt is not None:
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt, dt_timezone.utc)
            return min(timezone.localtime(dt).date(), today)
    return today


def _parse_client_uuid(raw):
    """A valid client-generated UUID, or None."""
    import uuid as _uuid
    try:
        return _uuid.UUID(str(raw).strip())
    except (ValueError, AttributeError, TypeError):
        return None


@login_required
def add_expense(request, trip_id):
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_edit(trip, request.user):
        raise PermissionDenied("You don't have edit access to this trip.")

    if request.method == "POST":
        title        = request.POST.get("title")
        amount       = request.POST.get("amount")
        paid_by      = request.POST.get("paid_by")
        category     = request.POST.get("category")
        payment_mode = request.POST.get("payment_mode")

        if not all([title, amount, paid_by, category, payment_mode]):
            return render(request, "trip/add_expense.html", {
                "trip": trip,
                "participants": trip.get_participants(),
                "error": "Please fill all required fields",
            })

        try:
            expense_date = _parse_expense_date(request.POST.get("expense_date"))
        except ValueError as exc:
            return render(request, "trip/add_expense.html", {
                "trip": trip,
                "participants": trip.get_participants(),
                "error": str(exc),
            })

        gst_str      = request.POST.get("gst_amount", "").strip()
        is_recurring = request.POST.get("is_recurring") == "on"
        recurrence   = request.POST.get("recurrence_type", "") or None

        lat_str = request.POST.get('latitude', '').strip()
        lng_str = request.POST.get('longitude', '').strip()
        loc_name = request.POST.get('location_name', '').strip() or None
        try:
            lat = float(lat_str) if lat_str else None
            lng = float(lng_str) if lng_str else None
        except ValueError:
            lat = lng = None

        # Offline-first: the page stamps every form with a UUID. If we already
        # stored this one (a retry whose first response got lost), don't add it twice.
        client_uuid = _parse_client_uuid(request.POST.get("client_uuid"))
        if client_uuid and Expense.objects.filter(client_uuid=client_uuid).exists():
            return redirect("trip_dashboard", trip_id=trip.id)

        expense = Expense.objects.create(
            trip=trip,
            client_uuid=client_uuid,
            title=title,
            amount=float(amount),
            paid_by=paid_by,
            expense_date=expense_date,
            category=category,
            custom_category=request.POST.get("custom_category", ""),
            payment_mode=payment_mode,
            description=request.POST.get("description", ""),
            merchant_name=request.POST.get("merchant_name", "").strip() or None,
            gst_amount=float(gst_str) if gst_str else None,
            is_recurring=is_recurring,
            recurrence_type=recurrence if is_recurring else None,
            latitude=lat,
            longitude=lng,
            location_name=loc_name,
        )

        receipt = request.FILES.get("receipt")
        print("FILES:", request.FILES)
        print("receipt:", request.FILES.get("receipt"))
        receipt = request.FILES.get("receipt")
        if receipt:
            expense.receipt      = receipt
            expense.receipt_type = request.POST.get("receipt_type", "")
            expense.save()

        notif.expense_added(expense, actor=request.user)
        return redirect("trip_dashboard", trip_id=trip.id)

    return render(request, "trip/add_expense.html", {
        "trip": trip,
        "participants": trip.get_participants(),
    })

@login_required
def sync_offline_expense(request, trip_id):
    """
    Receives a single offline-queued expense posted by offline-sync.js.
    Same fields as add_expense but returns JSON and skips receipt upload
    (binary blobs can't be stored in IndexedDB reliably on all browsers).
    """
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "POST required"}, status=405)

    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_edit(trip, request.user):
        return JsonResponse({"ok": False, "error": "Permission denied"}, status=403)

    title        = request.POST.get("title", "").strip()
    amount_str   = request.POST.get("amount", "").strip()
    paid_by      = request.POST.get("paid_by", "").strip()
    category     = request.POST.get("category", "").strip()
    payment_mode = request.POST.get("payment_mode", "").strip()

    if not all([title, amount_str, paid_by, category, payment_mode]):
        return JsonResponse({"ok": False, "error": "Missing required fields"}, status=400)

    try:
        amount = float(amount_str)
    except ValueError:
        return JsonResponse({"ok": False, "error": "Invalid amount"}, status=400)

    gst_str      = request.POST.get("gst_amount", "").strip()
    is_recurring = request.POST.get("is_recurring") == "on"
    recurrence   = request.POST.get("recurrence_type", "") or None

    expense = Expense.objects.create(
        trip=trip,
        title=title,
        amount=amount,
        paid_by=paid_by,
        expense_date=_parse_expense_date(
            request.POST.get("expense_date"),
            offline_iso=request.POST.get("offline_created_at"),
            strict=False,
        ),
        category=category,
        custom_category=request.POST.get("custom_category", ""),
        payment_mode=payment_mode,
        description=request.POST.get("description", ""),
        merchant_name=request.POST.get("merchant_name", "").strip() or None,
        gst_amount=float(gst_str) if gst_str else None,
        is_recurring=is_recurring,
        recurrence_type=recurrence if is_recurring else None,
    )

    notif.expense_added(expense, actor=request.user, synced=True)
    return JsonResponse({
        "ok": True,
        "expense_id": expense.id,
        "message": f"Expense '{title}' synced successfully.",
    })

# ── Offline-first sync (idempotent, batched) ─────────────────────────────────

def _json_auth_required(view):
    """Like login_required, but answers 401 JSON instead of redirecting to the
    login page - a redirect would look like a successful sync to fetch()."""
    from functools import wraps

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"ok": False, "error": "auth_required"}, status=401)
        return view(request, *args, **kwargs)
    return wrapper


from django.views.decorators.csrf import ensure_csrf_cookie as _ensure_csrf_cookie
from django.views.decorators.http import require_POST as _require_POST


@_ensure_csrf_cookie
def offline_sync_ping(request):
    """
    Tiny probe used by the offline queue before it syncs: proves the server is
    really reachable (navigator.onLine can lie), tells us whether the session is
    still valid, and hands out a fresh CSRF token (also refreshes the cookie).
    """
    from django.middleware.csrf import get_token
    resp = JsonResponse({
        "ok": True,
        "authenticated": request.user.is_authenticated,
        "csrf": get_token(request),
    })
    resp["Cache-Control"] = "no-store"
    return resp


def _sync_one_offline_expense(request, item, trip_cache):
    """
    Validate + store one queued expense. Returns a result dict:
      status = synced | duplicate | rejected (permanent) | error (transient, retry)
    """
    import logging
    from decimal import InvalidOperation
    from django.db import IntegrityError

    if not isinstance(item, dict):
        return {"client_uuid": "", "status": "rejected", "error": "Malformed record."}

    cuid = _parse_client_uuid(item.get("client_uuid"))
    out = {"client_uuid": str(cuid) if cuid else str(item.get("client_uuid") or "")}
    if cuid is None:
        return {**out, "status": "rejected", "error": "Invalid expense id."}

    # Already stored (an earlier attempt succeeded but its reply was lost).
    existing = Expense.objects.filter(client_uuid=cuid).only("id").first()
    if existing:
        return {**out, "status": "duplicate", "expense_id": existing.id}

    try:
        trip_id = int(item.get("trip_id"))
    except (TypeError, ValueError):
        return {**out, "status": "rejected", "error": "Invalid trip."}
    if trip_id not in trip_cache:
        trip_cache[trip_id] = Trip.objects.filter(id=trip_id).first()
    trip = trip_cache[trip_id]
    if trip is None:
        return {**out, "status": "rejected", "error": "This trip no longer exists."}
    if not user_can_edit(trip, request.user):
        return {**out, "status": "rejected", "error": "You no longer have edit access to this trip."}

    title        = str(item.get("title") or "").strip()[:200]
    paid_by      = str(item.get("paid_by") or "").strip()[:100]
    category     = str(item.get("category") or "").strip()
    payment_mode = str(item.get("payment_mode") or "").strip()
    if not (title and paid_by and category and payment_mode):
        return {**out, "status": "rejected", "error": "Missing required fields."}
    if category not in {c[0] for c in Expense.CATEGORY_CHOICES}:
        return {**out, "status": "rejected", "error": "Unknown category."}
    if payment_mode not in {p[0] for p in Expense.PAYMENT_CHOICES}:
        return {**out, "status": "rejected", "error": "Unknown payment method."}

    try:
        amount = Decimal(str(item.get("amount")).strip()).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return {**out, "status": "rejected", "error": "Invalid amount."}
    if not amount.is_finite() or amount < 0 or amount >= Decimal("100000000"):
        return {**out, "status": "rejected", "error": "Amount is out of range."}

    gst = None
    gst_raw = str(item.get("gst_amount") or "").strip()
    if gst_raw:
        try:
            gst = Decimal(gst_raw).quantize(Decimal("0.01"))
            if not gst.is_finite() or gst < 0 or gst >= Decimal("100000000"):
                gst = None
        except (InvalidOperation, ValueError):
            gst = None

    def _coord(raw, limit):
        try:
            v = float(str(raw).strip())
        except (TypeError, ValueError):
            return None
        return round(v, 6) if -limit <= v <= limit else None
    lat = _coord(item.get("latitude"), 90)
    lng = _coord(item.get("longitude"), 180)
    if lat is None or lng is None:
        lat = lng = None

    is_recurring = bool(item.get("is_recurring"))
    recurrence = str(item.get("recurrence_type") or "").strip()
    if recurrence not in {r[0] for r in Expense.RECURRENCE_CHOICES}:
        recurrence = ""

    try:
        with transaction.atomic():
            expense = Expense.objects.create(
                trip=trip,
                client_uuid=cuid,
                title=title,
                amount=amount,
                paid_by=paid_by,
                expense_date=_parse_expense_date(
                    str(item.get("expense_date") or ""),
                    offline_iso=str(item.get("created_at") or ""),
                    strict=False,
                ),
                category=category,
                custom_category=str(item.get("custom_category") or "")[:100],
                payment_mode=payment_mode,
                description=str(item.get("description") or ""),
                merchant_name=str(item.get("merchant_name") or "").strip()[:200] or None,
                gst_amount=gst,
                is_recurring=is_recurring,
                recurrence_type=recurrence if (is_recurring and recurrence) else None,
                latitude=lat,
                longitude=lng,
                location_name=str(item.get("location_name") or "").strip()[:300] or None,
            )
    except IntegrityError:
        # Lost a race with a parallel request carrying the same UUID.
        existing = Expense.objects.filter(client_uuid=cuid).only("id").first()
        if existing:
            return {**out, "status": "duplicate", "expense_id": existing.id}
        return {**out, "status": "error", "error": "Could not save right now."}
    except Exception:
        logging.getLogger(__name__).exception("offline expense sync failed")
        return {**out, "status": "error", "error": "Server error while saving."}

    try:
        notif.expense_added(expense, actor=request.user, synced=True)
    except Exception:  # the expense is saved; a notification problem must not undo that
        logging.getLogger(__name__).exception("expense_added notification failed")
    return {**out, "status": "synced", "expense_id": expense.id}


@_json_auth_required
@_require_POST
def sync_offline_expenses(request):
    """
    Batch endpoint for the offline queue. Body: {"expenses": [ {client_uuid,
    trip_id, title, amount, ...}, ... ]}. Always answers per record so the
    client only deletes/marks what the server really confirmed.
    """
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "error": "Invalid JSON."}, status=400)
    items = payload.get("expenses") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return JsonResponse({"ok": False, "error": "'expenses' must be a list."}, status=400)
    if len(items) > 100:
        return JsonResponse({"ok": False, "error": "Too many expenses in one request."}, status=413)

    trip_cache = {}
    results = [_sync_one_offline_expense(request, it, trip_cache) for it in items]
    return JsonResponse({"ok": True, "results": results})


# ── View / filter expenses ────────────────────────────────────────────────────

@login_required
def view_expenses(request, trip_id):
    trip     = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")
    expenses = Expense.objects.filter(trip=trip).order_by('-expense_date', '-created_at')

    date_from    = request.GET.get('date_from', '')
    date_to      = request.GET.get('date_to', '')
    member       = request.GET.get('member', '')
    category     = request.GET.get('category', '')
    payment_mode = request.GET.get('payment_mode', '')
    amount_min   = request.GET.get('amount_min', '')
    amount_max   = request.GET.get('amount_max', '')
    recurring    = request.GET.get('recurring', '')
    favorites    = request.GET.get('favorites', '')
    receipt_type = request.GET.get('receipt_type', '')
    search_q     = request.GET.get('q', '').strip()

    if date_from:    expenses = expenses.filter(expense_date__gte=date_from)
    if date_to:      expenses = expenses.filter(expense_date__lte=date_to)
    if member:       expenses = expenses.filter(paid_by__iexact=member)
    if category:     expenses = expenses.filter(category=category)
    if payment_mode: expenses = expenses.filter(payment_mode=payment_mode)
    if amount_min:   expenses = expenses.filter(amount__gte=Decimal(amount_min))
    if amount_max:   expenses = expenses.filter(amount__lte=Decimal(amount_max))
    if recurring == 'yes':     expenses = expenses.filter(is_recurring=True)
    elif recurring == 'no':    expenses = expenses.filter(is_recurring=False)
    if favorites == 'yes':     expenses = expenses.filter(is_favorite=True)
    if receipt_type:           expenses = expenses.filter(receipt_type=receipt_type)

    if search_q:
        from django.db.models import Q
        expenses = expenses.filter(
            Q(title__icontains=search_q) |
            Q(description__icontains=search_q) |
            Q(merchant_name__icontains=search_q) |
            Q(paid_by__icontains=search_q)
        )

    all_expenses     = Expense.objects.filter(trip=trip)
    total_expenses   = sum(Decimal(e.amount) for e in all_expenses)
    filtered_total   = sum(Decimal(e.amount) for e in expenses)
    remaining_budget = trip.budget - total_expenses if trip.budget else None

    context = {
        "trip":             trip,
        "expenses":         expenses,
        "total_expenses":   total_expenses,
        "filtered_total":   filtered_total,
        "remaining_budget": remaining_budget,
        "participants":     trip.get_participants(),
        "categories":       [c[0] for c in Expense.CATEGORY_CHOICES],
        "payment_modes":    [p[0] for p in Expense.PAYMENT_CHOICES],
        "budget_alert":     get_budget_alert(trip, total_expenses),
        "smart_suggestions": get_smart_suggestions(trip, list(all_expenses)),
        "f_date_from":      date_from,
        "f_date_to":        date_to,
        "f_member":         member,
        "f_category":       category,
        "f_payment_mode":   payment_mode,
        "f_amount_min":     amount_min,
        "f_amount_max":     amount_max,
        "f_recurring":      recurring,
        "f_favorites":      favorites,
        "f_receipt_type":   receipt_type,
        "f_search_q":       search_q,
        "can_edit":         user_can_edit(trip, request.user),
        "any_filter_active": any([
            date_from, date_to, member, category, payment_mode,
            amount_min, amount_max, recurring, favorites, receipt_type, search_q,
        ]),
    }
    return render(request, "trip/view_expenses.html", context)


# ── Toggle favourite ──────────────────────────────────────────────────────────

@login_required
def toggle_favorite(request, expense_id):
    if request.method != "POST":
        return JsonResponse({"error": "POST only"}, status=405)
    expense = get_object_or_404(Expense, id=expense_id)
    if not user_can_edit(expense.trip, request.user):
        return JsonResponse({"error": "You don't have edit access to this trip."}, status=403)
    expense.is_favorite = not expense.is_favorite
    expense.save(update_fields=["is_favorite"])
    return JsonResponse({"is_favorite": expense.is_favorite})


# ── Edit trip ─────────────────────────────────────────────────────────────────

@login_required
def edit_trip(request, trip_id):
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_edit(trip, request.user):
        raise PermissionDenied("You don't have edit access to this trip.")

    participants = trip.get_participants()
    while len(participants) < 15:
        participants.append("")

    if request.method == "POST":
        old_names = trip.get_participants()          # same order the form was rendered in
        before = notif.snapshot_trip(trip)
        new_fields = [request.POST.get(f"friend{i}", "") for i in range(1, 16)]

        # Two people with the same name could never be told apart in a split.
        typed = [n.strip().casefold() for n in new_fields if n.strip()]
        if len(typed) != len(set(typed)):
            return render(request, "trip/edit_trip.html", {
                "trip": trip,
                "participants": [n for n in new_fields] + [""] * max(0, 15 - len(new_fields)),
                "is_owner": is_trip_owner(trip, request.user),
                "error": "Two participants have the same name. Please make each name unique.",
            })

        trip.name        = request.POST.get("trip_name")
        trip.destination = request.POST.get("destination")
        trip.start_date  = request.POST.get("start_date")
        trip.end_date    = request.POST.get("end_date")
        trip.budget      = request.POST.get("budget")
        trip.participants = json.dumps(new_fields)
        with transaction.atomic():
            trip.save()
            # A renamed participant must keep their splits / payments / expenses
            # and (new) their link to a real user account.
            renames = []
            for i, old in enumerate(old_names):
                new = new_fields[i].strip() if i < len(new_fields) else ""
                if new and new != old:
                    renames.append((old, new))
            members_svc.apply_renames(trip, renames)
            members_svc.sync_members(trip)
        notif.trip_edited(trip, before, actor=request.user, renames=renames)
        return redirect("trip_history")

    return render(request, "trip/edit_trip.html", {
        "trip": trip,
        "participants": participants,
        "is_owner": is_trip_owner(trip, request.user),
    })


# ── Manage access (owner only) ────────────────────────────────────────────────

INVITE_EXPIRY_DAYS = {"1": 1, "7": 7, "30": 30, "never": None}
MAX_ACTIVE_INVITES = 5


def _access_context(request, trip):
    members_svc.ensure_members(trip)
    invites = [
        {"obj": inv, "url": request.build_absolute_uri(reverse("join_trip", args=[inv.token]))}
        for inv in trip.invites.select_related("created_by") if inv.is_usable
    ]
    return {
        "trip": trip,
        "collaborators": trip.collaborators.select_related("user"),
        "members": trip.members.select_related("user"),
        "invites": invites,
    }


@login_required
def manage_access(request, trip_id):
    trip = get_object_or_404(Trip, id=trip_id)
    if not is_trip_owner(trip, request.user):
        raise PermissionDenied("Only the trip owner can manage access.")

    if request.method == "POST":
        action = request.POST.get("action")
        permission = request.POST.get("permission", "view")
        if permission not in ("view", "edit"):
            permission = "view"

        try:
            if action == "add":
                target = members_svc.find_user(request.POST.get("username"))
                if target.id == trip.created_by_id:
                    raise members_svc.MemberError("You already own this trip.")
                previous = (TripCollaborator.objects.filter(trip=trip, user=target)
                            .values_list("permission", flat=True).first())
                TripCollaborator.objects.update_or_create(
                    trip=trip, user=target, defaults={"permission": permission},
                )
                notif.access_set(trip, target, permission, previous=previous, actor=request.user)
                messages.success(request, f"@{target.username} can now open this trip.")

            elif action == "remove":
                collab = TripCollaborator.objects.filter(id=request.POST.get("collab_id"), trip=trip).first()
                if collab:
                    # No access any more -> no longer "that person" in the splits either.
                    removed_user = collab.user
                    for m in trip.members.filter(user=collab.user):
                        members_svc.unlink_member(m)
                    collab.delete()
                    notif.access_removed(trip, removed_user, actor=request.user)

            elif action == "link_member":
                member = get_object_or_404(TripMember, id=request.POST.get("member_id"), trip=trip)
                if request.POST.get("identifier", "").strip():
                    target = members_svc.find_user(request.POST.get("identifier"))
                else:
                    target = request.user       # the "This is me" button
                members_svc.link_member(trip, member, target, permission)
                notif.member_linked(trip, member, target, actor=request.user)
                messages.success(request, f"{member.name} is now linked to @{target.username}.")

            elif action == "unlink_member":
                member = get_object_or_404(TripMember, id=request.POST.get("member_id"), trip=trip)
                old_user = member.user
                members_svc.unlink_member(member)
                notif.member_unlinked(trip, member.name, old_user, actor=request.user)
                messages.success(request, f"{member.name} is no longer linked to an account.")

            elif action == "create_invite":
                active = sum(1 for i in trip.invites.all() if i.is_usable)
                if active >= MAX_ACTIVE_INVITES:
                    raise members_svc.MemberError("You already have 5 active invite links. Revoke one first.")
                days = INVITE_EXPIRY_DAYS.get(request.POST.get("expiry", "7"), 7)
                TripInvite.objects.create(
                    trip=trip, permission=permission, created_by=request.user,
                    expires_at=timezone.now() + timedelta(days=days) if days else None,
                )
                messages.success(request, "Invite link created. Anyone who opens it can join as one of the people below.")

            elif action == "revoke_invite":
                TripInvite.objects.filter(id=request.POST.get("invite_id"), trip=trip).update(is_active=False)
                messages.success(request, "Invite link revoked.")
        except members_svc.MemberError as exc:
            messages.error(request, str(exc))

        return redirect("manage_access", trip_id=trip.id)

    return render(request, "trip/manage_access.html", _access_context(request, trip))


# ── Join a trip from a share link ─────────────────────────────────────────────

@login_required
def join_trip(request, token):
    invite = TripInvite.objects.select_related("trip", "trip__created_by").filter(token=token).first()
    if invite is None or not invite.is_usable:
        return render(request, "trip/join_trip.html", {"invalid": True}, status=410)

    trip = invite.trip
    members_svc.ensure_members(trip)

    if trip.created_by_id == request.user.id:
        messages.info(request, "This is your own trip - share the link with your friends.")
        return redirect("trip_dashboard", trip_id=trip.id)
    mine = members_svc.member_for_user(trip, request.user)
    if mine:
        messages.info(request, f"You're already on this trip as {mine.name}.")
        return redirect("my_balance", trip_id=trip.id)

    if request.method == "POST":
        choice = request.POST.get("member_id", "")
        try:
            if choice == "none":
                members_svc.ensure_access(trip, request.user, invite.permission)
                notif.member_joined(trip, request.user, None, actor=request.user)
                messages.success(request, f"You can now open {trip.name}.")
                return redirect("trip_dashboard", trip_id=trip.id)
            member = get_object_or_404(TripMember, id=choice, trip=trip)
            members_svc.link_member(trip, member, request.user, invite.permission)
            notif.member_joined(trip, request.user, member, actor=request.user)
            messages.success(request, f"Welcome! You're {member.name} on {trip.name}.")
            return redirect("my_balance", trip_id=trip.id)
        except members_svc.MemberError as exc:
            messages.error(request, str(exc))
            return redirect("join_trip", token=token)

    return render(request, "trip/join_trip.html", {
        "invite": invite, "trip": trip,
        "free_members": members_svc.unclaimed_members(trip),
    })


# ── Personal "you owe / you are owed" ─────────────────────────────────────────

@login_required
def my_balance(request, trip_id):
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")
    members_svc.ensure_members(trip)
    me = members_svc.member_for_user(trip, request.user)
    ctx = {
        "trip": trip, "me": me,
        "is_owner": is_trip_owner(trip, request.user),
        "free_members": members_svc.unclaimed_members(trip),
    }
    if me:
        splits, payments, net = _trip_balances(trip)
        transactions = simplify(net, connections(splits, payments))
        i_owe = [t for t in transactions if t["from_person"] == me.name]
        owed_to_me = [t for t in transactions if t["to_person"] == me.name]
        shares = []
        for sp in splits:
            for e in sp.entries.all():
                if e.person == me.name:
                    shares.append({
                        "title": sp.title, "total": sp.total_amount, "paid_by": sp.paid_by,
                        "share": e.amount_owed, "i_paid": sp.paid_by == me.name,
                        "when": sp.created_at,
                    })
        my_payments = [p for p in payments if me.name in (p.from_person, p.to_person)]
        pending = _pending_payments(trip)
        to_confirm = [p for p in pending if p.to_person == me.name]
        waiting_on = [p for p in pending if p.from_person == me.name]
        paid_total = sum(
            (e.amount for e in Expense.objects.filter(trip=trip, paid_by=me.name)), Decimal("0")
        )
        ctx.update({
            "net": net.get(me.name, Decimal("0")),
            "i_owe": i_owe, "owed_to_me": owed_to_me,
            "total_owe": sum((t["amount"] for t in i_owe), Decimal("0")),
            "total_owed": sum((t["amount"] for t in owed_to_me), Decimal("0")),
            "shares": shares, "my_payments": my_payments, "paid_total": paid_total,
            "to_confirm": to_confirm, "waiting_on": waiting_on,
        })
    return render(request, "trip/my_balance.html", ctx)


@login_required
def link_me(request, trip_id):
    """Owner shortcut: 'this participant is me'."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not is_trip_owner(trip, request.user):
        raise PermissionDenied("Only the trip owner can link themselves directly.")
    if request.method == "POST":
        member = get_object_or_404(TripMember, id=request.POST.get("member_id"), trip=trip)
        try:
            members_svc.link_member(trip, member, request.user)
            messages.success(request, f"You're now {member.name} on this trip.")
        except members_svc.MemberError as exc:
            messages.error(request, str(exc))
    return redirect("my_balance", trip_id=trip.id)


# ── Category budgets + daily limit ────────────────────────────────────────────

CATEGORY_ICONS = {
    "Accommodation": "🏨", "Transport": "🚗", "Food & Dining": "🍽️", "Drinks": "🍻",
    "Activities & Entertainment": "🎟️", "Shopping & Souvenirs": "🛍️",
    "Emergency / Medical": "🏥", "Tips & Service Charges": "💁", "Other": "💰",
}


@login_required
def trip_budgets(request, trip_id):
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_edit(trip, request.user):
        raise PermissionDenied("You don't have edit access to this trip.")

    if request.method == "POST":
        try:
            budgets_before = notif.snapshot_budgets(trip)
            total = save_budget_form(trip, request.POST)
            notif.budgets_page_saved(trip, budgets_before, actor=request.user)
            messages.success(request, "Budgets saved.")
            if trip.budget and total > trip.budget:
                messages.warning(
                    request,
                    f"Your category budgets add up to ₹{total:.0f}, which is more than the "
                    f"trip budget of ₹{trip.budget:.0f}. That's allowed - just keep an eye on it.",
                )
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("trip_budgets", trip_id=trip.id)

    current = {b.category: b.amount for b in trip.category_budgets.all()}
    spent = {
        r["category"]: r["s"]
        for r in Expense.objects.filter(trip=trip).values("category").annotate(s=Sum("amount"))
    }
    rows = [
        {"i": i, "category": c, "icon": CATEGORY_ICONS.get(c, "💰"),
         "amount": current.get(c), "spent": spent.get(c, Decimal("0"))}
        for i, c in enumerate(CATEGORY_ORDER)
    ]
    return render(request, "trip/budgets.html", {
        "trip": trip, "rows": rows,
        "overview": budget_overview(trip),
        "category_total": sum(current.values(), Decimal("0")),
    })


# ── Trip memories (Drive albums, highlights, photos from the road) ────────────

MAX_MEMORY_LINKS = 12


@login_required
def trip_photos_videos(request, trip_id):
    """The trip's Memories page. URL name kept so every existing link works."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")

    expenses = list(Expense.objects.filter(trip=trip).order_by("created_at", "id"))
    total_spent = sum((Decimal(e.amount) for e in expenses), Decimal(0))
    days = max((trip.end_date - trip.start_date).days + 1, 1)
    participants = trip.get_participants()

    biggest = max(expenses, key=lambda e: e.amount) if expenses else None
    cat_totals = defaultdict(Decimal)
    for e in expenses:
        cat_totals[e.custom_category or e.category] += Decimal(e.amount)
    top_category = max(cat_totals.items(), key=lambda kv: kv[1]) if cat_totals else None

    places = []
    seen = set()
    for e in expenses:
        name = (e.location_name or "").strip()
        if name and name.lower() not in seen:
            seen.add(name.lower())
            places.append(name)

    moments = []
    for e in expenses:
        if e.receipt_type == "photo" and e.receipt:
            try:
                url = e.receipt.url
            except Exception:
                continue
            moments.append({
                "title": e.title,
                "place": (e.location_name or "").strip(),
                "date": e.expense_date,
                "thumb": Trip._cloudinary_resize(url, 700),
                "full": Trip._cloudinary_resize(url, 1800),
            })

    return render(request, "trip/trip_photos_videos.html", {
        "trip": trip,
        "links": list(trip.memory_links.all()),
        "can_edit": user_can_edit(trip, request.user),
        "can_cover": is_trip_owner(trip, request.user),
        "is_past": trip.end_date < timezone.now().date(),
        "hue": _fallback_hue(trip.destination),
        "days": days,
        "traveller_count": len(participants),
        "participants": participants,
        "expense_count": len(expenses),
        "total_spent": total_spent,
        "biggest": biggest,
        "top_category": top_category,
        "favorite_count": sum(1 for e in expenses if e.is_favorite),
        "places": places[:12],
        "place_count": len(places),
        "moments": moments,
        "max_links": MAX_MEMORY_LINKS,
        "kind_choices": MemoryLink.KIND_CHOICES,
        "saved": request.GET.get("saved") == "1",
    })


@login_required
def memory_links_save(request, trip_id):
    """Replace this trip's Drive links with the submitted rows (owner/editors)."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_edit(trip, request.user):
        raise PermissionDenied("You don't have edit access to this trip.")
    if request.method != "POST":
        return redirect("trip_photos_videos", trip_id=trip.id)

    from django.core.validators import URLValidator
    from django.core.exceptions import ValidationError
    from django.db import transaction

    kinds = request.POST.getlist("kind")
    labels = request.POST.getlist("label")
    urls = request.POST.getlist("url")
    valid_kinds = {k for k, _ in MemoryLink.KIND_CHOICES}
    validator = URLValidator(schemes=["http", "https"])

    rows, bad = [], []
    for i, raw in enumerate(urls[:MAX_MEMORY_LINKS]):
        url = (raw or "").strip()
        if not url:
            continue                                   # blank row = removed
        try:
            validator(url)
        except ValidationError:
            bad.append(i + 1)
            continue
        kind = kinds[i] if i < len(kinds) and kinds[i] in valid_kinds else "other"
        label = (labels[i].strip() if i < len(labels) else "")[:60] or dict(MemoryLink.KIND_CHOICES)[kind]
        rows.append((kind, label, url[:500]))

    if bad:
        from django.contrib import messages
        messages.error(request, "Row(s) " + ", ".join(map(str, bad)) +
                       " don't contain a valid link — nothing was saved.")
        return redirect("trip_photos_videos", trip_id=trip.id)

    before_urls = set(trip.memory_links.values_list("url", flat=True))
    with transaction.atomic():
        trip.memory_links.all().delete()
        MemoryLink.objects.bulk_create([
            MemoryLink(trip=trip, kind=k, label=l, url=u, position=i)
            for i, (k, l, u) in enumerate(rows)
        ])
    notif.memory_links_saved(trip, before_urls, actor=request.user)
    return redirect(reverse("trip_photos_videos", args=[trip.id]) + "?saved=1")


# ── Budget alert helper ───────────────────────────────────────────────────────

def get_budget_alert(trip, total_expenses):
    """Trip-level alert. The 70/80/90/100 % ladder lives in budget_utils.alert_for_pct
    so category budgets use exactly the same thresholds."""
    if not trip.budget or trip.budget == 0:
        return None
    pct = float(total_expenses) / float(trip.budget) * 100
    return alert_for_pct(pct)


# ── Smart suggestions helper ──────────────────────────────────────────────────

def get_smart_suggestions(trip, expenses):
    tips = []
    if not expenses:
        return tips

    total = float(sum(Decimal(e.amount) for e in expenses))
    if total == 0:
        return tips

    cat_totals = defaultdict(float)
    for e in expenses:
        cat_totals[e.category] += float(e.amount)

    top_cat = max(cat_totals, key=cat_totals.get)
    top_pct = cat_totals[top_cat] / total * 100
    tips.append(f"💸 You spend {top_pct:.0f}% on {top_cat}. That's your biggest category.")

    person_totals = defaultdict(float)
    for e in expenses:
        person_totals[e.paid_by] += float(e.amount)

    if len(person_totals) > 1:
        top_person = max(person_totals, key=person_totals.get)
        top_person_pct = person_totals[top_person] / total * 100
        tips.append(f"👤 {top_person} paid the most — {top_person_pct:.0f}% of all expenses.")

    recurring_count = sum(1 for e in expenses if e.is_recurring)
    if recurring_count:
        recurring_total = sum(float(e.amount) for e in expenses if e.is_recurring)
        tips.append(f"🔁 You have {recurring_count} recurring expense(s) totalling ₹{recurring_total:.0f}.")

    if trip.budget and trip.budget > 0:
        daily_budget = float(trip.budget) / max((trip.end_date - trip.start_date).days, 1)
        unique_days = len(set(e.expense_date for e in expenses))
        daily_spend = total / max(unique_days, 1)
        if daily_spend > daily_budget:
            tips.append(f"📅 You're spending ₹{daily_spend:.0f}/day — daily budget is ₹{daily_budget:.0f}.")

    most_exp = max(expenses, key=lambda e: e.amount)
    tips.append(f"🏆 Biggest single expense: {most_exp.title} (₹{most_exp.amount}).")

    return tips


# ── Split bill ────────────────────────────────────────────────────────────────

@login_required
def split_bill(request, trip_id):
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_edit(trip, request.user):
        raise PermissionDenied("You don't have edit access to this trip.")
    participants = trip.get_participants()
    past_splits  = SplitBill.objects.filter(trip=trip).prefetch_related("entries").order_by("-created_at")

    def _error(msg):
        return render(request, "trip/split_bill.html", {
            "trip": trip, "participants": participants,
            "past_splits": past_splits, "error": msg,
        })

    if request.method == "POST":
        title      = request.POST.get("title", "").strip()
        split_type = request.POST.get("split_type", "equal")
        raw_people = request.POST.getlist("people")

        if not title or not request.POST.get("total_amount", "").strip() \
                or not request.POST.get("paid_by", "").strip() or not raw_people:
            return _error("Fill in all required fields and select at least one person.")

        try:
            total = to_decimal(request.POST.get("total_amount"), "Total amount")

            # Names must match real trip participants (trim / case-insensitive).
            paid_by = canonical_name(request.POST.get("paid_by"), participants)
            if paid_by is None:
                raise SplitError("The person who paid is not a participant of this trip.")
            people, extras = [], {}
            for raw in raw_people:
                name = canonical_name(raw, participants)
                if name is None:
                    raise SplitError(f"'{raw}' is not a participant of this trip.")
                people.append(name)
                for prefix in ("pct_", "exact_", "shares_"):
                    val = request.POST.get(f"{prefix}{raw}")
                    if val not in (None, ""):
                        extras[name] = val

            entries = build_split_entries(split_type, total, people, paid_by, extras)
        except SplitError as exc:
            return _error(str(exc))

        with transaction.atomic():
            split = SplitBill.objects.create(
                trip=trip, title=title, total_amount=total.quantize(Decimal("0.01")),
                paid_by=paid_by, split_type=split_type,
            )
            SplitEntry.objects.bulk_create([
                SplitEntry(split=split, person=person, amount_owed=amount,
                           percentage=pct, shares=shares)
                for person, amount, pct, shares in entries
            ])
        notif.split_created(split, actor=request.user)
        return redirect("settlement", trip_id=trip.id)

    return render(request, "trip/split_bill.html", {
        "trip": trip, "participants": participants, "past_splits": past_splits,
    })


# ── Settlement ────────────────────────────────────────────────────────────────

def _trip_balances(trip):
    splits   = SplitBill.objects.filter(trip=trip).prefetch_related("entries")
    # Only CONFIRMED payments change balances; "I've paid" claims stay pending
    # until the receiver (or the owner) confirms them.
    payments = SettlementPayment.objects.filter(trip=trip, status="confirmed")
    return splits, payments, compute_balances(splits, payments)


def _pending_payments(trip):
    return list(SettlementPayment.objects.filter(trip=trip, status="pending")
                .select_related("marked_by").order_by("created_at"))


def _can_see_upi(me, owner, from_person, to_person):
    """UPI IDs are only shown to the people in the payment and the trip owner."""
    return bool(owner or (me and me.name in (from_person, to_person)))


def _transaction_rows(trip, transactions, pending, me, owner):
    """The suggested payments, enriched with UPI links and any pending claims."""
    members = {m.name: m for m in trip.members.all()}
    rows = []
    for i, t in enumerate(transactions, 1):
        payee = members.get(t["to_person"])
        vpa = payee.upi_id if payee else ""
        mine = [p for p in pending if p.from_person == t["from_person"] and p.to_person == t["to_person"]]
        claimed = sum((p.amount for p in mine), Decimal("0"))
        to_pay = t["amount"] - claimed
        is_payer = bool(me and me.name == t["from_person"])
        row = dict(t, idx=i, pending=mine, claimed=claimed,
                   to_pay=to_pay if to_pay > 0 else Decimal("0"),
                   is_payer=is_payer, has_vpa=bool(vpa), upi_link=None, qr_url=None,
                   app_links=[], vpa="", payee_linked=bool(payee and payee.user_id))
        if is_payer and vpa and to_pay > 0:
            row["upi_link"] = build_upi_link(vpa, t["to_person"], to_pay, f"{trip.name} settlement")
            row["app_links"] = build_app_links(row["upi_link"])
            row["vpa"] = vpa  # only ever set for the payer, who already gets it inside the link/QR
            row["qr_url"] = reverse("settlement_qr", args=[trip.id]) + "?" + urlencode(
                {"from": t["from_person"], "to": t["to_person"]})
        rows.append(row)
    return rows


def _pending_rows(pending, me, user, owner):
    rows = []
    for p in pending:
        is_receiver = bool(me and me.name == p.to_person)
        is_payer = p.marked_by_id == user.id or bool(me and me.name == p.from_person)
        rows.append({"p": p, "can_resolve": is_receiver or owner, "can_withdraw": is_payer or owner,
                     "is_receiver": is_receiver})
    return rows


@login_required
def settlement(request, trip_id):
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")
    members_svc.ensure_members(trip)
    splits, payments, net = _trip_balances(trip)
    me = members_svc.member_for_user(trip, request.user)
    owner = is_trip_owner(trip, request.user)
    pending = _pending_payments(trip)
    transactions = simplify(net, connections(splits, payments))

    return render(request, "trip/settlement.html", {
        "trip": trip, "splits": splits, "net": net, "transactions": transactions,
        "rows": _transaction_rows(trip, transactions, pending, me, owner),
        "pending_rows": _pending_rows(pending, me, request.user, owner),
        "payments": payments, "can_edit": user_can_edit(trip, request.user),
        "my_member": me, "is_owner": owner,
    })


@login_required
def settlement_qr(request, trip_id):
    """SVG QR code for one suggested payment (payer, payee and the owner only)."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")
    splits, payments, net = _trip_balances(trip)
    frm = canonical_name(request.GET.get("from"), net.keys())
    to = canonical_name(request.GET.get("to"), net.keys())
    t = next((x for x in simplify(net, connections(splits, payments))
              if x["from_person"] == frm and x["to_person"] == to), None)
    if t is None:
        raise Http404("No such payment.")
    me = members_svc.member_for_user(trip, request.user)
    if not _can_see_upi(me, is_trip_owner(trip, request.user), frm, to):
        raise PermissionDenied("You can't see this payment's UPI details.")
    payee = trip.members.filter(name=to).first()
    claimed = sum((p.amount for p in _pending_payments(trip)
                   if p.from_person == frm and p.to_person == to), Decimal("0"))
    amount = t["amount"] - claimed
    if not payee or not payee.upi_id or amount <= 0:
        raise Http404("Nothing to pay.")
    svg = qr_svg(build_upi_link(payee.upi_id, to, amount, f"{trip.name} settlement"))
    if svg is None:
        return HttpResponse("QR codes aren't available on this server.", status=503, content_type="text/plain")
    resp = HttpResponse(svg, content_type="image/svg+xml")
    resp["Cache-Control"] = "private, no-store"
    return resp


@login_required
def settlement_claim_paid(request, trip_id):
    """The payer says 'I've paid' -> a PENDING payment the receiver must confirm."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")
    if request.method == "POST":
        me = members_svc.member_for_user(trip, request.user)
        try:
            if me is None:
                raise SplitError("Your account isn't linked to a name on this trip yet. Ask the trip owner to link you.")
            amount = to_decimal(request.POST.get("amount"), "Amount")
            try:
                utr = clean_utr(request.POST.get("utr"))
            except UpiError as exc:
                raise SplitError(str(exc))
            with transaction.atomic():
                Trip.objects.select_for_update().get(pk=trip.pk)
                _, _, net = _trip_balances(trip)
                if utr and SettlementPayment.objects.filter(trip=trip, utr=utr).exists():
                    raise SplitError("That UPI reference number was already used for another payment on this trip.")
                to_person = canonical_name(request.POST.get("to_person"), net.keys())
                if not to_person:
                    raise SplitError("Unknown person in this payment.")
                amount = validate_payment(net, me.name, to_person, amount)
                already = sum((p.amount for p in _pending_payments(trip)
                               if p.from_person == me.name and p.to_person == to_person), Decimal("0"))
                limit = min(-net.get(me.name, Decimal(0)), net.get(to_person, Decimal(0)))
                if amount + already > limit:
                    raise SplitError(f"You've already told us about ₹{already} paid to {to_person} that "
                                     f"they haven't confirmed yet.")
                claim = SettlementPayment.objects.create(
                    trip=trip, from_person=me.name, to_person=to_person, amount=amount,
                    status="pending", marked_by=request.user, utr=utr,
                )
            notif.payment_claimed(claim, actor=request.user)
            messages.success(request, f"Marked ₹{amount} as paid to {to_person}. They'll need to confirm it.")
        except SplitError as exc:
            messages.error(request, str(exc))
    return redirect("settlement", trip_id=trip.id)


@login_required
def settlement_pending_action(request, trip_id, payment_id):
    """confirm / reject (receiver or owner) or withdraw (payer or owner) a pending payment."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")
    pay = get_object_or_404(SettlementPayment, id=payment_id, trip=trip, status="pending")
    me = members_svc.member_for_user(trip, request.user)
    owner = is_trip_owner(trip, request.user)
    is_receiver = bool(me and me.name == pay.to_person)
    is_payer = pay.marked_by_id == request.user.id or bool(me and me.name == pay.from_person)
    action = request.POST.get("action")

    if request.method == "POST":
        if action in ("confirm", "reject") and not (is_receiver or owner):
            raise PermissionDenied("Only the person being paid (or the trip owner) can do that.")
        if action == "withdraw" and not (is_payer or owner):
            raise PermissionDenied("Only the person who paid (or the trip owner) can withdraw this.")
        if action not in ("confirm", "reject", "withdraw"):
            return redirect("settlement", trip_id=trip.id)

        if action == "confirm":
            try:
                with transaction.atomic():
                    Trip.objects.select_for_update().get(pk=trip.pk)
                    pay = SettlementPayment.objects.select_for_update().get(pk=pay.pk)
                    if pay.status != "pending":
                        raise SplitError("That payment was already handled.")
                    _, _, net = _trip_balances(trip)
                    validate_payment(net, pay.from_person, pay.to_person, pay.amount)
                    pay.status = "confirmed"
                    pay.confirmed_by = request.user
                    pay.confirmed_at = timezone.now()
                    pay.save(update_fields=["status", "confirmed_by", "confirmed_at"])
                notif.payment_confirmed(pay, actor=request.user)
                messages.success(request, f"Confirmed: {pay.from_person} paid ₹{pay.amount} to {pay.to_person}.")
            except SplitError as exc:
                messages.error(request, f"Couldn't confirm this: {exc} You can mark it as not received instead.")
        else:
            pay.delete()
            if action == "withdraw":
                notif.payment_withdrawn(pay, actor=request.user)
            else:
                notif.payment_rejected(pay, actor=request.user)
            messages.success(request, "Payment claim removed." if action == "withdraw"
                             else "Marked as not received - the amount is still due.")
    return redirect("settlement", trip_id=trip.id)


@login_required
def set_upi_id(request, trip_id):
    """Save a member's UPI ID. Allowed for the linked user themselves and the trip owner."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")
    back = request.POST.get("next") if request.POST.get("next") in ("my_balance", "manage_access", "settlement") else "my_balance"
    if request.method == "POST":
        member = get_object_or_404(TripMember, id=request.POST.get("member_id"), trip=trip)
        if not (is_trip_owner(trip, request.user) or member.user_id == request.user.id):
            raise PermissionDenied("You can only change your own UPI ID.")
        raw = request.POST.get("upi_id", "").strip()
        try:
            vpa = clean_vpa(raw) if raw else ""
        except UpiError as exc:
            messages.error(request, str(exc))
            return redirect(back, trip_id=trip.id)
        member.upi_id = vpa
        member.save(update_fields=["upi_id", "updated_at"])
        if vpa:
            notif.upi_added(trip, member, actor=request.user)
        if vpa and request.POST.get("apply_all") == "on" and member.user_id == request.user.id:
            TripMember.objects.filter(user=request.user).exclude(pk=member.pk).update(
                upi_id=vpa, updated_at=timezone.now())
        messages.success(request, f"UPI ID saved for {member.name}." if vpa else f"UPI ID removed for {member.name}.")
    return redirect(back, trip_id=trip.id)


@login_required
def mark_settlement_paid(request, trip_id):
    """Record a real payment so it persists across reloads (Splitwise-style)."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_edit(trip, request.user):
        raise PermissionDenied("You don't have edit access to this trip.")
    if request.method == "POST":
        try:
            amount = to_decimal(request.POST.get("amount"), "Amount")
            with transaction.atomic():
                # Lock the trip row so two quick submits can't both pass validation.
                Trip.objects.select_for_update().get(pk=trip.pk)
                _, _, net = _trip_balances(trip)
                from_person = canonical_name(request.POST.get("from_person"), net.keys())
                to_person   = canonical_name(request.POST.get("to_person"), net.keys())
                if not from_person or not to_person:
                    raise SplitError("Unknown person in this payment.")
                amount = validate_payment(net, from_person, to_person, amount)
                recorded = SettlementPayment.objects.create(
                    trip=trip, from_person=from_person, to_person=to_person, amount=amount,
                )
            notif.payment_recorded(recorded, actor=request.user)
            messages.success(request, f"Recorded: {from_person} paid ₹{amount} to {to_person}.")
        except SplitError as exc:
            messages.error(request, str(exc))
    return redirect("settlement", trip_id=trip.id)


@login_required
def unmark_settlement_paid(request, trip_id, payment_id):
    """Undo a recorded payment — puts the debt back."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_edit(trip, request.user):
        raise PermissionDenied("You don't have edit access to this trip.")
    payment = get_object_or_404(SettlementPayment, id=payment_id, trip=trip)
    if request.method == "POST":
        payment.delete()
        notif.payment_reverted(payment, actor=request.user)
    return redirect("settlement", trip_id=trip.id)


# ── Export PDF ────────────────────────────────────────────────────────────────

@login_required
def export_expenses_pdf(request, trip_id):
    from weasyprint import HTML
    from django.template.loader import render_to_string

    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")
    expenses = Expense.objects.filter(trip=trip).order_by('-expense_date', '-created_at')

    total_expenses   = sum(Decimal(e.amount) for e in expenses)
    remaining_budget = trip.budget - total_expenses if trip.budget else None
    participants     = trip.get_participants()
    cost_per_person  = total_expenses / len(participants) if participants else None

    cat_totals = defaultdict(float)
    for e in expenses:
        cat_totals[e.category] += float(e.amount)

    html_string = render_to_string('trip/export_pdf.html', {
        'trip':             trip,
        'expenses':         expenses,
        'total_expenses':   total_expenses,
        'remaining_budget': remaining_budget,
        'participants':     participants,
        'cost_per_person':  cost_per_person,
        'cat_totals':       dict(cat_totals),
        'total':            float(total_expenses),
    })

    pdf_file = BytesIO()
    HTML(string=html_string, base_url=request.build_absolute_uri()).write_pdf(pdf_file)
    pdf_file.seek(0)

    filename = f"{trip.name.replace(' ', '_')}_expenses.pdf"
    response = HttpResponse(pdf_file, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
## ─────────────────────────────────────────────────────────────────
## ADD THIS ENTIRE BLOCK AT THE VERY BOTTOM OF  trip/views.py
## ─────────────────────────────────────────────────────────────────

import calendar as cal_module
from django.db.models import Sum, Count, Max, Min, Avg, F
from django.db.models.functions import TruncDate


def _heatmap_build(trip, year, month):
    """
    Returns a plain dict with everything the analytics page needs.
    All DB work is done here with ORM aggregation — no Python loops over expenses.
    """
    IST = dt_timezone(timedelta(hours=5, minutes=30))
    all_exp = Expense.objects.filter(trip=trip)

    # ── Available years for the dropdown ───────────────────────────────────
    year_vals = sorted({d.year for d in all_exp.dates('expense_date', 'year')})
    if not year_vals:
        year_vals = [date.today().year]

    # ── Daily totals for the chosen month ──────────────────────────────────
    month_exp = all_exp.filter(expense_date__year=year, expense_date__month=month)

    daily_qs = (
        month_exp
        .annotate(day=F('expense_date'))
        .values('day')
        .annotate(total=Sum('amount'), count=Count('id'))
        .order_by('day')
    )
    daily_map = {str(r['day']): {'total': float(r['total']), 'count': r['count']}
                 for r in daily_qs}

    # Category breakdown per day (for tooltip)
    cat_qs = (
        month_exp
        .annotate(day=F('expense_date'))
        .values('day', 'category')
        .annotate(cat_total=Sum('amount'))
    )
    cat_by_day = defaultdict(dict)
    for r in cat_qs:
        cat_by_day[str(r['day'])][r['category']] = float(r['cat_total'])

    # ── Build calendar grid (Mon–Sun) ───────────────────────────────────────
    mycal    = cal_module.Calendar(firstweekday=0)
    weeks    = mycal.monthdatescalendar(year, month)
    cal_days = []
    for week in weeks:
        for d in week:
            ds   = str(d)
            data = daily_map.get(ds, {})
            cal_days.append({
                'date':       ds,
                'day_num':    d.day,
                'in_month':   d.month == month,
                'total':      data.get('total', 0.0),
                'count':      data.get('count', 0),
                'weekday':    d.strftime('%a'),
                'categories': cat_by_day.get(ds, {}),
            })

    # ── All-time stats ──────────────────────────────────────────────────────
    all_daily_qs = (
        all_exp
        .annotate(day=F('expense_date'))
        .values('day')
        .annotate(total=Sum('amount'), cnt=Count('id'))
        .order_by('day')
    )
    all_daily = list(all_daily_qs)
    spend_rows = [r for r in all_daily if float(r['total']) > 0]
    totals     = [float(r['total']) for r in spend_rows]

    highest = max(spend_rows, key=lambda x: x['total'], default=None)
    lowest  = min(spend_rows, key=lambda x: x['total'], default=None)
    avg_day = round(sum(totals) / len(totals), 2) if totals else 0

    # No-spend streak
    streak = best_streak = 0
    for r in all_daily:
        if float(r['total']) == 0:
            streak += 1
            best_streak = max(best_streak, streak)
        else:
            streak = 0

    top_cat = (
        all_exp.values('category')
               .annotate(s=Sum('amount'))
               .order_by('-s')
               .first()
    )
    largest_exp = all_exp.order_by('-amount').first()
    avg_val     = float(all_exp.aggregate(a=Avg('amount'))['a'] or 0)

    # Most expensive week
    week_map = defaultdict(float)
    for r in all_daily:
        wk = r['day'].strftime('%Y-W%W')
        week_map[wk] += float(r['total'])
    top_week = max(week_map.items(), key=lambda x: x[1], default=('—', 0))

    total_spent = float(all_exp.aggregate(s=Sum('amount'))['s'] or 0)

    stats = {
        'highest_day':      {'date': highest['day'].strftime('%d/%m/%Y') if highest else '—', 'total': float(highest['total'])  if highest else 0},
        'lowest_day':       {'date': lowest['day'].strftime('%d/%m/%Y')  if lowest  else '—', 'total': float(lowest['total'])   if lowest  else 0},
        'avg_daily':        avg_day,
        'expense_days':     len(spend_rows),
        'no_spend_days':    len(all_daily) - len(spend_rows),
        'best_streak':      best_streak,
        'top_week':         top_week[0],
        'top_week_amt':     round(top_week[1], 2),
        'top_cat':          top_cat['category']  if top_cat else '—',
        'top_cat_amt':      float(top_cat['s'])  if top_cat else 0,
        'largest_title':    largest_exp.title    if largest_exp else '—',
        'largest_amt':      float(largest_exp.amount) if largest_exp else 0,
        'avg_expense':      round(avg_val, 2),
        'total_spent':      total_spent,
    }

    # ── Smart insights ──────────────────────────────────────────────────────
    insights = []
    weekend = sum(float(r['total']) for r in all_daily if r['day'].weekday() >= 5)
    weekday = sum(float(r['total']) for r in all_daily if r['day'].weekday() <  5)
    if weekend > weekday:
        insights.append("📅 You spend more on weekends than weekdays.")
    elif weekday > weekend:
        insights.append("📅 You spend more on weekdays than weekends.")
    if top_cat:
        pct = round(float(top_cat['s']) / total_spent * 100, 1) if total_spent else 0
        insights.append(f"🏷️ {top_cat['category']} is your top category — {pct}% of total spend.")
    if highest:
        insights.append(f"🔥 Highest day: {highest['day'].strftime('%d/%m/%Y')} with ₹{float(highest['total']):.0f}.")
    above = sum(1 for t in totals if t > avg_day)
    if above:
        insights.append(f"📈 You spent above your daily average on {above} day{'s' if above != 1 else ''}.")
    if best_streak >= 2:
        insights.append(f"✅ Best no-spend streak: {best_streak} consecutive days!")
    bud = float(trip.budget) if trip.budget else 0
    if bud > 0:
        rem = bud - total_spent
        if rem >= 0:
            insights.append(f"💚 ₹{rem:.0f} remaining from your ₹{bud:.0f} budget.")
        else:
            insights.append(f"⚠️ Over budget by ₹{abs(rem):.0f}.")

    # ── Expense list per day for modal (this month only) ───────────────────
    exp_by_day = defaultdict(list)
    for e in (month_exp.order_by('expense_date', 'created_at')
                       .values('id','title','amount','category',
                               'payment_mode','paid_by','description','created_at',
                               'expense_date')):
        # The day comes from expense_date; the clock time is when it was logged (IST).
        ist_dt = e['created_at'].astimezone(IST)
        key    = e['expense_date'].strftime('%Y-%m-%d')
        exp_by_day[key].append({
            'id':           e['id'],
            'title':        e['title'],
            'amount':       float(e['amount']),
            'category':     e['category'],
            'payment_mode': e['payment_mode'],
            'paid_by':      e['paid_by'],
            'description':  e['description'] or '',
            'time':         ist_dt.strftime('%I:%M %p'),
        })

    # ── Category totals for pie chart (this month) ──────────────────────────
    pie_cats = (
        month_exp.values('category')
                 .annotate(s=Sum('amount'))
                 .order_by('-s')
    )
    pie_labels  = [r['category'] for r in pie_cats]
    pie_amounts = [float(r['s']) for r in pie_cats]

    # ── Payment mode totals (all-time, for Payment Mode chart) ─────────────
    pay_qs = (
        all_exp.values('payment_mode')
               .annotate(s=Sum('amount'))
               .order_by('-s')
    )
    payment_mode_totals = {r['payment_mode']: float(r['s']) for r in pay_qs}

    # ── Member contribution totals (all-time, for Member Contribution chart) ─
    mem_qs = (
        all_exp.exclude(paid_by='')
               .values('paid_by')
               .annotate(s=Sum('amount'))
               .order_by('-s')
    )
    member_totals = {r['paid_by']: float(r['s']) for r in mem_qs}

    # ── Month navigation ────────────────────────────────────────────────────
    prev_m = month - 1 if month > 1 else 12
    prev_y = year  if month > 1 else year - 1
    next_m = month + 1 if month < 12 else 1
    next_y = year  if month < 12 else year + 1

    return {
        'cal_days':    cal_days,
        'stats':       stats,
        'insights':    insights,
        'years':       sorted(year_vals),
        'year':        year,
        'month':       month,
        'month_name':  cal_module.month_name[month],
        'prev_month':  prev_m, 'prev_year': prev_y,
        'next_month':  next_m, 'next_year': next_y,
        'exp_by_day':  dict(exp_by_day),
        'pie_labels':  pie_labels,
        'pie_amounts': pie_amounts,
        'trip_budget': float(trip.budget) if trip.budget else 0,
        'payment_mode_totals': payment_mode_totals,
        'member_totals':       member_totals,
        'member_birthdays':    trip.get_member_birthdays(),
    }


@login_required
def spending_heatmap(request, trip_id):
    """Full analytics page."""
    import json as _json
    trip  = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")
    today = date.today()
    year  = int(request.GET.get('year',  trip.start_date.year))
    month = int(request.GET.get('month', trip.start_date.month))
    ctx   = _heatmap_build(trip, year, month)
    ctx['trip'] = trip

    # ── Upcoming Trips — this user's other trips that haven't started yet ──
    # Only shown to the trip's owner, so collaborators never see a list of
    # the owner's other (unrelated) trips.
    if trip.created_by_id == request.user.id:
        upcoming_trips_qs = (
            Trip.objects.filter(created_by=trip.created_by, start_date__gte=today)
                        .exclude(id=trip.id)
                        .order_by('start_date')[:5]
        )
    else:
        upcoming_trips_qs = Trip.objects.none()
    upcoming_trips = [
        {
            'id':          t.id,
            'name':        t.name,
            'destination': t.destination,
            'start_date':  str(t.start_date),
            'end_date':    str(t.end_date),
            'days_away':   (t.start_date - today).days,
        }
        for t in upcoming_trips_qs
    ]
    ctx['upcoming_trips'] = upcoming_trips

    # ✅ Pre-serialize all JS data to safe JSON strings (avoids the classic
    #    Django-list-renders-with-single-quotes bug that breaks JSON.parse)
    ctx['cal_days_json']        = _json.dumps(ctx['cal_days'])
    ctx['exp_by_day_json']      = _json.dumps(ctx['exp_by_day'])
    ctx['pie_labels_json']      = _json.dumps(ctx['pie_labels'])
    ctx['pie_amounts_json']     = _json.dumps(ctx['pie_amounts'])
    ctx['participants_json']    = _json.dumps(trip.get_participants())
    ctx['payment_totals_json']  = _json.dumps(ctx['payment_mode_totals'])
    ctx['member_totals_json']   = _json.dumps(ctx['member_totals'])
    ctx['member_bdays_json']    = _json.dumps(ctx['member_birthdays'])
    ctx['upcoming_trips_json']  = _json.dumps(upcoming_trips)
    return render(request, 'trip/spending_heatmap.html', ctx)
@login_required
def heatmap_ajax(request, trip_id):
    """AJAX — returns JSON for month navigation without page reload."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        return JsonResponse({"error": "You don't have access to this trip."}, status=403)
    today = date.today()
    year  = int(request.GET.get('year',  today.year))
    month = int(request.GET.get('month', today.month))
    data  = _heatmap_build(trip, year, month)
    return JsonResponse(data)


# ── Activity Feed (Timeline) ──────────────────────────────────────────────────

@login_required
def activity_feed(request, trip_id):
    """Returns paginated activity feed JSON for a trip."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        return JsonResponse({"error": "No access."}, status=403)

    IST = dt_timezone(timedelta(hours=5, minutes=30))

    # Build activity items from expenses, splits, and settlements
    activities = []

    # Expenses
    for exp in Expense.objects.filter(trip=trip).order_by('-created_at')[:60]:
        ist_dt = exp.created_at.astimezone(IST)
        cat_icons = {
            "Accommodation": "🏨", "Transport": "🚗", "Food & Dining": "🍽️",
            "Drinks": "🍻", "Shopping & Souvenirs": "🛍️", "Emergency / Medical": "🏥",
            "Activities & Entertainment": "🎭", "Tips & Service Charges": "💁",
        }
        icon = cat_icons.get(exp.category, "💰")
        activities.append({
            "type":    "expense",
            "icon":    icon,
            "title":   exp.title,
            "meta":    f"{exp.paid_by} paid ₹{exp.amount}",
            "sub":     exp.category,
            "time_ts": exp.created_at.timestamp(),
            "time":    ist_dt.strftime("%d/%m/%Y, %I:%M %p"),
            "amount":  float(exp.amount),
            "color":   "expense",
        })

    # Split bills
    for split in SplitBill.objects.filter(trip=trip).order_by('-created_at')[:20]:
        ist_dt = split.created_at.astimezone(IST)
        activities.append({
            "type":    "split",
            "icon":    "🔀",
            "title":   f"Split: {split.title}",
            "meta":    f"{split.paid_by} split ₹{split.total_amount} ({split.split_type})",
            "sub":     f"{split.entries.count()} people",
            "time_ts": split.created_at.timestamp(),
            "time":    ist_dt.strftime("%d/%m/%Y, %I:%M %p"),
            "amount":  float(split.total_amount),
            "color":   "split",
        })

    # Settlements
    for pay in SettlementPayment.objects.filter(trip=trip, status='confirmed').order_by('-created_at')[:20]:
        ist_dt = pay.created_at.astimezone(IST)
        activities.append({
            "type":    "settlement",
            "icon":    "✅",
            "title":   "Settlement Paid",
            "meta":    f"{pay.from_person} → {pay.to_person}: ₹{pay.amount}",
            "sub":     "Marked as paid",
            "time_ts": pay.created_at.timestamp(),
            "time":    ist_dt.strftime("%d/%m/%Y, %I:%M %p"),
            "amount":  float(pay.amount),
            "color":   "settlement",
        })

    # Sort all by timestamp desc
    activities.sort(key=lambda x: x["time_ts"], reverse=True)
    # Remove timestamp (not needed on client)
    for a in activities:
        del a["time_ts"]

    return JsonResponse({"activities": activities[:50]})

def loading_view(request):
    next_url    = request.GET.get('next', '/')
    redirect_ms = int(request.GET.get('ms', 800))
    return render(request, 'trip/loading.html', {
        'next_url': next_url, 'redirect_ms': redirect_ms,
    })

def offline_view(request):
    return render(request, 'offline.html')

def custom_404(request, exception=None):
    return render(request, '404.html', status=404)


def custom_403(request, exception=None):
    return render(request, '403.html', status=403)


# ── Shared Trip Checklist ─────────────────────────────────────────────────────
#
# The trip owner writes one checklist for the whole trip (ChecklistItem). Every
# person on the trip - owner, collaborators and linked travellers - sees the same
# list and confirms each item for themselves (ChecklistConfirmation).

CHECKLIST_MAX_ITEMS = 60
CHECKLIST_CATEGORIES = dict(ChecklistItem.CATEGORY_CHOICES)

# One-tap ideas the owner can add. Nothing is added automatically.
CHECKLIST_SUGGESTIONS = [
    ("ID / Aadhaar / Passport ready", "docs"),
    ("Hotel / stay booked", "booking"),
    ("Transport tickets booked", "booking"),
    ("Emergency contacts saved", "other"),
    ("Cash withdrawn", "money"),
    ("Chargers & power bank packed", "packing"),
    ("Downloaded offline maps", "other"),
    ("Medicines packed", "packing"),
    ("Travel insurance checked", "docs"),
    ("UPI / cards working", "money"),
]


def _auto_checks(trip):
    """The four \"smart\" checks that are worked out from the trip itself."""
    return [
        {"label": "Budget set",           "done": bool(trip.budget and trip.budget > 0)},
        {"label": "Participants added",   "done": bool(trip.get_participants())},
        {"label": "Trip dates set",       "done": True},
        {"label": "First expense logged", "done": trip.expenses.exists()},
    ]


def _checklist_progress(trip, user):
    """(total, done) for one person: the smart checks + the shared items they confirmed."""
    auto = _auto_checks(trip)
    item_ids = list(trip.checklist_items.values_list("id", flat=True))
    mine = ChecklistConfirmation.objects.filter(item_id__in=item_ids, user=user).count()
    return len(auto) + len(item_ids), sum(1 for a in auto if a["done"]) + mine


def _initials(name):
    parts = [p for p in re.split(r"\s+", (name or "").strip()) if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def _checklist_people(trip):
    """[(user, label)] - owner first, then everyone else with access, by name."""
    from notifications.services import trip_audience, display_name
    linked = {m.user_id: m.name for m in trip.members.exclude(user__isnull=True)}
    people = []
    for u in trip_audience(trip):
        people.append((u, linked.get(u.id) or display_name(u)))
    people.sort(key=lambda p: (p[0].id != trip.created_by_id, p[1].casefold()))
    return people


def _checklist_state(trip, user):
    people = _checklist_people(trip)
    people_ids = [u.id for u, _ in people]
    items = list(trip.checklist_items.all())
    done_by = defaultdict(set)
    for item_id, uid in ChecklistConfirmation.objects.filter(
            item__in=items, user_id__in=people_ids).values_list("item_id", "user_id"):
        done_by[item_id].add(uid)

    total_items = len(items)
    person_rows = []
    for u, label in people:
        done = sum(1 for it in items if u.id in done_by[it.id])
        person_rows.append({
            "id": u.id, "name": label, "initials": _initials(label),
            "is_me": u.id == user.id, "is_owner": u.id == trip.created_by_id,
            "done": done, "total": total_items,
        })
    names = {r["id"]: r for r in person_rows}

    item_rows = []
    for it in items:
        who = done_by[it.id]
        item_rows.append({
            "id": it.id, "title": it.title, "note": it.note,
            "category": it.category, "category_label": CHECKLIST_CATEGORIES.get(it.category, "Other"),
            "mine": user.id in who,
            "count": len(who), "people_total": len(people),
            "confirmed": [names[i]["id"] for i in people_ids if i in who],
            "pending": [i for i in people_ids if i not in who],
        })

    auto = _auto_checks(trip)
    my_done = sum(1 for r in item_rows if r["mine"]) + sum(1 for a in auto if a["done"])
    my_total = total_items + len(auto)
    team_done = sum(r["count"] for r in item_rows)
    team_total = total_items * len(people)
    is_person = user.id in names
    can_manage = is_trip_owner(trip, user)
    return {
        "trip": {"id": trip.id, "name": trip.name, "destination": trip.destination},
        "items": item_rows,
        "people": person_rows,
        "auto": auto,
        "me": {"done": my_done, "total": my_total,
               "percent": int(my_done * 100 / my_total) if my_total else 0},
        "team": {"done": team_done, "total": team_total,
                 "percent": int(team_done * 100 / team_total) if team_total else 0},
        "can_manage": can_manage,
        "can_confirm": is_person,
        "categories": [{"key": k, "label": v} for k, v in ChecklistItem.CATEGORY_CHOICES],
        "suggestions": [{"title": t, "category": c} for t, c in CHECKLIST_SUGGESTIONS] if can_manage else [],
    }


def _checklist_body(request):
    try:
        data = json.loads(request.body or b"{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _checklist_trip(request, trip_id, manage=False):
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied
    if manage and not is_trip_owner(trip, request.user):
        raise PermissionDenied("Only the trip creator can change the checklist.")
    return trip


def _clean_item_fields(data):
    """(title, note, category, error)"""
    title = re.sub(r"\s+", " ", str(data.get("title") or "")).strip()
    note = re.sub(r"\s+", " ", str(data.get("note") or "")).strip()
    category = str(data.get("category") or "other")
    if not title:
        return None, None, None, "Type what needs to be done."
    if len(title) > 120:
        return None, None, None, "Keep the title under 120 characters."
    if len(note) > 200:
        return None, None, None, "Keep the note under 200 characters."
    if category not in CHECKLIST_CATEGORIES:
        category = "other"
    return title, note, category, None


@login_required
def trip_checklist(request, trip_id):
    trip = _checklist_trip(request, trip_id)
    return render(request, "trip/checklist.html", {
        "trip": trip,
        "state": _checklist_state(trip, request.user),
    })


@login_required
def checklist_state(request, trip_id):
    trip = _checklist_trip(request, trip_id)
    return JsonResponse(_checklist_state(trip, request.user))


@login_required
def checklist_item_add(request, trip_id):
    if request.method != "POST":
        return JsonResponse({"error": "POST only"}, status=405)
    trip = _checklist_trip(request, trip_id, manage=True)
    title, note, category, error = _clean_item_fields(_checklist_body(request))
    if error:
        return JsonResponse({"error": error}, status=400)
    with transaction.atomic():
        existing = list(trip.checklist_items.values_list("title", flat=True))
        if len(existing) >= CHECKLIST_MAX_ITEMS:
            return JsonResponse({"error": f"A checklist can hold {CHECKLIST_MAX_ITEMS} items."}, status=400)
        if title.casefold() in {t.casefold() for t in existing}:
            return JsonResponse({"error": "That item is already on the list."}, status=400)
        last = trip.checklist_items.order_by("-position").values_list("position", flat=True).first()
        ChecklistItem.objects.create(
            trip=trip, title=title, note=note, category=category,
            position=(last + 1) if last is not None else 0, created_by=request.user,
        )
    notif.checklist_item_added(trip, title, actor=request.user)
    return JsonResponse(_checklist_state(trip, request.user))


@login_required
def checklist_item_edit(request, trip_id, item_id):
    if request.method != "POST":
        return JsonResponse({"error": "POST only"}, status=405)
    trip = _checklist_trip(request, trip_id, manage=True)
    item = get_object_or_404(ChecklistItem, id=item_id, trip=trip)
    title, note, category, error = _clean_item_fields(_checklist_body(request))
    if error:
        return JsonResponse({"error": error}, status=400)
    clash = trip.checklist_items.exclude(id=item.id).filter(title__iexact=title).exists()
    if clash:
        return JsonResponse({"error": "That item is already on the list."}, status=400)
    item.title, item.note, item.category = title, note, category
    item.save(update_fields=["title", "note", "category"])
    return JsonResponse(_checklist_state(trip, request.user))


@login_required
def checklist_item_delete(request, trip_id, item_id):
    if request.method != "POST":
        return JsonResponse({"error": "POST only"}, status=405)
    trip = _checklist_trip(request, trip_id, manage=True)
    get_object_or_404(ChecklistItem, id=item_id, trip=trip).delete()
    return JsonResponse(_checklist_state(trip, request.user))


@login_required
def checklist_item_confirm(request, trip_id, item_id):
    """Set (or clear) the signed-in person's own confirmation. Body: {\"done\": true|false}."""
    if request.method != "POST":
        return JsonResponse({"error": "POST only"}, status=405)
    trip = _checklist_trip(request, trip_id)
    item = get_object_or_404(ChecklistItem, id=item_id, trip=trip)
    if request.user.id not in {u.id for u, _ in _checklist_people(trip)}:
        return JsonResponse({"error": "Only people on this trip can confirm items."}, status=403)
    data = _checklist_body(request)
    done = bool(data["done"]) if "done" in data else \
        not item.confirmations.filter(user=request.user).exists()
    if done:
        ChecklistConfirmation.objects.get_or_create(item=item, user=request.user)
    else:
        item.confirmations.filter(user=request.user).delete()
    return JsonResponse(_checklist_state(trip, request.user))


@login_required
def checklist_nav(request):
    """Feeds the checklist button in the top bar: the trips the person can open,
    with how many items are still waiting on them. Trips that are still on or
    coming up come first."""
    today = timezone.localdate()
    trips = list(visible_trips_for(request.user).order_by("-start_date")[:40])
    rows = []
    for t in trips:
        total = t.checklist_items.count()
        mine = ChecklistConfirmation.objects.filter(
            item__trip=t, user=request.user).count() if total else 0
        active = t.end_date >= today
        rows.append({
            "id": t.id, "name": t.name, "destination": t.destination,
            "url": reverse("trip_checklist", args=[t.id]),
            "total": total, "pending": max(total - mine, 0), "active": active,
            # on/upcoming trips first (soonest first), then past trips (latest first)
            "_sort": (0, t.start_date.toordinal()) if active else (1, -t.start_date.toordinal()),
        })
    rows.sort(key=lambda r: (r["_sort"][0], r["_sort"][1]))
    for r in rows:
        r.pop("_sort")
    return JsonResponse({
        "trips": rows[:12],
        "pending_total": sum(r["pending"] for r in rows if r["active"]),
    })


# ── Feature 12: Location Map View ─────────────────────────────────────────────

@login_required
def expense_map(request, trip_id):
    """Show all location-tagged expenses for a trip on an interactive map."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")

    expenses_with_location = trip.expenses.filter(
        latitude__isnull=False,
        longitude__isnull=False
    ).order_by('-created_at')

    # Serialize for the template / JS
    expense_data = []
    for exp in expenses_with_location:
        expense_data.append({
            'id':            exp.id,
            'title':         exp.title,
            'amount':        float(exp.amount),
            'category':      exp.category,
            'paid_by':       exp.paid_by,
            'location_name': exp.location_name or '',
            'lat':           float(exp.latitude),
            'lng':           float(exp.longitude),
        })

    return render(request, 'trip/expense_map.html', {
        'trip':         trip,
        'expense_json': json.dumps(expense_data),
        'can_edit':     user_can_edit(trip, request.user),
        'total_tagged': expenses_with_location.count(),
        'total_expenses': trip.expenses.count(),
    })


# ── Feature 13: Weather History ────────────────────────────────────────────────

@login_required
def weather_history(request, trip_id):
    """Display (and optionally fetch) weather history for a completed trip."""
    trip = get_object_or_404(Trip, id=trip_id)
    if not user_can_view(trip, request.user):
        raise PermissionDenied("You don't have access to this trip.")

    # Only makes sense for completed trips, but we allow viewing for ongoing too.
    weather_data = trip.weather_history or []

    # If owner hits "Fetch Weather" (POST), pull from Open-Meteo
    fetch_error   = None
    partial_data  = False
    if request.method == 'POST' and user_can_edit(trip, request.user):
        fetched = _fetch_open_meteo_weather(trip)
        if fetched is not None:
            trip.weather_history = fetched
            trip.save(update_fields=['weather_history'])
            weather_data = fetched
            # Warn if we returned fewer days than the trip duration
            trip_days = (trip.end_date - trip.start_date).days + 1
            if len(fetched) < trip_days:
                partial_data = True
        else:
            archive_cutoff = date.today() - timedelta(days=5)
            if trip.start_date > archive_cutoff:
                fetch_error = (
                    f"Weather data for \"{trip.destination}\" is not yet available — "
                    "the archive has a ~5-day lag. Come back after "
                    f"{archive_cutoff.strftime('%d/%m/%Y')} to fetch the full data."
                )
            else:
                fetch_error = (
                    f"Could not locate \"{trip.destination}\" on the map. "
                    "Try editing the trip and using a more specific place name "
                    "(e.g. \"Chennai\" instead of \"Tamil Nadu\", or \"Manali, Himachal Pradesh\")."
                )

    return render(request, 'trip/weather_history.html', {
        'trip':         trip,
        'weather_data': weather_data,
        'can_edit':     user_can_edit(trip, request.user),
        'weather_json': json.dumps(weather_data),
        'fetch_error':  fetch_error,
        'partial_data': partial_data,
    })


def _geocode_destination(destination):
    """
    Geocode a destination string to (lat, lon) using Nominatim (OpenStreetMap).
    Nominatim handles city names, state names, regions, and country names — far
    more robust than Open-Meteo's own geocoding endpoint which is city-only.

    Tries multiple query variations so that broad names like "Tamil Nadu" or
    "Rajasthan" work just as well as "Chennai" or "Jaipur".

    Returns (lat, lon) floats or raises ValueError if nothing matches.
    """
    import urllib.request
    import urllib.parse

    # Build a list of queries to try in order, from most specific to broadest.
    queries = [destination]
    # If destination has no comma (i.e. not already "City, Country"), also try
    # appending ", India" as a hint — most trips in this app are Indian.
    if ',' not in destination:
        queries.append(destination + ', India')
    # If it looks like "City - State" or "City / Region", try just the first part.
    for sep in (' - ', ' / ', ' | '):
        if sep in destination:
            queries.append(destination.split(sep)[0].strip())
            break

    headers = {
        'User-Agent': 'TripBudgetMonitor/1.0 (trip expense tracker)',
        'Accept-Language': 'en',
    }

    for query in queries:
        url = (
            'https://nominatim.openstreetmap.org/search?'
            + urllib.parse.urlencode({
                'q':              query,
                'format':         'json',
                'limit':          1,
                'addressdetails': 0,
            })
        )
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                results = json.loads(r.read())
            if results:
                return float(results[0]['lat']), float(results[0]['lon'])
        except Exception:
            continue  # try next variation

    raise ValueError(f"Could not geocode destination: {destination!r}")


def _fetch_open_meteo_weather(trip):
    """
    Geocode the trip destination via Nominatim then pull historical daily weather
    from the Open-Meteo archive API. Returns a list of daily dicts or None on
    failure.

    Robustness notes:
    - Nominatim handles city names, state names ('Tamil Nadu'), regions, countries.
    - The archive API has a ~5-day data lag; end_date is clamped automatically so
      recent/ongoing trips return partial data instead of an empty result.
    - Both 'weather_code' and the legacy 'weathercode' field names are supported.
    """
    import urllib.request
    import urllib.parse
    import logging
    logger = logging.getLogger(__name__)

    destination = trip.destination.strip()
    start_dt    = trip.start_date
    end_dt      = trip.end_date

    # ── Clamp end_date to archive availability window (~5-day lag) ──────────
    archive_cutoff = date.today() - timedelta(days=5)
    if end_dt > archive_cutoff:
        end_dt = archive_cutoff

    if start_dt > archive_cutoff:
        logger.warning(
            "Weather fetch skipped for trip %s: start_date %s is within the "
            "5-day archive lag window.", trip.id, start_dt
        )
        return None

    start = start_dt.isoformat()
    end   = end_dt.isoformat()

    # ── 1. Geocode destination via Nominatim (OpenStreetMap) ─────────────────
    try:
        lat, lon = _geocode_destination(destination)
        logger.info("Geocoded '%s' → lat=%.4f lon=%.4f", destination, lat, lon)
    except ValueError as exc:
        logger.warning("Geocoding failed for trip %s: %s", trip.id, exc)
        return None
    except Exception as exc:
        logger.exception("Unexpected geocoding error for trip %s: %s", trip.id, exc)
        return None

    # ── 2. Fetch historical daily weather from Open-Meteo archive ────────────
    wx_url = (
        "https://archive-api.open-meteo.com/v1/archive?"
        + urllib.parse.urlencode({
            'latitude':   lat,
            'longitude':  lon,
            'start_date': start,
            'end_date':   end,
            # Request both field name variants; the API returns whichever it uses.
            'daily':      'weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,windspeed_10m_max',
            'timezone':   'auto',
            'format':     'json',
        })
    )
    headers = {'User-Agent': 'TripBudgetMonitor/1.0'}
    req = urllib.request.Request(wx_url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            wx = json.loads(r.read())
        daily = wx.get('daily', {})
        dates    = daily.get('time', [])
        # Support both the current 'weather_code' and the legacy 'weathercode' field.
        codes    = daily.get('weather_code', daily.get('weathercode', []))
        temp_max = daily.get('temperature_2m_max', [])
        temp_min = daily.get('temperature_2m_min', [])
        precip   = daily.get('precipitation_sum', [])
        wind     = daily.get('windspeed_10m_max', [])

        records = []
        for i, d in enumerate(dates):
            code = codes[i] if i < len(codes) else 0
            records.append({
                'date':     d,
                'code':     code,
                'label':    _wmo_label(code),
                'icon':     _wmo_icon(code),
                'temp_max': temp_max[i] if i < len(temp_max) else None,
                'temp_min': temp_min[i] if i < len(temp_min) else None,
                'precip':   precip[i]   if i < len(precip)   else None,
                'wind':     wind[i]     if i < len(wind)      else None,
            })
        if not records:
            logger.warning(
                "Open-Meteo returned no daily records for trip %s "
                "(lat=%.4f lon=%.4f start=%s end=%s). "
                "The date range may be outside the archive window.",
                trip.id, lat, lon, start, end
            )
            return None
        return records
    except Exception as exc:
        logger.exception("Open-Meteo archive fetch failed for trip %s: %s", trip.id, exc)
        return None


def _wmo_label(code):
    """Human-readable label for WMO weather interpretation codes."""
    mapping = {
        0: 'Clear sky', 1: 'Mainly clear', 2: 'Partly cloudy', 3: 'Overcast',
        45: 'Fog', 48: 'Icy fog',
        51: 'Light drizzle', 53: 'Moderate drizzle', 55: 'Dense drizzle',
        61: 'Slight rain', 63: 'Moderate rain', 65: 'Heavy rain',
        71: 'Slight snow', 73: 'Moderate snow', 75: 'Heavy snow',
        77: 'Snow grains',
        80: 'Slight showers', 81: 'Moderate showers', 82: 'Violent showers',
        85: 'Slight snow showers', 86: 'Heavy snow showers',
        95: 'Thunderstorm', 96: 'Thunderstorm w/ hail', 99: 'Thunderstorm w/ heavy hail',
    }
    return mapping.get(code, f'Code {code}')


def _wmo_icon(code):
    """Emoji icon for WMO code."""
    if code == 0:   return '☀️'
    if code in (1, 2): return '🌤️'
    if code == 3:   return '☁️'
    if code in (45, 48): return '🌫️'
    if code in range(51, 56): return '🌦️'
    if code in range(61, 66): return '🌧️'
    if code in range(71, 78): return '❄️'
    if code in range(80, 83): return '🌩️'
    if code in range(85, 87): return '🌨️'
    if code >= 95:  return '⛈️'
    return '🌡️'

