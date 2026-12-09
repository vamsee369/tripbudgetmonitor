"""
Database glue for category budgets and the daily plan.

Kept out of views.py so a future REST API can reuse the same functions.
"""
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from .budget_utils import alert_for_pct, category_progress, daily_plan
from .models import CategoryBudget, Expense

CATEGORY_ORDER = [c[0] for c in Expense.CATEGORY_CHOICES]
MAX_AMOUNT = Decimal("99999999.99")


def budget_overview(trip, today=None):
    """Everything the dashboard needs about budgets, in one dict."""
    today = today or timezone.localdate()
    rows = list(Expense.objects.filter(trip=trip).values_list("expense_date", "category", "amount"))
    budgets = {b.category: b.amount for b in trip.category_budgets.all()}

    total_spent = sum((r[2] for r in rows), Decimal("0"))
    pct = float(total_spent / trip.budget * 100) if trip.budget and trip.budget > 0 else 0.0

    plan = daily_plan(
        budget=trip.budget, start=trip.start_date, end=trip.end_date, today=today, rows=rows,
        daily_limit=trip.daily_limit,
        exclude_accommodation=trip.daily_excludes_accommodation,
        accommodation_budget=budgets.get("Accommodation"),
    )
    cats = category_progress(budgets, rows, order=CATEGORY_ORDER)
    cats["over_allocated"] = bool(trip.budget and cats["budgeted_total"] > trip.budget)
    return {
        "today": today,
        "total_spent": total_spent,
        "total_pct": round(pct, 1),
        "total_alert": alert_for_pct(pct) if trip.budget and trip.budget > 0 else None,
        "plan": plan,
        "categories": cats,
        "has_category_budgets": bool(cats["bars"]),
    }


def _amount_or_none(raw, label):
    raw = (raw or "").strip().replace(",", "")
    if not raw:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValueError(f"{label}: enter a valid number.")
    if not value.is_finite() or value < 0:
        raise ValueError(f"{label}: enter a valid amount (0 or more).")
    if value > MAX_AMOUNT:
        raise ValueError(f"{label}: that amount is too large.")
    return value.quantize(Decimal("0.01"))


def save_budget_form(trip, post):
    """
    Validate and save the budgets page. Raises ValueError with a message that is
    safe to show; nothing is written unless everything is valid.
    A blank or 0 amount removes that category's budget.
    """
    cat_values = {}
    for i, cat in enumerate(CATEGORY_ORDER):
        cat_values[cat] = _amount_or_none(post.get(f"cat_{i}"), cat)
    daily_limit = _amount_or_none(post.get("daily_limit"), "Daily limit")
    if daily_limit is not None and daily_limit <= 0:
        daily_limit = None
    exclude_acc = post.get("daily_excludes_accommodation") == "on"

    with transaction.atomic():
        for cat, value in cat_values.items():
            if value is None or value <= 0:
                CategoryBudget.objects.filter(trip=trip, category=cat).delete()
            else:
                CategoryBudget.objects.update_or_create(
                    trip=trip, category=cat, defaults={"amount": value},
                )
        trip.daily_limit = daily_limit
        trip.daily_excludes_accommodation = exclude_acc
        trip.save(update_fields=["daily_limit", "daily_excludes_accommodation"])

    total = sum((v for v in cat_values.values() if v), Decimal("0"))
    return total
