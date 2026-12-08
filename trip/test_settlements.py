from datetime import date
from decimal import Decimal as D
import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import SettlementPayment, SplitBill, Trip
from .settlement_utils import SplitError, allocate, build_split_entries


class AllocateTests(TestCase):
    def test_parts_always_sum_to_total(self):
        for total in ("100", "10", "0.05", "999.99", "1234.56"):
            for n in (2, 3, 7):
                self.assertEqual(sum(allocate(D(total), [D(1)] * n)), D(total))

    def test_payer_absorbs_odd_paisa(self):
        parts = allocate(D("100"), [D(1)] * 3, prefer_index=1)
        self.assertEqual(parts, [D("33.33"), D("33.34"), D("33.33")])

    def test_exact_must_match_total(self):
        with self.assertRaises(SplitError):
            build_split_entries("exact", D("500"), ["A", "B"], "A", {"A": "300", "B": "300"})

    def test_percentage_must_be_100(self):
        with self.assertRaises(SplitError):
            build_split_entries("percentage", D("500"), ["A", "B"], "A", {"A": "60", "B": "60"})

    def test_shares(self):
        rows = build_split_entries("shares", D("1000"), ["A", "B", "C"], "A", {"A": "1", "B": "2", "C": "2"})
        self.assertEqual([r[1] for r in rows], [D("200.00"), D("400.00"), D("400.00")])


@override_settings(ALLOWED_HOSTS=["testserver"], SECURE_SSL_REDIRECT=False)
class SettlementFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("owner", password="pw")
        self.trip = Trip.objects.create(
            name="T", destination="Goa", start_date=date.today(), end_date=date.today(),
            participants=json.dumps(["A", "B", "C", "D"]), budget=0, created_by=self.user,
        )
        self.client.login(username="owner", password="pw")

    def _split(self, title, total, paid_by, people, **extra):
        data = {"title": title, "total_amount": total, "paid_by": paid_by,
                "split_type": "equal", "people": people}
        data.update(extra)
        return self.client.post(reverse("split_bill", args=[self.trip.id]), data)

    def _net(self):
        resp = self.client.get(reverse("settlement", args=[self.trip.id]))
        return resp.context["net"], resp.context["transactions"]

    def test_multiple_splits_net_correctly(self):
        self._split("Hotel", "1000", "A", ["A", "B", "C", "D"])
        self._split("Cab", "450", "B", ["A", "B", "C"])
        net, tx = self._net()
        self.assertEqual(sum(net.values()), D("0.00"))
        self.assertEqual(net["A"], D("600.00"))
        self.assertEqual(net["B"], D("50.00"))
        self.assertEqual(net["C"], D("-400.00"))
        self.assertEqual(net["D"], D("-250.00"))

    def test_bad_exact_split_is_rejected_and_not_saved(self):
        resp = self._split("Dinner", "500", "A", ["A", "B"], split_type="exact",
                           exact_A="300", exact_B="300")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(SplitBill.objects.count(), 0)

    def test_duplicate_mark_paid_cannot_flip_debt(self):
        self._split("Hotel", "1000", "A", ["A", "B", "C", "D"])
        _, tx = self._net()
        t = tx[0]
        url = reverse("mark_settlement_paid", args=[self.trip.id])
        payload = {"from_person": t["from_person"], "to_person": t["to_person"], "amount": str(t["amount"])}
        self.client.post(url, payload)
        self.client.post(url, payload)          # double click / replay
        self.assertEqual(SettlementPayment.objects.count(), 1)
        net, _ = self._net()
        self.assertEqual(net[t["from_person"]], D("0.00"))

    def test_overpayment_rejected(self):
        self._split("Hotel", "1000", "A", ["A", "B", "C", "D"])
        url = reverse("mark_settlement_paid", args=[self.trip.id])
        self.client.post(url, {"from_person": "B", "to_person": "A", "amount": "9999"})
        self.assertEqual(SettlementPayment.objects.count(), 0)

    def test_renaming_participant_keeps_history(self):
        self._split("Hotel", "1000", "A", ["A", "B", "C", "D"])
        data = {"trip_name": "T", "destination": "Goa", "start_date": str(date.today()),
                "end_date": str(date.today()), "budget": "0"}
        for i, n in enumerate(["A", "Bobby", "C", "D"], 1):
            data[f"friend{i}"] = n
        self.client.post(reverse("edit_trip", args=[self.trip.id]), data)
        net, _ = self._net()
        self.assertIn("Bobby", net)
        self.assertNotIn("B", net)


@override_settings(ALLOWED_HOSTS=["testserver"], SECURE_SSL_REDIRECT=False)
class RealTripRegressionTests(TestCase):
    """The Borra Caves trip: two independent groups of friends."""
    NAMES = ["Vamsi", "Sai", "Aasha", "Nameesha", "Thanusree", "Keerthi", "Shiva", "Harsha", "Anvitha"]
    GROUP_A = ["Vamsi", "Sai", "Aasha", "Nameesha", "Thanusree", "Keerthi"]
    GROUP_B = ["Shiva", "Harsha", "Anvitha"]

    def setUp(self):
        self.user = User.objects.create_user("owner", password="pw")
        self.trip = Trip.objects.create(
            name="Borra", destination="Araku", start_date=date.today(), end_date=date.today(),
            participants=json.dumps(self.NAMES), budget=0, created_by=self.user,
        )
        self.client.login(username="owner", password="pw")
        url = reverse("split_bill", args=[self.trip.id])
        for title, total, payer, people in [
            ("kebab", "240", "Sai", self.GROUP_A),
            ("fries", "200", "Harsha", self.GROUP_B),
            ("food", "1490", "Nameesha", self.GROUP_A),
            ("lunch", "1000", "Harsha", self.GROUP_B),
        ]:
            self.client.post(url, {"title": title, "total_amount": total, "paid_by": payer,
                                   "split_type": "equal", "people": people})

    def test_splits_add_up_exactly(self):
        for s in SplitBill.objects.all():
            self.assertEqual(sum(e.amount_owed for e in s.entries.all()), s.total_amount)

    def test_groups_are_not_mixed(self):
        resp = self.client.get(reverse("settlement", args=[self.trip.id]))
        net, tx = resp.context["net"], resp.context["transactions"]
        self.assertEqual(sum(net.values()), D("0.00"))
        self.assertEqual(len(tx), 7)                       # 5 in group A + 2 in group B
        for t in tx:
            same_a = t["from_person"] in self.GROUP_A and t["to_person"] in self.GROUP_A
            same_b = t["from_person"] in self.GROUP_B and t["to_person"] in self.GROUP_B
            self.assertTrue(same_a or same_b, t)
        self.assertIn({"from_person": "Shiva", "to_person": "Harsha", "amount": D("400.00")}, tx)
