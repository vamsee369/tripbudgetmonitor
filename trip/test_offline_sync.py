import json
import uuid
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Expense, Trip, TripCollaborator


def _item(trip, **over):
    base = {
        "client_uuid": str(uuid.uuid4()), "trip_id": trip.id, "title": "Tea", "amount": "40",
        "paid_by": "A", "category": "Food & Dining", "payment_mode": "Cash",
        "expense_date": date.today().isoformat(), "created_at": "2026-12-11T10:00:00.000Z",
    }
    base.update(over)
    return base


@override_settings(ALLOWED_HOSTS=["testserver"], SECURE_SSL_REDIRECT=False)
class OfflineSyncTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("owner", password="pw")
        self.trip = Trip.objects.create(
            name="T", destination="Ooty", start_date=date.today(), end_date=date.today(),
            participants=json.dumps(["A", "B"]), budget=1000, created_by=self.user,
        )
        self.client.login(username="owner", password="pw")
        self.url = reverse("sync_offline_expenses")

    def _post(self, items, client=None):
        return (client or self.client).post(
            self.url, data=json.dumps({"expenses": items}), content_type="application/json")

    def test_batch_saves_all_and_reports_each(self):
        items = [_item(self.trip, title=f"E{i}", amount=str(10 + i)) for i in range(3)]
        data = self._post(items).json()
        self.assertTrue(data["ok"])
        self.assertEqual([r["status"] for r in data["results"]], ["synced"] * 3)
        self.assertEqual(Expense.objects.filter(trip=self.trip).count(), 3)

    def test_resending_same_uuid_never_duplicates(self):
        it = _item(self.trip)
        self._post([it])
        again = self._post([it]).json()["results"][0]
        self.assertEqual(again["status"], "duplicate")
        self.assertEqual(Expense.objects.filter(trip=self.trip).count(), 1)

    def test_bad_record_does_not_block_good_ones(self):
        bad = _item(self.trip, amount="abc")
        good = _item(self.trip)
        res = self._post([bad, good]).json()["results"]
        self.assertEqual([r["status"] for r in res], ["rejected", "synced"])
        self.assertEqual(Expense.objects.count(), 1)

    def test_validation(self):
        for over in ({"title": ""}, {"amount": "-5"}, {"amount": "NaN"}, {"category": "Nope"},
                     {"payment_mode": "Barter"}, {"client_uuid": "not-a-uuid"}, {"trip_id": 99999}):
            res = self._post([_item(self.trip, **over)]).json()["results"][0]
            self.assertEqual(res["status"], "rejected", over)
        self.assertEqual(Expense.objects.count(), 0)

    def test_requires_login_and_answers_json_401(self):
        self.client.logout()
        resp = self._post([_item(self.trip)])
        self.assertEqual(resp.status_code, 401)           # not a 302 to the login page
        self.assertEqual(Expense.objects.count(), 0)

    def test_view_only_collaborator_cannot_sync(self):
        viewer = User.objects.create_user("viewer", password="pw")
        TripCollaborator.objects.create(trip=self.trip, user=viewer, permission="view")
        self.client.login(username="viewer", password="pw")
        res = self._post([_item(self.trip)]).json()["results"][0]
        self.assertEqual(res["status"], "rejected")
        self.assertEqual(Expense.objects.count(), 0)

    def test_offline_date_lands_on_spend_day(self):
        it = _item(self.trip, expense_date="", created_at="2026-01-05T20:00:00.000Z")  # 01:30 IST on the 6th
        self._post([it])
        self.assertEqual(Expense.objects.get().expense_date, date(2026, 1, 6))

    def test_rejects_non_post_malformed_and_oversized(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertEqual(self.client.post(self.url, data="{", content_type="application/json").status_code, 400)
        self.assertEqual(self._post([_item(self.trip)] * 101).status_code, 413)

    def test_ping_reports_auth_and_csrf(self):
        data = self.client.get(reverse("offline_sync_ping")).json()
        self.assertTrue(data["authenticated"])
        self.assertTrue(data["csrf"])
        self.client.logout()
        self.assertFalse(self.client.get(reverse("offline_sync_ping")).json()["authenticated"])

    def test_normal_add_expense_form_dedupes_on_client_uuid(self):
        cid = str(uuid.uuid4())
        form = {"title": "Lunch", "amount": "120", "paid_by": "A", "category": "Food & Dining",
                "payment_mode": "UPI", "client_uuid": cid}
        url = reverse("add_expense", args=[self.trip.id])
        self.assertEqual(self.client.post(url, form).status_code, 302)
        self.assertEqual(self.client.post(url, form).status_code, 302)   # retry after a lost reply
        self.assertEqual(Expense.objects.filter(trip=self.trip).count(), 1)

    def test_add_expense_page_renders_offline_hooks(self):
        html = self.client.get(reverse("add_expense", args=[self.trip.id])).content.decode()
        self.assertIn('name="client_uuid"', html)
        self.assertIn("You are currently offline", html)
