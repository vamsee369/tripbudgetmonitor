"""
One function per thing that can happen in a trip. trip/views.py calls these
right after the change has been saved.

Every function is wrapped by @safe: a bug or database hiccup in here is logged
and swallowed, so it can never break "add expense" or "mark as paid" for the
person using the app.
"""
import logging
from decimal import Decimal
from functools import wraps

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from trip.budget_service import budget_overview
from trip.models import Expense, SettlementPayment, SplitBill, Trip
from trip.settlement_utils import compute_balances, connections, simplify

from .models import Notification
from .services import display_name, inr, notify, trip_audience, user_for_person

log = logging.getLogger(__name__)

THRESHOLDS = (150, 125, 100, 90, 80, 70)     # highest crossed step wins
LARGE_SHARE_OF_BUDGET = Decimal("0.20")      # one expense >= 20 % of the trip budget
LARGE_WITHOUT_BUDGET = Decimal("5000")


def safe(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            with transaction.atomic():       # savepoint: a failure here must not poison the caller's transaction
                return fn(*args, **kwargs)
        except Exception:
            log.exception("notification hook %s failed", fn.__name__)
            return None
    return wrapper


def _url(name, trip):
    return reverse(name, args=[trip.id])


def _top_step(pct):
    for step in THRESHOLDS:
        if pct >= step:
            return step
    return None


# ═══ Expenses ════════════════════════════════════════════════════════════════

@safe
def expense_added(expense, actor=None, synced=False):
    expense = Expense.objects.select_related("trip").get(pk=expense.pk)      # real Decimals
    trip = expense.trip
    amount, budget = expense.amount, trip.budget or Decimal("0")
    by = f" · added by {display_name(actor)}" if actor else ""
    extras = []
    if expense.receipt:
        extras.append("📎 receipt attached")
    if expense.is_recurring:
        extras.append(f"🔁 {expense.recurrence_type or 'recurring'}")
    if synced:
        extras.append("synced from offline")
    tail = (" · " + " · ".join(extras)) if extras else ""

    large = (budget > 0 and amount >= budget * LARGE_SHARE_OF_BUDGET) or \
            (budget <= 0 and amount >= LARGE_WITHOUT_BUDGET)
    if large:
        share = f" ({amount / budget * 100:.0f}% of the trip budget)" if budget > 0 else ""
        notify(trip_audience(trip), "large_expense", f"Big expense · {trip.name}",
               f"{inr(amount)} for {expense.title}{share} paid by {expense.paid_by}{tail}",
               trip=trip, url=_url("view_expenses", trip), actor=actor)
    else:
        notify(trip_audience(trip), "expense_added", f"New expense · {trip.name}",
               f"{expense.title} — {inr(amount)} paid by {expense.paid_by} ({expense.category}){tail}{by}",
               trip=trip, url=_url("view_expenses", trip), actor=actor)

    duplicate = Expense.objects.filter(
        trip=trip, title__iexact=expense.title, amount=expense.amount,
        paid_by=expense.paid_by, expense_date=expense.expense_date,
    ).exclude(pk=expense.pk).exists()
    if duplicate and actor is not None:
        notify([actor], "duplicate_expense", "Possible duplicate expense",
               f"“{expense.title}” for {inr(amount)} by {expense.paid_by} is already on {expense.expense_date:%d/%m/%Y}. "
               f"Open the list to check you didn't add it twice.",
               trip=trip, url=_url("view_expenses", trip), include_actor=True,
               dedupe_key=f"dup:{expense.id}")

    check_budgets(trip, actor=actor, categories=[expense.category])


# ═══ Budgets ═════════════════════════════════════════════════════════════════

def check_budgets(trip, actor=None, categories=None):
    """Trip budget, category budgets and the daily limit. Each level is sent once
    per person (dedupe_key), and only the highest step that was crossed."""
    trip = Trip.objects.get(pk=trip.pk)
    ov = budget_overview(trip)
    audience = trip_audience(trip)

    if trip.budget and trip.budget > 0:
        pct, spent = ov["total_pct"], ov["total_spent"]
        step = _top_step(pct)
        if step:
            over = spent - trip.budget
            if over > 0:
                title, body = f"Over budget · {trip.name}", \
                    f"{inr(spent)} spent of {inr(trip.budget)} — {inr(over)} over ({pct:.0f}%)."
            elif step >= 100:
                title, body = f"Budget reached · {trip.name}", \
                    f"You've used all of {inr(trip.budget)}."
            else:
                title, body = f"{step}% of budget used · {trip.name}", \
                    f"{inr(spent)} of {inr(trip.budget)} spent — {inr(trip.budget - spent)} left."
            notify(audience, "budget_threshold", title, body, trip=trip,
                   url=_url("trip_dashboard", trip), actor=actor, include_actor=True,
                   dedupe_key=f"budget:{trip.id}:{step}:{int(trip.budget)}")

    for bar in ov["categories"]["bars"]:
        if categories is not None and bar["category"] not in categories:
            continue
        step = _top_step(bar["pct"])
        if not step:
            continue
        over = bar["over_by"]
        body = (f"{inr(bar['spent'])} of {inr(bar['budget'])} — {inr(over)} over."
                if over > 0 else
                f"{inr(bar['spent'])} of {inr(bar['budget'])} used ({bar['pct']:.0f}%).")
        notify(audience, "category_threshold", f"{bar['category']} budget · {trip.name}", body,
               trip=trip, url=_url("trip_budgets", trip), actor=actor, include_actor=True,
               dedupe_key=f"cat:{trip.id}:{bar['category']}:{step}:{int(bar['budget'])}")

    plan = ov["plan"]
    if plan.get("status") == "over_today":
        notify(audience, "daily_limit_exceeded", f"Daily limit exceeded · {trip.name}",
               f"You're {inr(plan['over_today_by'])} over today's {inr(plan['per_day'])} limit.",
               trip=trip, url=_url("trip_dashboard", trip), actor=actor, include_actor=True,
               dedupe_key=f"daily:{trip.id}:{ov['today']}")


@safe
def budgets_page_saved(trip, before, actor=None):
    """After the Budgets page is saved. `before` comes from snapshot_budgets()."""
    after = snapshot_budgets(trip)
    if after != before:
        parts = []
        for cat in sorted(set(before["cats"]) | set(after["cats"])):
            old, new = before["cats"].get(cat), after["cats"].get(cat)
            if old != new:
                parts.append(f"{cat}: {inr(new)}" if new else f"{cat}: removed")
        if before["daily"] != after["daily"]:
            parts.append(f"daily limit: {inr(after['daily'])}" if after["daily"] else "daily limit removed")
        notify(trip_audience(trip), "category_budgets_updated", f"Budgets updated · {trip.name}",
               "; ".join(parts)[:380] or "Category budgets were changed.",
               trip=trip, url=_url("trip_budgets", trip), actor=actor)
    check_budgets(trip, actor=actor)


def snapshot_budgets(trip):
    trip = Trip.objects.get(pk=trip.pk)
    return {
        "cats": {b.category: b.amount for b in trip.category_budgets.all()},
        "daily": trip.daily_limit,
    }


# ═══ Trip edited ═════════════════════════════════════════════════════════════

def snapshot_trip(trip):
    return {
        "name": trip.name, "destination": trip.destination,
        "start": str(trip.start_date), "end": str(trip.end_date),
        "budget": Decimal(str(trip.budget or 0)),
        "people": [p.strip() for p in trip.get_participants()],
    }


@safe
def trip_edited(trip, before, actor=None, renames=()):
    trip = Trip.objects.get(pk=trip.pk)
    now = snapshot_trip(trip)
    renamed_old = {old.casefold() for old, _ in renames}
    renamed_new = {new.casefold() for _, new in renames}
    changes = []
    if before["name"] != now["name"]:
        changes.append(f"renamed from “{before['name']}”")
    if before["destination"] != now["destination"]:
        changes.append(f"destination {before['destination']} → {now['destination']}")
    if (before["start"], before["end"]) != (now["start"], now["end"]):
        changes.append(f"dates {before['start']}–{before['end']} → {now['start']}–{now['end']}")
    added = [p for p in now["people"] if p.casefold() not in {x.casefold() for x in before["people"]}
             and p.casefold() not in renamed_new]
    removed = [p for p in before["people"] if p.casefold() not in {x.casefold() for x in now["people"]}
               and p.casefold() not in renamed_old]
    for old_name, new_name in renames:
        changes.append(f"{old_name} renamed to {new_name}")
    if added:
        changes.append("added " + ", ".join(added))
    if removed:
        changes.append("removed " + ", ".join(removed))

    audience = trip_audience(trip)
    if changes:
        notify(audience, "trip_updated", f"Trip updated · {trip.name}",
               f"{display_name(actor)}: " + "; ".join(changes),
               trip=trip, url=_url("trip_dashboard", trip), actor=actor)
    if before["budget"] != now["budget"]:
        notify(audience, "budget_changed", f"Budget changed · {trip.name}",
               f"{inr(before['budget'])} → {inr(now['budget'])} (by {display_name(actor)}).",
               trip=trip, url=_url("trip_dashboard", trip), actor=actor)
        check_budgets(trip, actor=actor)


# ═══ Splits & payments ═══════════════════════════════════════════════════════

def _to_person(trip, name, kind, title, body, *, actor, url, fallback_title=None,
               fallback_body="", dedupe_key=""):
    """Tell the account linked to `name`; when nobody is linked, optionally tell the owner."""
    user = user_for_person(trip, name)
    if user is not None:
        return notify([user], kind, title, body, trip=trip, url=url, actor=actor, dedupe_key=dedupe_key)
    if fallback_title:
        return notify([trip.created_by], kind, fallback_title, fallback_body, trip=trip, url=url,
                      actor=actor, dedupe_key=dedupe_key)
    return []


@safe
def split_created(split, actor=None):
    trip, url = split.trip, _url("settlement", split.trip)
    for entry in split.entries.all():
        if entry.person == split.paid_by or entry.amount_owed <= 0:
            continue
        _to_person(trip, entry.person, "split_created",
                   f"You owe {inr(entry.amount_owed)} · {split.title}",
                   f"{split.paid_by} paid {inr(split.total_amount)} on {trip.name}.",
                   actor=actor, url=url)
    owed = split.total_owed_back
    if owed > 0:
        _to_person(trip, split.paid_by, "split_created",
                   f"{split.title}: you're owed {inr(owed)}",
                   f"Split {split.get_split_type_display().lower()} on {trip.name}.",
                   actor=actor, url=url)


def _settled_up_check(trip, actor):
    splits = SplitBill.objects.filter(trip=trip).prefetch_related("entries")
    payments = SettlementPayment.objects.filter(trip=trip, status="confirmed")
    if not splits.exists() or not payments.exists():
        return
    net = compute_balances(splits, payments)
    if net and all(abs(v) < Decimal("0.01") for v in net.values()):
        notify(trip_audience(trip), "settled_up", f"All settled up · {trip.name} 🎉",
               "Everyone is square — nobody owes anything.",
               trip=trip, url=_url("settlement", trip), actor=actor, include_actor=True,
               dedupe_key=f"settled:{trip.id}:{payments.count()}")


@safe
def payment_recorded(payment, actor=None):
    """Owner / editor recorded a payment as done straight away."""
    trip, url = payment.trip, _url("settlement", payment.trip)
    amt = inr(payment.amount)
    _to_person(trip, payment.to_person, "payment_recorded", f"{amt} received from {payment.from_person}",
               f"Recorded as paid on {trip.name}.", actor=actor, url=url,
               fallback_title=f"{payment.from_person} paid {payment.to_person} {amt}",
               fallback_body=f"Recorded as paid on {trip.name}.")
    _to_person(trip, payment.from_person, "payment_recorded", f"Your {amt} payment to {payment.to_person} is recorded",
               f"{trip.name} · marked as paid.", actor=actor, url=url)
    _settled_up_check(trip, actor)


@safe
def payment_claimed(payment, actor=None):
    """Payer says "I've paid" - the receiver must confirm."""
    trip, url = payment.trip, _url("settlement", payment.trip)
    amt = inr(payment.amount)
    utr = f" UTR {payment.utr}." if payment.utr else ""
    _to_person(trip, payment.to_person, "payment_claimed", f"{payment.from_person} says they paid you {amt}",
               f"Please confirm you received it.{utr}", actor=actor, url=url,
               fallback_title=f"{payment.from_person} says they paid {payment.to_person} {amt}",
               fallback_body=f"Waiting for {payment.to_person} (or you) to confirm.{utr}")


@safe
def payment_confirmed(payment, actor=None):
    trip, url = payment.trip, _url("settlement", payment.trip)
    _to_person(trip, payment.from_person, "payment_confirmed",
               f"{payment.to_person} confirmed your {inr(payment.amount)} payment",
               f"{trip.name} · the amount is cleared.", actor=actor, url=url)
    _settled_up_check(trip, actor)


@safe
def payment_rejected(payment, actor=None):
    trip, url = payment.trip, _url("settlement", payment.trip)
    _to_person(trip, payment.from_person, "payment_rejected",
               f"{payment.to_person} hasn't received your {inr(payment.amount)}",
               "It's marked as not received, so the amount is still due. Check with them.",
               actor=actor, url=url)


@safe
def payment_withdrawn(payment, actor=None):
    trip, url = payment.trip, _url("settlement", payment.trip)
    _to_person(trip, payment.to_person, "payment_withdrawn",
               f"{payment.from_person} withdrew their {inr(payment.amount)} claim",
               f"{trip.name} · nothing to confirm any more.", actor=actor, url=url)


@safe
def payment_reverted(payment, actor=None):
    trip, url = payment.trip, _url("settlement", payment.trip)
    body = f"{payment.from_person} → {payment.to_person}, {inr(payment.amount)}. It's due again."
    for who in (payment.from_person, payment.to_person):
        _to_person(trip, who, "payment_reverted", f"A payment on {trip.name} was undone", body,
                   actor=actor, url=url)


@safe
def upi_added(trip, member, actor=None):
    """A traveller saved a UPI ID: tell the people who owe them money."""
    if not member.upi_id:
        return
    splits = SplitBill.objects.filter(trip=trip).prefetch_related("entries")
    payments = SettlementPayment.objects.filter(trip=trip, status="confirmed")
    net = compute_balances(splits, payments)
    today = timezone.localdate()
    for t in simplify(net, connections(splits, list(payments))):
        if t["to_person"] != member.name:
            continue
        payer = user_for_person(trip, t["from_person"])
        if payer is None:
            continue
        notify([payer], "upi_added", f"{member.name} added a UPI ID",
               f"You can now pay {inr(t['amount'])} from the Settlement page.",
               trip=trip, url=_url("settlement", trip), actor=actor,
               dedupe_key=f"upi:{member.id}:{payer.id}:{today}")


# ═══ Photos & memories ═══════════════════════════════════════════════════════

@safe
def memory_links_saved(trip, before_urls, actor=None):
    added = list(trip.memory_links.exclude(url__in=before_urls))
    if not added:
        return
    labels = ", ".join(f"{m.label} ({m.get_kind_display().lower()})" for m in added[:4])
    more = f" +{len(added) - 4} more" if len(added) > 4 else ""
    notify(trip_audience(trip), "memory_links_added", f"New photos & videos · {trip.name}",
           f"{display_name(actor)} added {labels}{more}.", trip=trip,
           url=_url("trip_photos_videos", trip), actor=actor)


@safe
def cover_changed(trip, actor=None):
    notify(trip_audience(trip), "cover_changed", f"New cover photo · {trip.name}",
           f"{display_name(actor)} updated the trip cover.", trip=trip,
           url=_url("trip_dashboard", trip), actor=actor)


# ═══ People & access ═════════════════════════════════════════════════════════

@safe
def checklist_item_added(trip, title, actor=None):
    notify(trip_audience(trip), "checklist_item_added", f"New checklist item · {trip.name}",
           f"{display_name(actor)} added “{title}”. Tap to confirm it when it's done.",
           trip=trip, url=_url("trip_checklist", trip), actor=actor)


@safe
def access_set(trip, target, permission, previous=None, actor=None):
    """previous = None -> newly granted; otherwise the old permission."""
    label = "edit" if permission == "edit" else "view-only"
    if previous is None:
        notify([target], "access_granted", f"You can now open {trip.name}",
               f"{display_name(actor)} gave you {label} access.", trip=trip,
               url=_url("trip_dashboard", trip), actor=actor)
    elif previous != permission:
        notify([target], "access_changed", f"Your access to {trip.name} changed",
               f"You now have {label} access.", trip=trip,
               url=_url("trip_dashboard", trip), actor=actor)


@safe
def access_removed(trip, target, actor=None):
    # They can no longer open this trip, so its old notices (amounts, names) go too.
    Notification.objects.filter(user=target, trip=trip).delete()
    notify([target], "access_removed", f"Access removed: {trip.name}",
           "The trip owner removed your access to this trip.", actor=actor)


@safe
def member_joined(trip, user, member=None, actor=None):
    as_who = f" as {member.name}" if member else ""
    notify(trip_audience(trip), "member_joined", f"{display_name(user)} joined {trip.name}",
           f"They opened your invite link and joined{as_who}.", trip=trip,
           url=_url("manage_access", trip), actor=actor or user)


@safe
def member_linked(trip, member, user, actor=None):
    notify([user], "member_linked", f"You're {member.name} on {trip.name}",
           "Your account is linked, so “My balance” shows what you owe and are owed.",
           trip=trip, url=_url("my_balance", trip), actor=actor)


@safe
def member_unlinked(trip, member_name, user, actor=None):
    if user is None:
        return
    notify([user], "member_unlinked", f"You were unlinked from {trip.name}",
           f"Your account is no longer linked to “{member_name}”.", trip=trip,
           url=_url("trip_dashboard", trip), actor=actor)


@safe
def welcome(user):
    notify([user], "welcome", "Welcome to Trip Budget Monitor 👋",
           "Create a trip, add friends and track every rupee. Turn on push in Notification settings "
           "to get alerts on your phone.", url="/notifications/settings/",
           dedupe_key="welcome")
