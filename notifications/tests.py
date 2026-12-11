import json
from datetime import timedelta
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from trip import members as svc
from trip.models import (CategoryBudget, Expense, SettlementPayment, SplitBill, SplitEntry,
                         Trip, TripCollaborator, TripMember)
from trip.test_budgets import VIEW_SETTINGS

from . import scheduler, services
from .models import Notification, NotificationPreference, PushSubscription

SETTINGS = dict(VIEW_SETTINGS, NOTIFICATIONS_PUSH_ASYNC=False, CRON_SECRET="s3cret",
                VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")


def make_trip(owner, **kw):
    today = timezone.localdate()
    defaults = dict(name="Goa", destination="Goa", start_date=today, end_date=today + timedelta(days=3),
                    budget=D("10000"), created_by=owner, participants=json.dumps(["Ravi", "Anil", "Meena"]))
    defaults.update(kw)
    trip = Trip.objects.create(**defaults)
    svc.sync_members(trip)
    return trip


def link(trip, name, user, perm="edit"):
    svc.link_member(trip, trip.members.get(name=name), user, perm)


def kinds_for(user):
    return list(Notification.objects.filter(user=user).values_list("kind", flat=True))


@override_settings(**SETTINGS)
class Base(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.anil = User.objects.create_user("anil", password="x")
        self.meena = User.objects.create_user("meena", password="x")
        self.trip = make_trip(self.owner)
        link(self.trip, "Ravi", self.owner)
        link(self.trip, "Anil", self.anil)
        link(self.trip, "Meena", self.meena, "view")


class ExpenseTests(Base):
    def post_expense(self, amount="500", title="Lunch"):
        self.client.force_login(self.anil)
        return self.client.post(reverse("add_expense", args=[self.trip.id]), {
            "title": title, "amount": amount, "paid_by": "Anil", "category": "Food & Dining",
            "payment_mode": "UPI"})

    def test_new_expense_notifies_others_not_actor(self):
        self.post_expense()
        self.assertIn("expense_added", kinds_for(self.owner))
        self.assertIn("expense_added", kinds_for(self.meena))
        self.assertNotIn("expense_added", kinds_for(self.anil))

    def test_large_expense_replaces_normal(self):
        self.post_expense("3000")
        self.assertEqual(kinds_for(self.owner).count("large_expense"), 1)
        self.assertNotIn("expense_added", kinds_for(self.owner))

    def test_duplicate_warns_actor_only(self):
        self.post_expense()
        self.post_expense()
        self.assertEqual(kinds_for(self.anil), ["duplicate_expense"])

    def test_budget_ladder_once_and_includes_actor(self):
        self.post_expense("2500")   # 25% large
        self.post_expense("4800", "Hotel")   # 73%
        self.assertEqual(kinds_for(self.anil).count("budget_threshold"), 1)
        self.post_expense("700", "Dinner")   # 80%
        self.post_expense("100", "Tea")      # still 80 -> no repeat
        n = Notification.objects.filter(user=self.anil, kind="budget_threshold")
        self.assertEqual(sorted(x.title[:3] for x in n), ["70%", "80%"])

    def test_category_budget_and_daily_limit(self):
        CategoryBudget.objects.create(trip=self.trip, category="Food & Dining", amount=D("1000"))
        self.trip.daily_limit = D("300"); self.trip.save()
        self.post_expense("950")
        self.assertIn("category_threshold", kinds_for(self.owner))
        self.assertIn("daily_limit_exceeded", kinds_for(self.owner))

    def test_offline_sync_notifies(self):
        self.client.force_login(self.anil)
        self.client.post(reverse("sync_offline_expense", args=[self.trip.id]), {
            "title": "Cab", "amount": "200", "paid_by": "Anil", "category": "Transport", "payment_mode": "Cash"})
        self.assertIn("synced from offline", Notification.objects.get(user=self.owner, kind="expense_added").body)


class PaymentTests(Base):
    def make_split(self):
        sp = SplitBill.objects.create(trip=self.trip, title="Dinner", total_amount=D("900"), paid_by="Meena")
        for p in ("Ravi", "Anil", "Meena"):
            SplitEntry.objects.create(split=sp, person=p, amount_owed=D("300"))
        return sp

    def test_split_created_view(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("split_bill", args=[self.trip.id]), {
            "title": "Dinner", "total_amount": "900", "paid_by": "Meena", "split_type": "equal",
            "people": ["Ravi", "Anil", "Meena"]})
        self.assertIn("split_created", kinds_for(self.anil))
        self.assertIn("split_created", kinds_for(self.meena))     # you're owed
        self.assertNotIn("split_created", kinds_for(self.owner))  # actor

    def test_claim_confirm_and_settled(self):
        self.make_split()
        self.client.force_login(self.anil)
        self.client.post(reverse("settlement_claim_paid", args=[self.trip.id]),
                         {"amount": "300", "to_person": "Meena"})
        self.assertIn("payment_claimed", kinds_for(self.meena))
        pay = SettlementPayment.objects.get(status="pending")
        self.client.force_login(self.meena)
        self.client.post(reverse("settlement_pending_action", args=[self.trip.id, pay.id]), {"action": "confirm"})
        self.assertIn("payment_confirmed", kinds_for(self.anil))
        self.client.force_login(self.owner)
        self.client.post(reverse("mark_settlement_paid", args=[self.trip.id]),
                         {"from_person": "Ravi", "to_person": "Meena", "amount": "300"})
        self.assertIn("payment_recorded", kinds_for(self.meena))
        self.assertIn("settled_up", kinds_for(self.anil))

    def test_reject_withdraw_revert(self):
        self.make_split()
        self.client.force_login(self.anil)
        self.client.post(reverse("settlement_claim_paid", args=[self.trip.id]), {"amount": "300", "to_person": "Meena"})
        pay = SettlementPayment.objects.get(status="pending")
        self.client.force_login(self.meena)
        self.client.post(reverse("settlement_pending_action", args=[self.trip.id, pay.id]), {"action": "reject"})
        self.assertIn("payment_rejected", kinds_for(self.anil))
        self.client.force_login(self.owner)
        self.client.post(reverse("mark_settlement_paid", args=[self.trip.id]),
                         {"from_person": "Ravi", "to_person": "Meena", "amount": "300"})
        p2 = SettlementPayment.objects.get()
        self.client.post(reverse("unmark_settlement_paid", args=[self.trip.id, p2.id]))
        self.assertIn("payment_reverted", kinds_for(self.meena))

    def test_upi_added_tells_debtors(self):
        self.make_split()
        m = self.trip.members.get(name="Meena")
        self.client.force_login(self.meena)
        self.client.post(reverse("set_upi_id", args=[self.trip.id]),
                         {"member_id": m.id, "upi_id": "meena@okaxis"})
        self.assertIn("upi_added", kinds_for(self.anil))


class AccessAndTripTests(Base):
    def test_access_flow(self):
        newbie = User.objects.create_user("newbie", password="x")
        self.client.force_login(self.owner)
        url = reverse("manage_access", args=[self.trip.id])
        self.client.post(url, {"action": "add", "username": "newbie", "permission": "view"})
        self.assertIn("access_granted", kinds_for(newbie))
        self.client.post(url, {"action": "add", "username": "newbie", "permission": "edit"})
        self.assertIn("access_changed", kinds_for(newbie))
        collab = TripCollaborator.objects.get(user=newbie)
        self.client.post(url, {"action": "remove", "collab_id": collab.id})
        # old trip notices are wiped, only the removal notice stays
        self.assertEqual(kinds_for(newbie), ["access_removed"])

    def test_trip_edit_and_budget_change(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("edit_trip", args=[self.trip.id]), {
            "trip_name": "Goa 2", "destination": "Goa", "start_date": str(self.trip.start_date),
            "end_date": str(self.trip.end_date), "budget": "12000",
            "friend1": "Ravi", "friend2": "Anil", "friend3": "Meena", "friend4": "Zoya"})
        self.assertIn("trip_updated", kinds_for(self.anil))
        self.assertIn("budget_changed", kinds_for(self.anil))
        self.assertIn("added Zoya", Notification.objects.get(user=self.anil, kind="trip_updated").body)

    def test_memory_links_and_join(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("memory_links_save", args=[self.trip.id]),
                         {"kind": ["photos"], "label": ["Day 1"], "url": ["https://drive.google.com/x"]})
        self.assertIn("memory_links_added", kinds_for(self.anil))
        self.client.post(reverse("memory_links_save", args=[self.trip.id]),   # unchanged -> silent
                         {"kind": ["photos"], "label": ["Day 1"], "url": ["https://drive.google.com/x"]})
        self.assertEqual(kinds_for(self.anil).count("memory_links_added"), 1)


class DeliveryTests(Base):
    def test_prefs_mute_quiet_and_dedupe(self):
        prefs = NotificationPreference.for_user(self.anil)
        prefs.categories = {"expenses": {"inapp": False, "push": False}}
        prefs.muted_trip_ids = []
        prefs.save()
        services.notify([self.anil], "expense_added", "x", trip=self.trip)
        self.assertEqual(Notification.objects.filter(user=self.anil).count(), 0)
        prefs.muted_trip_ids = [self.trip.id]; prefs.categories = {}; prefs.save()
        services.notify([self.anil], "expense_added", "x", trip=self.trip)
        self.assertEqual(Notification.objects.filter(user=self.anil).count(), 0)
        prefs.muted_trip_ids = []; prefs.save()
        for _ in range(2):
            services.notify([self.anil], "daily_summary", "x", dedupe_key="k1")
        self.assertEqual(Notification.objects.filter(user=self.anil).count(), 1)

    def test_inapp_off_still_dedupes_push_only(self):
        prefs = NotificationPreference.for_user(self.anil)
        prefs.categories = {"reminders": {"inapp": False, "push": True}}; prefs.save()
        for _ in range(2):
            services.notify([self.anil], "daily_summary", "x", dedupe_key="k2")
        rows = Notification.objects.filter(user=self.anil)
        self.assertEqual((rows.count(), rows[0].in_inbox), (1, False))

    def test_unsafe_url_dropped(self):
        n = services.notify([self.anil], "welcome", "x", url="https://evil.com")[0]
        self.assertEqual(n.url, "")
        n = services.notify([self.anil], "welcome", "y", url="//evil.com", dedupe_key="a")[0]
        self.assertEqual(n.url, "")

    def test_push_sent_and_dead_endpoint_removed(self):
        PushSubscription.objects.create(user=self.anil, endpoint="https://push.example/1", p256dh="k", auth="a")
        with override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv"), \
                mock.patch("pywebpush.webpush") as wp:
            services.notify([self.anil], "welcome", "Hi", "there", url="/notifications/")
            self.assertEqual(wp.call_count, 1)
            self.assertEqual(json.loads(wp.call_args.kwargs["data"])["title"], "Hi")
            self.assertIsNotNone(Notification.objects.get(user=self.anil).pushed_at)

            from pywebpush import WebPushException
            resp = mock.Mock(status_code=410)
            wp.side_effect = WebPushException("gone", response=resp)
            services.notify([self.anil], "welcome", "Again", dedupe_key="z")
        self.assertEqual(PushSubscription.objects.count(), 0)

    def test_quiet_hours_block_push(self):
        PushSubscription.objects.create(user=self.anil, endpoint="https://push.example/2", p256dh="k", auth="a")
        prefs = NotificationPreference.for_user(self.anil)
        now = timezone.localtime()
        prefs.quiet_start = (now - timedelta(hours=1)).time()
        prefs.quiet_end = (now + timedelta(hours=1)).time()
        prefs.save()
        with override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv"), \
                mock.patch("pywebpush.webpush") as wp:
            services.notify([self.anil], "welcome", "Hi")
            wp.assert_not_called()
        self.assertEqual(Notification.objects.filter(user=self.anil).count(), 1)

    def test_inr_format(self):
        self.assertEqual(services.inr(1234567), "₹12,34,567")
        self.assertEqual(services.inr("250.50"), "₹250.50")
        self.assertEqual(services.inr(999), "₹999")

    def test_hook_failure_never_breaks_request(self):
        self.client.force_login(self.anil)
        with mock.patch("notifications.events.notify", side_effect=RuntimeError("boom")):
            r = self.client.post(reverse("add_expense", args=[self.trip.id]), {
                "title": "A", "amount": "10", "paid_by": "Anil", "category": "Other", "payment_mode": "Cash"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Expense.objects.count(), 1)


class ApiTests(Base):
    def test_inbox_api_isolation_and_read(self):
        n = services.notify([self.anil], "welcome", "mine")[0]
        services.notify([self.owner], "welcome", "theirs")
        self.client.force_login(self.anil)
        data = self.client.get(reverse("notifications:api_list")).json()
        self.assertEqual([i["title"] for i in data["items"]], ["mine"])
        self.assertEqual(data["unread"], 1)
        self.client.force_login(self.owner)
        r = self.client.get(reverse("notifications:go", args=[n.id]))
        self.assertEqual(r.status_code, 404)
        self.client.force_login(self.anil)
        self.assertEqual(self.client.get(reverse("notifications:go", args=[n.id])).status_code, 302)
        self.assertEqual(self.client.get(reverse("notifications:api_state")).json()["unread"], 0)

    def test_pages_render(self):
        services.notify([self.anil], "welcome", "<b>x</b>")
        self.client.force_login(self.anil)
        html = self.client.get(reverse("notifications:inbox")).content.decode()
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", html)
        for name in ("settings", "inbox"):
            self.assertEqual(self.client.get(reverse(f"notifications:{name}")).status_code, 200)

    def test_settings_save(self):
        self.client.force_login(self.anil)
        self.client.post(reverse("notifications:settings"), {
            "push_enabled": "on", "budget__inapp": "on", "muted": [str(self.trip.id)],
            "quiet_on": "on", "quiet_start": "22:00", "quiet_end": "07:00"})
        p = NotificationPreference.objects.get(user=self.anil)
        self.assertFalse(p.channel_on("expenses", "inapp"))
        self.assertTrue(p.channel_on("budget", "inapp"))
        self.assertFalse(p.channel_on("budget", "push"))
        self.assertEqual(p.muted_trip_ids, [self.trip.id])
        self.assertIsNotNone(p.quiet_start)

    def test_subscribe_validation_and_move(self):
        self.client.force_login(self.anil)
        url = reverse("notifications:api_subscribe")
        bad = self.client.post(url, json.dumps({"endpoint": "http://x", "keys": {"p256dh": "a", "auth": "b"}}),
                               content_type="application/json")
        self.assertEqual(bad.status_code, 400)
        body = json.dumps({"endpoint": "https://push.example/9", "keys": {"p256dh": "a", "auth": "b"}})
        self.client.post(url, body, content_type="application/json")
        self.client.force_login(self.owner)
        self.client.post(url, body, content_type="application/json")
        self.assertEqual(PushSubscription.objects.get().user, self.owner)

    def test_csrf_enforced(self):
        from django.test import Client
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.anil)
        self.assertEqual(c.post(reverse("notifications:api_read"), "{}", content_type="application/json").status_code, 403)

    def test_cron_auth(self):
        url = reverse("notifications:cron_run")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(url, {"key": "nope"}).status_code, 404)
        self.assertEqual(self.client.get(url, {"key": "s3cret"}).status_code, 200)
        self.assertEqual(self.client.get(url, HTTP_AUTHORIZATION="Bearer s3cret").status_code, 200)
        with override_settings(CRON_SECRET=""):
            self.assertEqual(self.client.get(url, {"key": ""}).status_code, 404)

    def test_bell_script_injected_once(self):
        self.client.force_login(self.anil)
        html = self.client.get(reverse("home")).content.decode()
        self.assertEqual(html.count("notifications.js"), 1)
        html = self.client.get(reverse("notifications:inbox")).content.decode()
        self.assertEqual(html.count("notifications.js"), 1)
        self.client.logout()
        self.assertNotIn("notifications.js", self.client.get(reverse("home")).content.decode())

    def test_signup_welcome(self):
        self.client.post(reverse("signup"), {"username": "fresh", "password": "pw12345!", "password2": "pw12345!"})
        self.assertEqual(kinds_for(User.objects.get(username="fresh")), ["welcome"])


class SchedulerTests(Base):
    def at(self, hour, day=None):
        d = day or timezone.localdate()
        return timezone.make_aware(timezone.datetime(d.year, d.month, d.day, hour, 5))

    def test_morning_brief_once_and_not_before_8(self):
        scheduler.run(self.at(6))
        self.assertEqual(kinds_for(self.anil), [])
        scheduler.run(self.at(9)); scheduler.run(self.at(10))
        self.assertEqual(kinds_for(self.anil).count("trip_day_brief"), 1)

    def test_countdown_and_checklist(self):
        self.trip.start_date = timezone.localdate() + timedelta(days=2)
        self.trip.end_date = self.trip.start_date + timedelta(days=2)
        self.trip.save()
        scheduler.run(self.at(9))
        self.assertIn("checklist_reminder", kinds_for(self.anil))
        self.trip.start_date = timezone.localdate() + timedelta(days=1); self.trip.save()
        scheduler.run(self.at(9))
        self.assertIn("trip_starting", kinds_for(self.anil))

    def test_last_day_and_ended_and_dues(self):
        today = timezone.localdate()
        self.trip.start_date = today - timedelta(days=2); self.trip.end_date = today; self.trip.save()
        scheduler.run(self.at(9))
        self.assertIn("trip_ending", kinds_for(self.anil))
        sp = SplitBill.objects.create(trip=self.trip, title="D", total_amount=D("600"), paid_by="Meena")
        SplitEntry.objects.create(split=sp, person="Anil", amount_owed=D("300"))
        SplitEntry.objects.create(split=sp, person="Meena", amount_owed=D("300"))
        later = today + timedelta(days=1)
        scheduler.run(self.at(9, later))
        self.assertIn("trip_ended", kinds_for(self.anil))
        self.assertIn("dues_reminder", kinds_for(self.anil))
        self.assertNotIn("dues_reminder", kinds_for(self.meena))
        scheduler.run(self.at(11, later))
        self.assertEqual(kinds_for(self.anil).count("dues_reminder"), 1)

    def test_evening_summary_and_nudge(self):
        scheduler.run(self.at(21))
        self.assertIn("no_expense_today", kinds_for(self.anil))
        self.assertNotIn("no_expense_today", kinds_for(self.meena))     # view-only
        Expense.objects.create(trip=self.trip, title="x", amount=D("100"), paid_by="Anil", category="Other")
        scheduler.run(self.at(21))
        self.assertIn("daily_summary", kinds_for(self.meena))

    def test_birthday_surprise(self):
        today = timezone.localdate()
        self.trip.member_birthdays = json.dumps({"Anil": (today + timedelta(days=1)).strftime("%m-%d")})
        self.trip.end_date = today + timedelta(days=3); self.trip.save()
        scheduler.run(self.at(9))
        self.assertIn("birthday_eve", kinds_for(self.meena))
        self.assertNotIn("birthday_eve", kinds_for(self.anil))          # it's a surprise

    def test_pending_claim_and_recurring(self):
        pay = SettlementPayment.objects.create(trip=self.trip, from_person="Anil", to_person="Meena",
                                               amount=D("50"), status="pending")
        SettlementPayment.objects.filter(pk=pay.pk).update(created_at=timezone.now() - timedelta(days=2))
        Expense.objects.create(trip=self.trip, title="Hotel", amount=D("100"), paid_by="Anil", category="Other",
                               is_recurring=True, recurrence_type="daily",
                               expense_date=timezone.localdate() - timedelta(days=1))
        scheduler.run(self.at(9))
        self.assertIn("pending_reminder", kinds_for(self.meena))
        self.assertIn("recurring_due", kinds_for(self.anil))
        self.assertNotIn("recurring_due", kinds_for(self.meena))

    def test_budget_pace_and_invite(self):
        today = timezone.localdate()
        self.trip.start_date = today - timedelta(days=1); self.trip.end_date = today + timedelta(days=8)
        self.trip.budget = D("10000"); self.trip.save()
        Expense.objects.create(trip=self.trip, title="x", amount=D("4000"), paid_by="Anil", category="Other",
                               expense_date=today - timedelta(days=1))
        scheduler.run(self.at(21))
        self.assertIn("budget_projection", kinds_for(self.anil))
