"""
Every notification the app can send, in one place.

A *kind* belongs to one *category*. Users switch notifications on/off per
category (in-app and push separately) on the settings page, so adding a new
kind never needs a migration or a new settings row - just add it here.

level  -> colour of the icon chip: info | success | warning | danger
"""

CATEGORIES = {
    "expenses": {"label": "Expenses", "icon": "💸",
                 "hint": "New, large and duplicate expenses added to a trip."},
    "budget": {"label": "Budget alerts", "icon": "📊",
               "hint": "70 / 80 / 90 / 100 % of the trip or a category budget, daily limit, budget changes."},
    "payments": {"label": "Payments & splits", "icon": "🤝",
                 "hint": "Split bills, payments paid / confirmed / rejected, UPI IDs, all settled."},
    "memories": {"label": "Photos & memories", "icon": "📸",
                 "hint": "New photo / video links and cover photo changes."},
    "trip": {"label": "Trip updates", "icon": "✈️",
             "hint": "Trip edited, new checklist items, countdown, daily brief, last day, birthdays on the trip."},
    "people": {"label": "People & access", "icon": "👥",
               "hint": "Someone joined, access granted / changed / removed, account linked."},
    "reminders": {"label": "Reminders & digests", "icon": "⏰",
                  "hint": "Evening summary, nothing-logged nudge, recurring expenses, dues, pending confirmations."},
}

# kind -> (category, icon, level)
KINDS = {
    # expenses
    "expense_added":        ("expenses", "🧾", "info"),
    "large_expense":        ("expenses", "💰", "warning"),
    "duplicate_expense":    ("expenses", "👯", "warning"),
    # budget
    "budget_threshold":     ("budget", "📊", "warning"),
    "category_threshold":   ("budget", "🎯", "warning"),
    "daily_limit_exceeded": ("budget", "📆", "danger"),
    "budget_changed":       ("budget", "🧮", "info"),
    "category_budgets_updated": ("budget", "🗂️", "info"),
    "budget_projection":    ("budget", "📉", "warning"),
    # payments
    "split_created":        ("payments", "🔀", "info"),
    "payment_recorded":     ("payments", "✅", "success"),
    "payment_claimed":      ("payments", "🕒", "warning"),
    "payment_confirmed":    ("payments", "✅", "success"),
    "payment_rejected":     ("payments", "❌", "danger"),
    "payment_withdrawn":    ("payments", "↩️", "info"),
    "payment_reverted":     ("payments", "↩️", "warning"),
    "upi_added":            ("payments", "📲", "info"),
    "settled_up":           ("payments", "🎉", "success"),
    # memories
    "memory_links_added":   ("memories", "📸", "info"),
    "cover_changed":        ("memories", "🖼️", "info"),
    # trip
    "trip_updated":         ("trip", "✏️", "info"),
    "trip_starting":        ("trip", "🧳", "info"),
    "trip_day_brief":       ("trip", "☀️", "info"),
    "trip_ending":          ("trip", "🏁", "info"),
    "trip_ended":           ("trip", "🎒", "info"),
    "birthday":             ("trip", "🎂", "success"),
    "birthday_eve":         ("trip", "🎁", "info"),
    "checklist_item_added": ("trip", "📋", "info"),
    "welcome":              ("trip", "👋", "success"),
    # people
    "access_granted":       ("people", "🔑", "success"),
    "access_changed":       ("people", "🔁", "info"),
    "access_removed":       ("people", "🚫", "danger"),
    "member_joined":        ("people", "🙌", "success"),
    "member_linked":        ("people", "🔗", "info"),
    "member_unlinked":      ("people", "⛓️‍💥", "info"),
    # reminders
    "daily_summary":        ("reminders", "🌙", "info"),
    "no_expense_today":     ("reminders", "📝", "info"),
    "recurring_due":        ("reminders", "🔁", "info"),
    "dues_reminder":        ("reminders", "⏳", "warning"),
    "pending_reminder":     ("reminders", "⏳", "warning"),
    "checklist_reminder":   ("reminders", "☑️", "info"),
    "invite_expiring":      ("reminders", "⌛", "info"),
    # utility
    "test":                 ("reminders", "🔔", "success"),
}


def category_of(kind):
    return KINDS[kind][0]


def icon_of(kind):
    info = KINDS.get(kind)
    return info[1] if info else "🔔"


def level_of(kind):
    info = KINDS.get(kind)
    return info[2] if info else "info"
