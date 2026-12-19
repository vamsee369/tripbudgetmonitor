"""Shared trip checklist: the owner writes it, everyone on the trip confirms for themselves."""
import json
from datetime import date, timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.template import Context, Template
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import members as svc
from .models import ChecklistConfirmation, ChecklistItem, Trip, TripCollaborator
from .test_budgets import VIEW_SETTINGS


def post_json(client, url, data=None):
    return client.post(url, data=json.dumps(data or {}), content_type="application/json")


@override_settings(**VIEW_SETTINGS)
class ChecklistTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="pw")
        self.ravi = User.objects.create_user("ravi", password="pw")
        self.anil = User.objects.create_user("anil", password="pw")
        self.stranger = User.objects.create_user("stranger", password="pw")
        today = timezone.localdate()
        self.trip = Trip.objects.create(
            name="Goa", destination="Goa", start_date=today + timedelta(days=5),
            end_date=today + timedelta(days=8), budget=D("10000"), created_by=self.owner,
            participants=json.dumps(["Owner", "Ravi", "Anil"]),
        )
        svc.sync_members(self.trip)
        TripCollaborator.objects.create(trip=self.trip, user=self.ravi, permission="view")
        TripCollaborator.objects.create(trip=self.trip, user=self.anil, permission="edit")

    def u(self, name):
        return reverse(name, args=[self.trip.id])

    def add(self, title="Carry ID", **extra):
        self.client.force_login(self.owner)
        return post_json(self.client, self.u("checklist_item_add"), dict(title=title, **extra))

    # ── who may do what ───────────────────────────────────────────────────
    def test_only_the_creator_can_add_edit_delete(self):
        self.add()
        item = ChecklistItem.objects.get()
        for name in ("ravi", "anil", "stranger"):        # view / edit collaborators and an outsider
            self.client.force_login(User.objects.get(username=name))
            r = post_json(self.client, self.u("checklist_item_add"), {"title": "Sneaky"})
            self.assertEqual(r.status_code, 403, name)
            r = post_json(self.client, reverse("checklist_item_delete", args=[self.trip.id, item.id]))
            self.assertEqual(r.status_code, 403, name)
            r = post_json(self.client, reverse("checklist_item_edit", args=[self.trip.id, item.id]), {"title": "x"})
            self.assertEqual(r.status_code, 403, name)
        self.assertEqual(ChecklistItem.objects.count(), 1)

    def test_outsider_cannot_open_the_page_or_state(self):
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.u("trip_checklist")).status_code, 403)
        self.assertEqual(self.client.get(self.u("checklist_state")).status_code, 403)

    def test_everyone_on_the_trip_sees_the_same_list(self):
        self.add("Carry ID", category="docs", note="originals")
        for name in ("owner", "ravi", "anil"):
            self.client.force_login(User.objects.get(username=name))
            data = self.client.get(self.u("checklist_state")).json()
            self.assertEqual([i["title"] for i in data["items"]], ["Carry ID"], name)
            self.assertEqual(data["items"][0]["note"], "originals")
            self.assertEqual(data["can_manage"], name == "owner")
            self.assertTrue(data["can_confirm"])
            self.assertEqual(len(data["people"]), 3)

    # ── confirming ────────────────────────────────────────────────────────
    def test_each_person_confirms_for_themselves_only(self):
        self.add()
        item = ChecklistItem.objects.get()
        url = reverse("checklist_item_confirm", args=[self.trip.id, item.id])
        self.client.force_login(self.ravi)
        d = post_json(self.client, url, {"done": True}).json()
        self.assertTrue(d["items"][0]["mine"])
        self.assertEqual(d["items"][0]["count"], 1)
        # Anil has not confirmed
        self.client.force_login(self.anil)
        d = self.client.get(self.u("checklist_state")).json()
        self.assertFalse(d["items"][0]["mine"])
        self.assertEqual(d["items"][0]["count"], 1)
        self.assertEqual(ChecklistConfirmation.objects.get().user, self.ravi)

    def test_confirm_is_idempotent_and_can_be_undone(self):
        self.add()
        item = ChecklistItem.objects.get()
        url = reverse("checklist_item_confirm", args=[self.trip.id, item.id])
        self.client.force_login(self.ravi)
        post_json(self.client, url, {"done": True})
        post_json(self.client, url, {"done": True})
        self.assertEqual(ChecklistConfirmation.objects.count(), 1)
        d = post_json(self.client, url, {"done": False}).json()
        self.assertEqual(ChecklistConfirmation.objects.count(), 0)
        self.assertFalse(d["items"][0]["mine"])

    def test_a_stranger_cannot_confirm(self):
        self.add()
        item = ChecklistItem.objects.get()
        self.client.force_login(self.stranger)
        r = post_json(self.client, reverse("checklist_item_confirm", args=[self.trip.id, item.id]), {"done": True})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(ChecklistConfirmation.objects.count(), 0)

    def test_item_of_another_trip_is_a_404(self):
        other = Trip.objects.create(name="Other", destination="X", start_date=date.today(),
                                    end_date=date.today(), created_by=self.owner)
        foreign = ChecklistItem.objects.create(trip=other, title="Not yours")
        self.client.force_login(self.owner)
        r = post_json(self.client, reverse("checklist_item_delete", args=[self.trip.id, foreign.id]))
        self.assertEqual(r.status_code, 404)
        self.assertTrue(ChecklistItem.objects.filter(id=foreign.id).exists())

    def test_get_is_not_allowed_on_write_endpoints(self):
        self.add()
        item = ChecklistItem.objects.get()
        self.client.force_login(self.owner)
        for name, args in (("checklist_item_add", [self.trip.id]),
                           ("checklist_item_confirm", [self.trip.id, item.id]),
                           ("checklist_item_delete", [self.trip.id, item.id])):
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 405, name)

    # ── validation ────────────────────────────────────────────────────────
    def test_validation(self):
        self.assertEqual(self.add("   ").status_code, 400)
        self.assertEqual(self.add("x" * 121).status_code, 400)
        self.assertEqual(self.add("ok", note="n" * 201).status_code, 400)
        self.assertEqual(self.add("Carry ID").status_code, 200)
        self.assertEqual(self.add("carry   id").status_code, 400)          # duplicate, any case / spacing
        r = self.add("Bogus cat", category="nope")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(ChecklistItem.objects.get(title="Bogus cat").category, "other")

    def test_edit_keeps_confirmations_and_delete_removes_them(self):
        self.add("Carry ID")
        item = ChecklistItem.objects.get()
        self.client.force_login(self.ravi)
        post_json(self.client, reverse("checklist_item_confirm", args=[self.trip.id, item.id]), {"done": True})
        self.client.force_login(self.owner)
        d = post_json(self.client, reverse("checklist_item_edit", args=[self.trip.id, item.id]),
                      {"title": "Carry Aadhaar", "category": "docs", "note": ""}).json()
        self.assertEqual(d["items"][0]["title"], "Carry Aadhaar")
        self.assertEqual(d["items"][0]["count"], 1)
        d = post_json(self.client, reverse("checklist_item_delete", args=[self.trip.id, item.id])).json()
        self.assertEqual(d["items"], [])
        self.assertEqual(ChecklistConfirmation.objects.count(), 0)

    def test_item_limit(self):
        for i in range(60):
            ChecklistItem.objects.create(trip=self.trip, title=f"Item {i}", position=i)
        self.assertEqual(self.add("One too many").status_code, 400)

    # ── progress, page, nav button ────────────────────────────────────────
    def test_progress_numbers(self):
        self.add("A"); self.add("B")
        a, b = ChecklistItem.objects.order_by("id")
        for user, item in ((self.ravi, a), (self.ravi, b), (self.anil, a)):
            ChecklistConfirmation.objects.create(item=item, user=user)
        self.client.force_login(self.ravi)
        d = self.client.get(self.u("checklist_state")).json()
        self.assertEqual(d["team"]["done"], 3)
        self.assertEqual(d["team"]["total"], 6)               # 2 items x 3 people
        by_name = {p["name"]: p for p in d["people"]}
        self.assertEqual(by_name["ravi"]["done"], 2)
        self.assertEqual(by_name["anil"]["done"], 1)
        self.assertEqual(by_name["owner"]["done"], 0)
        self.assertTrue(d["people"][0]["is_owner"])           # owner listed first
        self.assertEqual(d["me"]["total"], 2 + 4)             # 2 items + 4 smart checks

    def test_page_renders_and_escapes_user_text(self):
        self.add("<script>alert(1)</script>")
        self.client.force_login(self.ravi)
        html = self.client.get(self.u("trip_checklist")).content.decode()
        self.assertIn('id="cl-initial"', html)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_nav_counts_what_is_waiting_on_me(self):
        self.add("A"); self.add("B")
        a = ChecklistItem.objects.get(title="A")
        ChecklistConfirmation.objects.create(item=a, user=self.ravi)
        self.client.force_login(self.ravi)
        d = self.client.get(reverse("checklist_nav")).json()
        self.assertEqual(d["trips"][0]["pending"], 1)
        self.assertEqual(d["pending_total"], 1)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(reverse("checklist_nav")).json()["trips"], [])
        self.client.logout()
        self.assertEqual(self.client.get(reverse("checklist_nav")).status_code, 302)

    def test_new_item_notifies_the_others_not_the_creator(self):
        from notifications.models import Notification
        self.add("Carry ID")
        kinds = lambda u: list(Notification.objects.filter(user=u).values_list("kind", flat=True))
        self.assertIn("checklist_item_added", kinds(self.ravi))
        self.assertIn("checklist_item_added", kinds(self.anil))
        self.assertNotIn("checklist_item_added", kinds(self.owner))

    def test_reminder_progress_uses_the_shared_list(self):
        from .views import _checklist_progress
        self.add("A"); self.add("B")
        a = ChecklistItem.objects.get(title="A")
        ChecklistConfirmation.objects.create(item=a, user=self.ravi)
        total_r, done_r = _checklist_progress(self.trip, self.ravi)
        total_a, done_a = _checklist_progress(self.trip, self.anil)
        self.assertEqual(total_r, total_a)
        self.assertEqual(done_r, done_a + 1)


@override_settings(**VIEW_SETTINGS)
class DateFormatTests(TestCase):
    def render(self, tpl, **ctx):
        return Template(tpl).render(Context(ctx))

    def test_plain_dates_print_day_first(self):
        d = date(2026, 12, 5)
        self.assertEqual(self.render("{{ d }}", d=d), "05/12/2026")        # not "Dec. 5, 2026" / 12/05/2026

    def test_edit_trip_inputs_get_iso_values(self):
        owner = User.objects.create_user("o", password="pw")
        trip = Trip.objects.create(name="T", destination="D", start_date=date(2026, 12, 5),
                                   end_date=date(2026, 12, 9), created_by=owner)
        self.client.force_login(owner)
        html = self.client.get(reverse("edit_trip", args=[trip.id])).content.decode()
        self.assertIn('value="2026-12-05"', html)
        self.assertIn('value="2026-12-09"', html)

    def test_pages_load_the_picker(self):
        owner = User.objects.create_user("o2", password="pw")
        self.client.force_login(owner)
        html = self.client.get(reverse("make_trip")).content.decode()
        self.assertIn("js/dates.js", html)
        self.assertIn("flatpickr.min.js", html)

    def test_forms_still_accept_both_orders(self):
        from django import forms
        class F(forms.Form):
            d = forms.DateField()
        self.assertEqual(F({"d": "18/12/2026"}).fields["d"].clean("18/12/2026"), date(2026, 12, 18))
        self.assertEqual(F({"d": "2026-12-18"}).fields["d"].clean("2026-12-18"), date(2026, 12, 18))
