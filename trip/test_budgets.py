"""Tests for category budgets, the daily plan and Expense.expense_date."""
import json
from datetime import date, timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .budget_utils import (
    alert_for_pct, category_progress, daily_plan, level_for_pct, whole_down,
)
from .models import CategoryBudget, Expense, Trip, TripCollaborator


# ── Pure maths ────────────────────────────────────────────────────────────────

class AlertTests(SimpleTestCase):
    def test_trip_budget_messages_are_unchanged(self):
        self.assertIsNone(alert_for_pct(69.9))
        self.assertEqual(alert_for_pct(70)["msg"], "📊 Heads up: 70.0% of budget used.")
        self.assertEqual(alert_for_pct(85)["level"], "warning")
        self.assertEqual(alert_for_pct(95.5)["msg"], "🚨 Critical! You've used 95.5% of your budget.")
        self.assertEqual(alert_for_pct(100)["msg"], "⛔ Budget Reached! You've used 100% of your budget.")
        self.assertEqual(alert_for_pct(130)["level"], "danger")

    def test_category_alert_wording(self):
        self.assertIsNone(alert_for_pct(10, "Food & Dining"))
        self.assertIn("Food & Dining", alert_for_pct(82, "Food & Dining")["msg"])

    def test_levels(self):
        self.assertEqual([level_for_pct(x) for x in (0, 69, 70, 80, 90, 150)],
                         ["safe", "safe", "caution", "warning", "danger", "danger"])


class CategoryProgressTests(SimpleTestCase):
    def test_only_budgeted_categories_get_a_bar(self):
        d = date(2026, 12, 1)
        rows = [(d, "Food & Dining", D("600")), (d, "Food & Dining", D("200")),
                (d, "Transport", D("300")), (d, "Drinks", D("50"))]
        res = category_progress({"Food & Dining": D("1000"), "Transport": D("250")}, rows,
                                order=["Transport", "Food & Dining", "Drinks"])
        self.assertEqual([b["category"] for b in res["bars"]], ["Transport", "Food & Dining"])
        transport, food = res["bars"]
        self.assertEqual(food["spent"], D("800"))
        self.assertEqual(food["pct"], 80.0)
        self.assertEqual(food["level"], "warning")
        self.assertEqual(transport["over_by"], D("50"))
        self.assertEqual(transport["bar_pct"], 100)          # bar is capped
        self.assertEqual(res["unbudgeted_spent"], D("50"))
        self.assertEqual(res["budgeted_total"], D("1250"))

    def test_zero_budget_is_ignored(self):
        self.assertEqual(category_progress({"Drinks": D("0")}, [])["bars"], [])


class DailyPlanTests(SimpleTestCase):
    START, END = date(2026, 12, 10), date(2026, 12, 14)          # 5 days

    def plan(self, today, rows=(), **kw):
        kw.setdefault("budget", D("5000"))
        return daily_plan(start=self.START, end=self.END, today=today, rows=list(rows), **kw)

    def test_first_day_is_budget_over_days(self):
        p = self.plan(date(2026, 12, 10))
        self.assertEqual((p["status"], p["per_day"], p["safe_today"], p["days_left"]), ("ok", D(1000), D(1000), 5))

    def test_derived_number_rebalances_after_overspend(self):
        rows = [(date(2026, 12, 10), "Food & Dining", D("1400"))]    # 400 over day 1
        p = self.plan(date(2026, 12, 11), rows)
        self.assertEqual(p["days_left"], 4)
        self.assertEqual(p["per_day"], D(900))                       # (5000-1400)/4
        self.assertEqual(p["safe_today"], D(900))

    def test_spent_today_reduces_safe_amount(self):
        rows = [(date(2026, 12, 12), "Transport", D("350"))]
        p = self.plan(date(2026, 12, 12), rows)
        self.assertEqual(p["per_day"], D(1666))                      # 5000/3 rounded down
        self.assertEqual(p["safe_today"], D(1316))
        self.assertEqual(p["status"], "ok")

    def test_over_today(self):
        rows = [(date(2026, 12, 10), "Food & Dining", D("1300"))]
        p = self.plan(date(2026, 12, 10), rows)
        self.assertEqual(p["status"], "over_today")
        self.assertEqual(p["safe_today"], D(0))
        self.assertEqual(p["over_today_by"], D(300))
        self.assertEqual(p["level"], "danger")

    def test_budget_used_up(self):
        rows = [(date(2026, 12, 10), "Food & Dining", D("5000"))]
        p = self.plan(date(2026, 12, 11), rows)
        self.assertEqual(p["status"], "used_up")
        self.assertEqual(p["safe_today"], D(0))

    def test_upcoming_counts_pre_trip_bookings(self):
        rows = [(date(2026, 12, 1), "Transport", D("1000"))]         # flight bought earlier
        p = self.plan(date(2026, 12, 5), rows)
        self.assertEqual(p["status"], "upcoming")
        self.assertEqual(p["per_day"], D(800))                       # (5000-1000)/5
        self.assertIsNone(p["safe_today"])

    def test_ended(self):
        rows = [(date(2026, 12, 11), "Food & Dining", D("6000"))]
        p = self.plan(date(2026, 12, 20), rows)
        self.assertEqual(p["status"], "ended")
        self.assertEqual(p["overall_remaining"], D(-1000))
        self.assertIsNone(p["safe_today"])

    def test_no_budget_and_no_limit(self):
        self.assertEqual(self.plan(date(2026, 12, 11), budget=D(0))["status"], "no_budget")

    def test_fixed_limit_is_capped_by_what_is_left(self):
        rows = [(date(2026, 12, 10), "Food & Dining", D("4800"))]
        p = self.plan(date(2026, 12, 11), rows, daily_limit=D("700"))
        self.assertEqual(p["mode"], "limit")
        self.assertEqual(p["per_day"], D(700))
        self.assertEqual(p["safe_today"], D(200))                    # only 200 left overall

    def test_limit_without_any_budget(self):
        p = self.plan(date(2026, 12, 11), budget=D(0), daily_limit=D("500"),
                      rows=[(date(2026, 12, 11), "Drinks", D("120"))])
        self.assertEqual((p["status"], p["safe_today"]), ("ok", D(380)))

    def test_exclude_accommodation_uses_the_budget_when_larger(self):
        rows = [(date(2026, 12, 10), "Accommodation", D("2500")),
                (date(2026, 12, 10), "Food & Dining", D("300"))]
        p = self.plan(date(2026, 12, 11), rows, exclude_accommodation=True,
                      accommodation_budget=D("3000"))
        # pool = 5000 - 3000 reserved = 2000; spent before today (excl. hotel) = 300
        self.assertEqual(p["reserved_accommodation"], D(3000))
        self.assertEqual(p["per_day"], D(425))                       # 1700 / 4 days
        self.assertEqual(p["spent_total"], D(300))

    def test_exclude_accommodation_uses_actual_spend_when_it_overshoots(self):
        rows = [(date(2026, 12, 10), "Accommodation", D("4000"))]
        p = self.plan(date(2026, 12, 11), rows, exclude_accommodation=True,
                      accommodation_budget=D("3000"))
        self.assertEqual(p["reserved_accommodation"], D(4000))
        self.assertEqual(p["per_day"], D(250))                       # 1000 / 4

    def test_future_dated_rows_do_not_change_todays_share(self):
        rows = [(date(2026, 12, 13), "Food & Dining", D("900"))]
        p = self.plan(date(2026, 12, 11), rows)
        self.assertEqual(p["per_day"], D(1250))                      # 5000/4, the future row is ignored
        self.assertEqual(p["overall_remaining"], D(4100))

    def test_whole_down_never_rounds_up(self):
        self.assertEqual(whole_down(D("999.99")), D(999))


# ── Views ─────────────────────────────────────────────────────────────────────

# Same isolation the other test modules use: no Cloudinary, no SSL redirect.
VIEW_SETTINGS = dict(
    ALLOWED_HOSTS=["testserver"], SECURE_SSL_REDIRECT=False,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)


def make_trip(owner, **kw):
    today = timezone.localdate()
    defaults = dict(name="Goa", destination="Goa", start_date=today - timedelta(days=1),
                    end_date=today + timedelta(days=3), budget=D("5000"), created_by=owner,
                    participants=json.dumps(["Ravi", "Anil"]))
    defaults.update(kw)
    return Trip.objects.create(**defaults)


@override_settings(**VIEW_SETTINGS)
class ExpenseDateTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.trip = make_trip(self.owner)
        self.client.force_login(self.owner)
        self.url = reverse("add_expense", args=[self.trip.id])
        self.today = timezone.localdate()

    def post(self, **extra):
        data = {"title": "Lunch", "amount": "250", "paid_by": "Ravi",
                "category": "Food & Dining", "payment_mode": "UPI"}
        data.update(extra)
        return self.client.post(self.url, data)

    def test_defaults_to_today(self):
        self.post()
        self.assertEqual(Expense.objects.get().expense_date, self.today)

    def test_backdated_expense(self):
        yesterday = self.today - timedelta(days=1)
        self.post(expense_date=yesterday.isoformat())
        self.assertEqual(Expense.objects.get().expense_date, yesterday)

    def test_future_date_is_rejected(self):
        resp = self.post(expense_date=(self.today + timedelta(days=2)).isoformat())
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "future")
        self.assertEqual(Expense.objects.count(), 0)

    def test_garbage_date_is_rejected(self):
        resp = self.post(expense_date="not-a-date")
        self.assertContains(resp, "valid expense date")
        self.assertEqual(Expense.objects.count(), 0)

    def _sync(self, **extra):
        data = {"title": "Chai", "amount": "20", "paid_by": "Ravi",
                "category": "Drinks", "payment_mode": "Cash"}
        data.update(extra)
        return self.client.post(reverse("sync_offline_expense", args=[self.trip.id]), data)

    def test_offline_sync_uses_the_day_it_was_queued_in_ist(self):
        # 20:00 UTC on the 5th = 01:30 IST on the 6th
        self._sync(offline_created_at="2026-12-05T20:00:00.000Z")
        self.assertEqual(Expense.objects.get().expense_date, date(2026, 12, 6))

    def test_offline_sync_prefers_explicit_date(self):
        self._sync(expense_date="2026-12-02", offline_created_at="2026-12-05T20:00:00.000Z")
        self.assertEqual(Expense.objects.get().expense_date, date(2026, 12, 2))

    def test_offline_sync_never_fails_on_bad_dates(self):
        resp = self._sync(expense_date="2999-01-01", offline_created_at="garbage")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Expense.objects.get().expense_date, self.today)

    def test_view_expenses_filters_on_expense_date(self):
        old = self.today - timedelta(days=2)
        Expense.objects.create(trip=self.trip, title="Old", amount=10, paid_by="Ravi", expense_date=old)
        Expense.objects.create(trip=self.trip, title="New", amount=10, paid_by="Ravi", expense_date=self.today)
        resp = self.client.get(reverse("view_expenses", args=[self.trip.id]),
                               {"date_from": self.today.isoformat()})
        self.assertEqual([e.title for e in resp.context["expenses"]], ["New"])

    def test_analytics_groups_by_expense_date(self):
        from .views import _heatmap_build
        d = date(2026, 11, 3)
        Expense.objects.create(trip=self.trip, title="A", amount=100, paid_by="Ravi", expense_date=d)
        Expense.objects.create(trip=self.trip, title="B", amount=50, paid_by="Ravi", expense_date=d)
        data = _heatmap_build(self.trip, 2026, 11)
        day = next(c for c in data["cal_days"] if c["date"] == "2026-11-03")
        self.assertEqual((day["total"], day["count"]), (150.0, 2))
        self.assertIn("2026-11-03", data["exp_by_day"])
        self.assertIn(2026, data["years"])


@override_settings(**VIEW_SETTINGS)
class BudgetPageTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.trip = make_trip(self.owner)
        self.url = reverse("trip_budgets", args=[self.trip.id])
        self.client.force_login(self.owner)

    def form(self, **kv):
        return kv

    def test_page_renders_with_current_values(self):
        CategoryBudget.objects.create(trip=self.trip, category="Transport", amount=1200)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Category budgets")
        self.assertContains(resp, 'name="cat_1"')
        self.assertContains(resp, 'value="1200"')
        self.assertContains(resp, "var tripBudget = 5000.00;")
        self.assertContains(resp, "Safe to spend today")

    def test_add_expense_form_has_a_date_field(self):
        resp = self.client.get(reverse("add_expense", args=[self.trip.id]))
        self.assertContains(resp, 'name="expense_date"')

    def test_save_update_and_remove(self):
        self.client.post(self.url, {"cat_2": "1500", "cat_1": "1000", "daily_limit": "800"})
        budgets = {b.category: b.amount for b in self.trip.category_budgets.all()}
        self.assertEqual(budgets, {"Food & Dining": D("1500.00"), "Transport": D("1000.00")})
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.daily_limit, D("800.00"))

        self.client.post(self.url, {"cat_2": "1800", "cat_1": "", "daily_excludes_accommodation": "on"})
        budgets = {b.category: b.amount for b in self.trip.category_budgets.all()}
        self.assertEqual(budgets, {"Food & Dining": D("1800.00")})      # Transport removed
        self.trip.refresh_from_db()
        self.assertIsNone(self.trip.daily_limit)
        self.assertTrue(self.trip.daily_excludes_accommodation)

    def test_invalid_amount_saves_nothing(self):
        self.client.post(self.url, {"cat_2": "1500", "cat_1": "abc"})
        self.assertEqual(CategoryBudget.objects.count(), 0)
        self.client.post(self.url, {"cat_2": "-5"})
        self.assertEqual(CategoryBudget.objects.count(), 0)

    def test_warns_but_allows_when_over_trip_budget(self):
        resp = self.client.post(self.url, {"cat_2": "4000", "cat_1": "3000"}, follow=True)
        self.assertEqual(CategoryBudget.objects.count(), 2)
        self.assertContains(resp, "more than the")

    def test_view_only_collaborator_cannot_open_or_save(self):
        viewer = User.objects.create_user("viewer", password="x")
        TripCollaborator.objects.create(trip=self.trip, user=viewer, permission="view")
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"cat_2": "10"}).status_code, 403)
        self.assertEqual(CategoryBudget.objects.count(), 0)

    def test_edit_collaborator_can_save(self):
        editor = User.objects.create_user("editor", password="x")
        TripCollaborator.objects.create(trip=self.trip, user=editor, permission="edit")
        self.client.force_login(editor)
        self.client.post(self.url, {"cat_0": "2000"})
        self.assertEqual(CategoryBudget.objects.get().category, "Accommodation")


@override_settings(**VIEW_SETTINGS)
class DashboardBudgetTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.trip = make_trip(self.owner)         # 5 days, started yesterday
        self.client.force_login(self.owner)
        self.today = timezone.localdate()

    def test_dashboard_shows_safe_to_spend_and_category_bars(self):
        CategoryBudget.objects.create(trip=self.trip, category="Food & Dining", amount=1000)
        Expense.objects.create(trip=self.trip, title="Dinner", amount=850, paid_by="Ravi",
                               category="Food & Dining", expense_date=self.today)
        resp = self.client.get(reverse("trip_dashboard", args=[self.trip.id]))
        self.assertEqual(resp.status_code, 200)
        ov = resp.context["overview"]
        self.assertEqual(ov["plan"]["status"], "ok")
        self.assertEqual(ov["plan"]["spent_today"], D("850"))
        self.assertEqual(ov["categories"]["bars"][0]["level"], "warning")
        self.assertContains(resp, "Safe to spend today")
        self.assertContains(resp, "Category budgets")

    def test_dashboard_without_budget_has_no_daily_card(self):
        self.trip.budget = 0
        self.trip.save()
        resp = self.client.get(reverse("trip_dashboard", args=[self.trip.id]))
        self.assertNotContains(resp, "Safe to spend today")

    def test_get_budget_alert_still_works(self):
        from .views import get_budget_alert
        self.assertIsNone(get_budget_alert(self.trip, D("100")))
        self.assertEqual(get_budget_alert(self.trip, D("4500"))["level"], "danger")
        self.trip.budget = 0
        self.assertIsNone(get_budget_alert(self.trip, D("4500")))
