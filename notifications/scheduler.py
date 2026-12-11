"""
Time-based notifications. Run `python manage.py send_trip_reminders` (or call
/notifications/cron/run/) every 30-60 minutes. It is safe to run as often as you
like: every message has a dedupe_key, so nobody gets the same one twice.

Times are in settings.TIME_ZONE (Asia/Kolkata):
    08:00  countdown, day-of-trip brief, last day, birthdays, checklist, "trip is over"
    20:00  evening summary of the day's spending, budget pace
    21:00  "nothing logged today" nudge
    any    recurring expenses due, unpaid dues, unconfirmed payments, expiring invites
"""
import calendar
import logging
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from trip.budget_service import budget_overview
from trip.models import Expense, SettlementPayment, SplitBill, Trip, TripInvite
from trip.settlement_utils import compute_balances

from .services import inr, notify, prune_old, synchronous_push, trip_audience, user_for_person
from django.urls import reverse

log = logging.getLogger(__name__)

MORNING_HOUR, EVENING_HOUR, NUDGE_HOUR = 8, 20, 21
DUE_BUCKETS = (1, 3, 7, 14, 30)           # days after the trip ended
PENDING_BUCKETS = (1, 2, 4)               # days a "I've paid" claim waited unconfirmed


def _url(name, trip):
    return reverse(name, args=[trip.id])


def _count(results):
    return sum(len(r) for r in results if r)


def run(now=None):
    """Run every job once. Returns {job_name: notifications_created}."""
    now = now or timezone.now()
    local = timezone.localtime(now)
    today, hour = local.date(), local.hour
    out = {}
    with synchronous_push():
        for job in (_countdown, _day_brief, _trip_ended, _birthdays, _checklists,
                    _evening_summary, _no_expense_nudge, _budget_pace,
                    _recurring_due, _unpaid_dues, _pending_claims, _expiring_invites):
            try:
                out[job.__name__.lstrip("_")] = job(today, hour, now)
            except Exception:
                log.exception("reminder job %s failed", job.__name__)
                out[job.__name__.lstrip("_")] = "error"
        out["pruned"] = prune_old(now)
    return out


# ── Morning jobs ──────────────────────────────────────────────────────────────

def _countdown(today, hour, now):
    if hour < MORNING_HOUR:
        return 0
    n = 0
    for trip in Trip.objects.filter(start_date__in=[today + timedelta(days=3), today + timedelta(days=1)]):
        days = (trip.start_date - today).days
        when = "tomorrow" if days == 1 else f"in {days} days"
        n += _count([notify(trip_audience(trip), "trip_starting", f"{trip.name} starts {when} ✈️",
                            f"{trip.destination} · budget {inr(trip.budget) if trip.budget else 'not set'}. "
                            f"Check your trip checklist.",
                            trip=trip, url=_url("trip_checklist", trip),
                            dedupe_key=f"starting:{trip.id}:{days}")])
    return n


def _day_brief(today, hour, now):
    """Good-morning message on every day of the trip; the last day says so."""
    if hour < MORNING_HOUR:
        return 0
    n = 0
    for trip in Trip.objects.filter(start_date__lte=today, end_date__gte=today):
        day_no = (today - trip.start_date).days + 1
        total = (trip.end_date - trip.start_date).days + 1
        plan = budget_overview(trip, today=today)["plan"]
        spend = ""
        if plan.get("status") in ("ok", "over_today") and plan.get("per_day") is not None:
            spend = f"Safe to spend today: {inr(plan['safe_today'])}"
            if plan.get("overall_remaining") is not None:
                spend += f" · {inr(plan['overall_remaining'])} of the budget left"
            spend += ". "
        elif plan.get("status") == "used_up":
            spend = "The budget is used up — spend carefully. "
        if today == trip.end_date and total > 1:
            n += _count([notify(trip_audience(trip), "trip_ending", f"Last day of {trip.name} 🏁",
                                f"{spend}Add any missing expenses, then settle up.",
                                trip=trip, url=_url("settlement", trip),
                                dedupe_key=f"ending:{trip.id}")])
        else:
            greet = "Your trip starts today! 🎉 " if day_no == 1 else ""
            n += _count([notify(trip_audience(trip), "trip_day_brief", f"{trip.name} · day {day_no} of {total} ☀️",
                                f"{greet}{spend}".strip() or "Have a great day!",
                                trip=trip, url=_url("trip_dashboard", trip),
                                dedupe_key=f"brief:{trip.id}:{today}")])
    return n


def _trip_ended(today, hour, now):
    if hour < MORNING_HOUR:
        return 0
    n = 0
    for trip in Trip.objects.filter(end_date__lt=today, end_date__gte=today - timedelta(days=3)):
        total = sum(Expense.objects.filter(trip=trip).values_list("amount", flat=True), Decimal("0"))
        n += _count([notify(trip_audience(trip), "trip_ended", f"{trip.name} is over — time to settle up 🎒",
                            f"You spent {inr(total)} in total. Review the settlement and clear what's due.",
                            trip=trip, url=_url("settlement", trip), dedupe_key=f"ended:{trip.id}")])
    return n


def _birthdays(today, hour, now):
    if hour < MORNING_HOUR:
        return 0
    n = 0
    tomorrow = today + timedelta(days=1)
    for trip in Trip.objects.exclude(member_birthdays__in=["", "{}"]):
        for name, mmdd in trip.get_member_birthdays().items():
            for day, kind in ((today, "birthday"), (tomorrow, "birthday_eve")):
                if mmdd != day.strftime("%m-%d") or not (trip.start_date <= day <= trip.end_date):
                    continue
                person = user_for_person(trip, name)
                audience = [u for u in trip_audience(trip) if not (person and u.id == person.id)]
                if kind == "birthday":
                    title, body = f"🎂 It's {name}'s birthday today!", f"Wish them well on {trip.name}."
                else:
                    title, body = f"{name}'s birthday is tomorrow", "Time to plan a little surprise 🎁"
                n += _count([notify(audience, kind, title, body, trip=trip, url=_url("trip_dashboard", trip),
                                    dedupe_key=f"{kind}:{trip.id}:{name}:{today.year}")])
                if kind == "birthday" and person:
                    n += _count([notify([person], "birthday", "Happy birthday! 🎂",
                                        f"Your friends on {trip.name} are wishing you a great day.",
                                        trip=trip, dedupe_key=f"birthday-self:{trip.id}:{today.year}")])
    return n


def _checklists(today, hour, now):
    if hour < MORNING_HOUR:
        return 0
    from trip.models import TripChecklist
    from trip.views import _checklist_progress
    n = 0
    for days in (7, 2):
        for trip in Trip.objects.filter(start_date=today + timedelta(days=days)):
            for user in trip_audience(trip):
                checklist, _ = TripChecklist.objects.get_or_create(trip=trip, user=user)
                total, done = _checklist_progress(trip, checklist)
                if done >= total:
                    continue
                n += _count([notify([user], "checklist_reminder", f"{trip.name} in {days} days — {total - done} to do",
                                    f"Your checklist is {done}/{total} done.", trip=trip,
                                    url=_url("trip_checklist", trip),
                                    dedupe_key=f"checklist:{trip.id}:{user.id}:{days}")])
    return n


# ── Evening jobs ──────────────────────────────────────────────────────────────

def _evening_summary(today, hour, now):
    if hour < EVENING_HOUR:
        return 0
    n = 0
    for trip in Trip.objects.filter(start_date__lte=today, end_date__gte=today):
        todays = list(Expense.objects.filter(trip=trip, expense_date=today).values_list("amount", flat=True))
        if not todays:
            continue
        ov = budget_overview(trip, today=today)
        left = ov["plan"].get("overall_remaining")
        tail = f" · {inr(left)} of the budget left" if left is not None else ""
        n += _count([notify(trip_audience(trip), "daily_summary", f"Today on {trip.name}: {inr(sum(todays))}",
                            f"{len(todays)} expense{'s' if len(todays) != 1 else ''}{tail}.",
                            trip=trip, url=_url("trip_dashboard", trip),
                            dedupe_key=f"summary:{trip.id}:{today}")])
    return n


def _no_expense_nudge(today, hour, now):
    if hour < NUDGE_HOUR:
        return 0
    n = 0
    for trip in Trip.objects.filter(start_date__lte=today, end_date__gte=today):
        if Expense.objects.filter(trip=trip, expense_date=today).exists():
            continue
        n += _count([notify(trip_audience(trip, editors_only=True), "no_expense_today",
                            f"Nothing logged today on {trip.name}",
                            "Did you spend anything? Add it now while you remember.",
                            trip=trip, url=_url("add_expense", trip),
                            dedupe_key=f"noexp:{trip.id}:{today}")])
    return n


def _budget_pace(today, hour, now):
    """Warn when the current daily average would empty the budget before the trip ends."""
    if hour < EVENING_HOUR:
        return 0
    n = 0
    for trip in Trip.objects.filter(start_date__lte=today, end_date__gte=today, budget__gt=0):
        elapsed = (today - trip.start_date).days + 1
        plan = budget_overview(trip, today=today)["plan"]
        pool, spent = plan.get("pool"), plan.get("spent_total")
        if elapsed < 2 or not pool or pool <= 0 or not spent or spent / pool < Decimal("0.3"):
            continue
        daily_avg = spent / elapsed
        remaining = pool - spent
        days_left = (trip.end_date - today).days
        if remaining <= 0 or days_left <= 0 or daily_avg <= 0:
            continue
        runs_out_in = remaining / daily_avg
        if runs_out_in < days_left:
            n += _count([notify(trip_audience(trip), "budget_projection", f"Budget may run out early · {trip.name}",
                                f"At {inr(daily_avg)}/day, the remaining {inr(remaining)} lasts about "
                                f"{runs_out_in:.1f} more days — the trip has {days_left} left.",
                                trip=trip, url=_url("trip_dashboard", trip),
                                dedupe_key=f"pace:{trip.id}:{today.toordinal() // 2}")])
    return n


# ── Any-time jobs ─────────────────────────────────────────────────────────────

def _recurring_is_due(e, today):
    age = (today - e.expense_date).days
    if age <= 0:
        return False
    if e.recurrence_type == "daily":
        return True
    if e.recurrence_type == "weekly":
        return age % 7 == 0
    if e.recurrence_type == "monthly":
        last_day = calendar.monthrange(today.year, today.month)[1]
        return today.day == min(e.expense_date.day, last_day)     # 31st -> last day of short months
    return False


def _recurring_due(today, hour, now):
    if hour < MORNING_HOUR:
        return 0
    n, seen = 0, set()
    qs = (Expense.objects.filter(is_recurring=True, trip__start_date__lte=today, trip__end_date__gte=today,
                                 expense_date__lt=today).select_related("trip")
          .order_by("-expense_date"))
    for e in qs:
        due = _recurring_is_due(e, today)
        key = (e.trip_id, e.title.casefold())
        if not due or key in seen:
            continue
        seen.add(key)
        if Expense.objects.filter(trip=e.trip, title__iexact=e.title, expense_date=today).exists():
            continue
        n += _count([notify(trip_audience(e.trip, editors_only=True), "recurring_due",
                            f"Recurring expense due: {e.title}",
                            f"{inr(e.amount)} {e.recurrence_type} on {e.trip.name}. Add it for today?",
                            trip=e.trip, url=_url("add_expense", e.trip),
                            dedupe_key=f"recurring:{e.trip_id}:{e.title.casefold()[:60]}:{today}")])
    return n


def _unpaid_dues(today, hour, now):
    """Remind people who still owe money after the trip is over (day 1, 3, 7, 14, 30)."""
    if hour < MORNING_HOUR:
        return 0
    n = 0
    for trip in Trip.objects.filter(end_date__lt=today, end_date__gte=today - timedelta(days=max(DUE_BUCKETS) + 1)):
        days = (today - trip.end_date).days
        bucket = max((b for b in DUE_BUCKETS if b <= days), default=None)
        if bucket is None:
            continue
        splits = SplitBill.objects.filter(trip=trip).prefetch_related("entries")
        if not splits.exists():
            continue
        net = compute_balances(splits, SettlementPayment.objects.filter(trip=trip, status="confirmed"))
        claimed = {p.from_person for p in SettlementPayment.objects.filter(trip=trip, status="pending")}
        for person, value in net.items():
            if value >= Decimal("-0.01") or person in claimed:
                continue
            user = user_for_person(trip, person)
            if user is None:
                continue
            n += _count([notify([user], "dues_reminder", f"You still owe {inr(-value)} · {trip.name}",
                                "Pay on the Settlement page and mark it paid so the others can confirm.",
                                trip=trip, url=_url("settlement", trip),
                                dedupe_key=f"dues:{trip.id}:{user.id}:{bucket}")])
    return n


def _pending_claims(today, hour, now):
    """"I've paid" claims nobody has confirmed yet."""
    n = 0
    for pay in SettlementPayment.objects.filter(status="pending", created_at__lte=now - timedelta(days=1)).select_related("trip"):
        days = (now - pay.created_at).days
        bucket = max((b for b in PENDING_BUCKETS if b <= days), default=None)
        if bucket is None:
            continue
        trip, url, amt = pay.trip, _url("settlement", pay.trip), inr(pay.amount)
        user = user_for_person(trip, pay.to_person)
        if user is not None:
            res = notify([user], "pending_reminder", f"Confirm {amt} from {pay.from_person}?",
                         "They marked it as paid. Confirm if it reached you.",
                         trip=trip, url=url, dedupe_key=f"pendingpay:{pay.id}:{bucket}")
        else:
            res = notify([trip.created_by], "pending_reminder",
                         f"{pay.to_person} hasn't confirmed {amt} from {pay.from_person}",
                         "You can confirm or reject it as the trip owner.",
                         trip=trip, url=url, dedupe_key=f"pendingpay:{pay.id}:{bucket}")
        n += _count([res])
    return n


def _expiring_invites(today, hour, now):
    n = 0
    for inv in TripInvite.objects.filter(is_active=True, expires_at__gt=now,
                                         expires_at__lte=now + timedelta(hours=24)).select_related("trip", "created_by"):
        n += _count([notify([inv.created_by], "invite_expiring", f"Invite link for {inv.trip.name} expires soon",
                            "It stops working within 24 hours. Create a new one if friends haven't joined yet.",
                            trip=inv.trip, url=_url("manage_access", inv.trip), dedupe_key=f"invite:{inv.id}")])
    return n
