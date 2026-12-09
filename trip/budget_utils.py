"""
Pure budget helpers: alert levels, per-category progress and the daily
"safe to spend today" figure.

Like settlement_utils.py this module has no Django imports, works in exact
Decimal arithmetic and is easy to unit-test. Callers pass plain values in
(`rows` = iterable of (expense_date, category, amount)).
"""
from datetime import date
from decimal import Decimal, ROUND_DOWN

ACCOMMODATION = "Accommodation"
ZERO = Decimal("0")
HUNDRED = Decimal("100")


def _d(value):
    return Decimal(str(value)) if value not in (None, "") else ZERO


def whole_down(value):
    """Whole rupees, rounded DOWN so we never promise more than is available."""
    return Decimal(value).quantize(Decimal("1"), rounding=ROUND_DOWN)


# ── Alerts (same 70 / 80 / 90 / 100 % ladder everywhere) ──────────────────────

def level_for_pct(pct):
    """'safe' < 70 <= 'caution' < 80 <= 'warning' < 90 <= 'danger'."""
    if pct >= 90:
        return "danger"
    if pct >= 80:
        return "warning"
    if pct >= 70:
        return "caution"
    return "safe"


def alert_for_pct(pct, what="budget"):
    """
    The alert dict shown on dashboards, or None below 70 %.

    With what="budget" the messages are exactly the ones get_budget_alert has
    always produced. For a category the wording is shorter, e.g. what="Food &
    Dining".
    """
    pct = float(pct)
    if what == "budget":
        if pct >= 100:
            return {"level": "danger", "pct": round(pct, 1), "msg": "⛔ Budget Reached! You've used 100% of your budget."}
        if pct >= 90:
            return {"level": "danger", "pct": round(pct, 1), "msg": f"🚨 Critical! You've used {pct:.1f}% of your budget."}
        if pct >= 80:
            return {"level": "warning", "pct": round(pct, 1), "msg": f"⚠️ Warning: {pct:.1f}% of budget used."}
        if pct >= 70:
            return {"level": "caution", "pct": round(pct, 1), "msg": f"📊 Heads up: {pct:.1f}% of budget used."}
        return None
    if pct >= 100:
        return {"level": "danger", "pct": round(pct, 1), "msg": f"⛔ {what}: limit reached."}
    if pct >= 90:
        return {"level": "danger", "pct": round(pct, 1), "msg": f"🚨 {what}: {pct:.0f}% used."}
    if pct >= 80:
        return {"level": "warning", "pct": round(pct, 1), "msg": f"⚠️ {what}: {pct:.0f}% used."}
    if pct >= 70:
        return {"level": "caution", "pct": round(pct, 1), "msg": f"📊 {what}: {pct:.0f}% used."}
    return None


# ── Category budgets ──────────────────────────────────────────────────────────

def category_progress(budgets, rows, order=None):
    """
    budgets: {category: amount}   rows: iterable of (date, category, amount)

    Returns {"bars": [...], "budgeted_total", "unbudgeted_spent"}. Only
    categories that have a budget get a bar (budget > 0). Spending in custom
    categories is stored under "Other", so it counts toward "Other".
    """
    spent = {}
    for _, category, amount in rows:
        spent[category] = spent.get(category, ZERO) + _d(amount)

    cats = [c for c in (order or list(budgets)) if _d(budgets.get(c)) > 0]
    items = []
    budgeted_total = ZERO
    budgeted_spent = ZERO
    for cat in cats:
        limit = _d(budgets[cat])
        used = spent.get(cat, ZERO)
        pct = float(used / limit * HUNDRED)
        items.append({
            "category": cat,
            "budget": limit,
            "spent": used,
            "remaining": limit - used,
            "over_by": used - limit if used > limit else ZERO,
            "pct": round(pct, 1),
            "bar_pct": min(round(pct), 100),
            "level": level_for_pct(pct),
            "alert": alert_for_pct(pct, cat),
        })
        budgeted_total += limit
        budgeted_spent += used
    total_spent = sum(spent.values(), ZERO)
    return {
        "bars": items,
        "budgeted_total": budgeted_total,
        "unbudgeted_spent": total_spent - budgeted_spent,
    }


# ── Safe to spend today ───────────────────────────────────────────────────────

def daily_plan(*, budget, start, end, today, rows, daily_limit=None,
               exclude_accommodation=False, accommodation_budget=None):
    """
    The "safe to spend today" number.

    Derived mode (no daily_limit):
        per_day = (pool - spent before today) / days left including today
        safe    = per_day - spent today            (never below 0)
    Limit mode (daily_limit set): per_day is the limit, and safe is additionally
    capped by what is actually left of the pool.

    `pool` is the trip budget; with exclude_accommodation it is the budget minus
    whatever is reserved for Accommodation (the larger of the Accommodation
    budget and what has really been spent there), and Accommodation expenses are
    ignored in the sums.

    status:
      no_budget   nothing to plan against (no budget and no daily limit)
      upcoming    trip has not started - per_day is the plan per trip day
      ended       trip is over - nothing to spend "today"
      ok          normal day
      over_today  already spent more than today's share
      used_up     the pool is exhausted
    All money values are Decimals; per_day / safe_today are whole rupees (down).
    """
    rows = list(rows)
    budget = _d(budget)
    limit = _d(daily_limit) if daily_limit not in (None, "") else None
    if limit is not None and limit <= 0:
        limit = None

    acc_spent = sum((_d(a) for _, c, a in rows if c == ACCOMMODATION), ZERO)
    reserved = ZERO
    counted = rows
    if exclude_accommodation:
        counted = [r for r in rows if r[1] != ACCOMMODATION]
        if budget > 0:
            reserved = max(_d(accommodation_budget), acc_spent)

    has_pool = budget > 0
    pool = budget - reserved if has_pool else None

    spent_total = sum((_d(a) for _, _, a in counted), ZERO)
    spent_today = sum((_d(a) for d, _, a in counted if d == today), ZERO)
    spent_before = sum((_d(a) for d, _, a in counted if d < today), ZERO)
    overall_remaining = pool - spent_total if has_pool else None

    days_total = max((end - start).days + 1, 1)
    out = {
        "status": "ok",
        "mode": "limit" if limit is not None else "derived",
        "pool": pool,
        "reserved_accommodation": reserved,
        "spent_total": spent_total,
        "spent_today": spent_today,
        "overall_remaining": overall_remaining,
        "days_total": days_total,
        "days_left": 0,
        "per_day": None,
        "safe_today": None,
        "over_today_by": ZERO,
        "today_pct": 0,
        "level": "safe",
    }

    if not has_pool and limit is None:
        out["status"] = "no_budget"
        return out

    if today > end:
        out["status"] = "ended"
        return out

    if today < start:
        out["status"] = "upcoming"
        out["days_left"] = days_total
        if limit is not None:
            out["per_day"] = whole_down(limit)
        else:
            out["per_day"] = whole_down(max(overall_remaining, ZERO) / days_total)
        return out

    days_left = (end - today).days + 1
    out["days_left"] = days_left

    if limit is not None:
        per_day = limit
    else:
        per_day = max(pool - spent_before, ZERO) / days_left
    out["per_day"] = whole_down(per_day)

    today_left = per_day - spent_today
    safe = max(today_left, ZERO)
    if overall_remaining is not None:
        safe = max(min(today_left, overall_remaining), ZERO)
    out["safe_today"] = whole_down(safe)

    if per_day > 0:
        pct = float(spent_today / per_day * HUNDRED)
    else:
        pct = 100.0 if spent_today > 0 else 0.0
    out["today_pct"] = min(round(pct), 100)
    out["level"] = level_for_pct(pct)

    if overall_remaining is not None and overall_remaining <= 0:
        out["status"] = "used_up"
        out["level"] = "danger"
    elif today_left < 0:
        out["status"] = "over_today"
        out["over_today_by"] = whole_down(-today_left)
        out["level"] = "danger"
    return out
