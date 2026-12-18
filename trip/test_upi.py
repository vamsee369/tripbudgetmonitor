"""Tests for UPI links / QR, pending vs confirmed settlement payments and UPI IDs."""
import json
import sys
from datetime import timedelta
from decimal import Decimal as D
from unittest import mock

import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import members as svc
from .models import SettlementPayment, SplitBill, SplitEntry, Trip, TripCollaborator, TripMember
from .test_budgets import VIEW_SETTINGS
from .upi_utils import UpiError, build_app_links, build_upi_link, clean_utr, clean_vpa, format_amount, qr_svg
from .views import _trip_balances


class UpiUtilsTests(SimpleTestCase):
    def test_valid_ids_are_normalised(self):
        self.assertEqual(clean_vpa("  Ravi.K@OkICICI "), "ravi.k@okicici")
        self.assertEqual(clean_vpa("7013588201-2@ybl"), "7013588201-2@ybl")
        self.assertEqual(clean_vpa("a_b-c.d9@paytm"), "a_b-c.d9@paytm")

    def test_invalid_ids(self):
        for bad in ("", "ravi", "ravi@", "@bank", "ra vi@bank", "ravi@b", "ravi@bank.com",
                    "ravi@@bank", "javascript:alert(1)", "r" * 70 + "@bank", "ravi@1bank"):
            with self.assertRaises(UpiError, msg=bad):
                clean_vpa(bad)

    def test_link_format(self):
        link = build_upi_link("ravi@okicici", "Ravi Kumar", D("300"), "Goa trip settlement")
        self.assertEqual(
            link,
            "upi://pay?pa=ravi@okicici&pn=Ravi%20Kumar&am=300.00&cu=INR&tn=Goa%20trip%20settlement",
        )

    def test_amount_is_two_decimals_and_must_be_positive(self):
        self.assertEqual(format_amount("12.5"), "12.50")
        self.assertEqual(format_amount(D("0.005")), "0.01")
        for bad in (0, -5, "abc", "NaN"):
            with self.assertRaises(UpiError):
                format_amount(bad)

    def test_note_and_name_are_sanitised_and_encoded(self):
        link = build_upi_link("a@b1", "Ra&vi=<x>", 10, "Dinner & drinks!! " + "x" * 80)
        self.assertNotIn("<", link)
        self.assertEqual(link.count("&"), 4)                     # only our own separators
        tn = link.split("&tn=")[1]
        self.assertLessEqual(len(tn.replace("%20", " ")), 50)
        self.assertNotIn("!", tn)

    def test_blank_name_falls_back_to_the_id(self):
        self.assertIn("pn=ravi&", build_upi_link("ravi@okicici", "", 5))

    def test_utr_is_optional_and_must_be_12_digits(self):
        self.assertEqual(clean_utr(""), "")
        self.assertEqual(clean_utr(None), "")
        self.assertEqual(clean_utr(" 4012 3456 7890 "), "401234567890")
        for bad in ("12345", "1234567890123", "40123456789a", "T2412011234567890"):
            with self.assertRaises(UpiError, msg=bad):
                clean_utr(bad)

    def test_app_links_reuse_the_same_query(self):
        link = build_upi_link("ravi@okicici", "Ravi", D("300"), "Goa")
        apps = dict((k, u) for k, _, u in build_app_links(link))
        query = link.split("?", 1)[1]
        self.assertEqual(apps["gpay"], "gpay://upi/pay?" + query)
        self.assertEqual(apps["phonepe"], "phonepe://pay?" + query)
        self.assertEqual(apps["paytm"], "paytmmp://pay?" + query)

    def test_qr_is_an_svg(self):
        svg = qr_svg("upi://pay?pa=ravi@okicici&am=1.00")
        self.assertTrue(svg.lstrip().startswith("<svg"))

    def test_qr_degrades_gracefully_without_the_package(self):
        with mock.patch.dict(sys.modules, {"qrcode": None}):
            self.assertIsNone(qr_svg("x"))


def make_trip(owner, names=("Ravi", "Anil", "Meena"), name="Goa"):
    today = timezone.localdate()
    trip = Trip.objects.create(
        name=name, destination="Goa", start_date=today, end_date=today + timedelta(days=3),
        budget=D("5000"), created_by=owner, participants=json.dumps(list(names)),
    )
    svc.sync_members(trip)
    return trip


@override_settings(**VIEW_SETTINGS)
class SettlementFlowTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.trip = make_trip(self.owner)
        self.ravi_u = User.objects.create_user("ravi", password="x")
        self.anil_u = User.objects.create_user("anil", password="x")
        self.stranger = User.objects.create_user("stranger", password="x")
        svc.link_member(self.trip, self.trip.members.get(name="Ravi"), self.ravi_u)
        svc.link_member(self.trip, self.trip.members.get(name="Anil"), self.anil_u)
        TripCollaborator.objects.create(trip=self.trip, user=self.stranger, permission="view")
        TripMember.objects.filter(trip=self.trip, name="Ravi").update(upi_id="ravi@okicici")
        # Ravi paid 900 for dinner: Anil and Meena owe him 300 each.
        sp = SplitBill.objects.create(trip=self.trip, title="Dinner", total_amount=900, paid_by="Ravi")
        for person in ("Ravi", "Anil", "Meena"):
            SplitEntry.objects.create(split=sp, person=person, amount_owed=300)
        self.page = reverse("settlement", args=[self.trip.id])
        self.claim = reverse("settlement_claim_paid", args=[self.trip.id])

    def net(self):
        return _trip_balances(self.trip)[2]

    def as_user(self, user):
        self.client.force_login(user)
        return self.client

    def claim_as_anil(self, amount="300", to="Ravi"):
        self.as_user(self.anil_u)
        return self.client.post(self.claim, {"to_person": to, "amount": amount}, follow=True)

    # ── UPI links ────────────────────────────────────────────────────────────
    def test_payer_gets_a_upi_link_and_qr(self):
        resp = self.as_user(self.anil_u).get(self.page)
        self.assertContains(resp, "upi://pay?pa=ravi@okicici&amp;pn=Ravi&amp;am=300.00&amp;cu=INR")
        self.assertContains(resp, "Pay ₹300.00 with UPI")
        self.assertContains(resp, reverse("settlement_qr", args=[self.trip.id]) + "?from=Anil&amp;to=Ravi")

    def test_nobody_else_sees_the_upi_id(self):
        for user in (self.ravi_u, self.stranger, self.owner):
            resp = self.as_user(user).get(self.page)
            self.assertNotContains(resp, "upi://pay")
            self.assertNotContains(resp, "ravi@okicici")

    def test_missing_upi_id_shows_a_hint_instead(self):
        TripMember.objects.filter(trip=self.trip, name="Ravi").update(upi_id="")
        resp = self.as_user(self.anil_u).get(self.page)
        self.assertNotContains(resp, "upi://pay")
        self.assertContains(resp, "hasn't added a UPI ID yet")
        self.assertContains(resp, "I've paid")                       # cash payments still work

    # ── pending vs confirmed ────────────────────────────────────────────────
    def test_claim_creates_a_pending_payment_that_does_not_change_balances(self):
        self.claim_as_anil("300")
        pay = SettlementPayment.objects.get()
        self.assertEqual((pay.status, pay.from_person, pay.to_person, pay.amount),
                         ("pending", "Anil", "Ravi", D("300.00")))
        self.assertEqual(pay.marked_by, self.anil_u)
        self.assertEqual(self.net()["Anil"], D("-300.00"))
        resp = self.client.get(self.page)
        self.assertContains(resp, "Waiting for confirmation")
        self.assertContains(resp, "waiting for Ravi to confirm")
        self.assertNotContains(resp, "upi://pay")                    # nothing left to pay

    def test_claim_cannot_exceed_what_is_due_including_pending_claims(self):
        resp = self.claim_as_anil("400")
        self.assertContains(resp, "more than is due")
        self.assertEqual(SettlementPayment.objects.count(), 0)
        self.claim_as_anil("100")
        self.claim_as_anil("200")
        resp = self.claim_as_anil("1")
        self.assertContains(resp, "haven&#x27;t confirmed yet")
        self.assertEqual(SettlementPayment.objects.count(), 2)

    def test_claim_uses_the_logged_in_identity_not_a_posted_name(self):
        self.as_user(self.anil_u)
        self.client.post(self.claim, {"from_person": "Meena", "to_person": "Ravi", "amount": "300"})
        self.assertEqual(SettlementPayment.objects.get().from_person, "Anil")

    def test_unlinked_user_cannot_claim(self):
        resp = self.as_user(self.stranger).post(
            self.claim, {"to_person": "Ravi", "amount": "300"}, follow=True)
        self.assertContains(resp, "isn&#x27;t linked")
        self.assertEqual(SettlementPayment.objects.count(), 0)

    def test_receiver_confirms_and_balances_update(self):
        self.claim_as_anil()
        pay = SettlementPayment.objects.get()
        url = reverse("settlement_pending_action", args=[self.trip.id, pay.id])
        self.as_user(self.ravi_u).post(url, {"action": "confirm"})
        pay.refresh_from_db()
        self.assertEqual(pay.status, "confirmed")
        self.assertEqual(pay.confirmed_by, self.ravi_u)
        self.assertIsNotNone(pay.confirmed_at)
        self.assertNotIn("Anil", {k for k, v in self.net().items() if v != 0})
        self.assertEqual(self.net()["Meena"], D("-300.00"))

    def test_only_receiver_or_owner_can_confirm(self):
        self.claim_as_anil()
        pay = SettlementPayment.objects.get()
        url = reverse("settlement_pending_action", args=[self.trip.id, pay.id])
        for user in (self.anil_u, self.stranger):                    # payer can't self-confirm
            self.assertEqual(self.as_user(user).post(url, {"action": "confirm"}).status_code, 403)
        pay.refresh_from_db()
        self.assertEqual(pay.status, "pending")
        self.as_user(self.owner).post(url, {"action": "confirm"})
        pay.refresh_from_db()
        self.assertEqual(pay.status, "confirmed")

    def test_reject_removes_the_claim_and_the_debt_stays(self):
        self.claim_as_anil()
        pay = SettlementPayment.objects.get()
        url = reverse("settlement_pending_action", args=[self.trip.id, pay.id])
        self.as_user(self.ravi_u).post(url, {"action": "reject"})
        self.assertEqual(SettlementPayment.objects.count(), 0)
        self.assertEqual(self.net()["Anil"], D("-300.00"))

    def test_payer_can_withdraw_but_others_cannot(self):
        self.claim_as_anil()
        pay = SettlementPayment.objects.get()
        url = reverse("settlement_pending_action", args=[self.trip.id, pay.id])
        self.assertEqual(self.as_user(self.stranger).post(url, {"action": "withdraw"}).status_code, 403)
        self.assertEqual(self.as_user(self.ravi_u).post(url, {"action": "withdraw"}).status_code, 403)
        self.as_user(self.anil_u).post(url, {"action": "withdraw"})
        self.assertEqual(SettlementPayment.objects.count(), 0)

    def test_get_requests_change_nothing(self):
        self.claim_as_anil()
        pay = SettlementPayment.objects.get()
        url = reverse("settlement_pending_action", args=[self.trip.id, pay.id])
        self.as_user(self.ravi_u).get(url + "?action=confirm")
        pay.refresh_from_db()
        self.assertEqual(pay.status, "pending")

    def test_confirm_fails_cleanly_if_the_debt_was_already_settled(self):
        self.claim_as_anil()
        pay = SettlementPayment.objects.get()
        # the owner records the same payment manually in the meantime
        self.as_user(self.owner).post(reverse("mark_settlement_paid", args=[self.trip.id]),
                                      {"from_person": "Anil", "to_person": "Ravi", "amount": "300"})
        url = reverse("settlement_pending_action", args=[self.trip.id, pay.id])
        resp = self.as_user(self.ravi_u).post(url, {"action": "confirm"}, follow=True)
        self.assertContains(resp, "Couldn&#x27;t confirm")
        pay.refresh_from_db()
        self.assertEqual(pay.status, "pending")
        self.assertEqual(self.net()["Anil"], D("0.00"))               # not counted twice

    def test_manual_mark_paid_is_still_confirmed_immediately(self):
        self.as_user(self.owner).post(reverse("mark_settlement_paid", args=[self.trip.id]),
                                      {"from_person": "Meena", "to_person": "Ravi", "amount": "300"})
        self.assertEqual(SettlementPayment.objects.get().status, "confirmed")
        self.assertEqual(self.net()["Meena"], D("0.00"))

    def test_pending_payments_stay_out_of_the_activity_feed(self):
        self.claim_as_anil()
        resp = self.as_user(self.ravi_u).get(reverse("activity_feed", args=[self.trip.id]))
        self.assertFalse([a for a in resp.json()["activities"] if a["type"] == "settlement"])

    # ── QR endpoint ──────────────────────────────────────────────────────────
    def qr(self, user, **params):
        self.as_user(user)
        return self.client.get(reverse("settlement_qr", args=[self.trip.id]), params)

    # ── device-aware panel, return prompt, UTR ───────────────────────────────
    @staticmethod
    def with_linked_scripts(html):
        """The page's HTML plus the contents of the static page scripts it links to (page JS lives
        in cached files under static/js/, not inline)."""
        extra = ""
        for rel in re.findall(r'src="/static/(js/[^"?]+)', html):
            extra += (Path(settings.BASE_DIR) / "static" / rel).read_text()
        return html + extra

    def test_payer_page_has_app_buttons_copy_buttons_and_return_prompt(self):
        html = self.with_linked_scripts(self.as_user(self.anil_u).get(self.page).content.decode())
        for needle in ("gpay://upi/pay?", "phonepe://pay?", "paytmmp://pay?", "upi-return",
                       'data-copy="ravi@okicici"', 'data-copy="300.00"', "visibilitychange"):
            self.assertIn(needle, html, needle)

    def test_page_loader_ignores_upi_scheme_links(self):
        # Navigation feedback must not trigger for upi:// / gpay:// links (they leave the site for
        # another app; no page load follows). base.html only reacts to same-site http(s) links, and
        # the old full-screen overlay (which used to get stuck when the payer came back) is gone.
        html = self.with_linked_scripts(self.as_user(self.anil_u).get(self.page).content.decode())
        self.assertIn("js/shell.js", html)          # the shared navigation script is on the page...
        self.assertIn("u.protocol !== 'http:' && u.protocol !== 'https:'", html)   # ...and ignores non-http links
        self.assertNotIn('id="page-loader"', html)

    def test_nobody_else_gets_the_upi_id_or_app_links(self):
        for user in (self.ravi_u, self.stranger):
            html = self.as_user(user).get(self.page).content.decode()
            self.assertNotIn("gpay://upi/pay?", html)
            self.assertNotIn("pa=ravi", html)
            self.assertNotIn("ravi@okicici", html)

    def test_claim_saves_a_valid_utr_and_receiver_sees_it(self):
        self.as_user(self.anil_u)
        self.client.post(self.claim, {"to_person": "Ravi", "amount": "300", "utr": "4012 3456 7890"})
        pay = SettlementPayment.objects.get()
        self.assertEqual((pay.status, pay.utr), ("pending", "401234567890"))
        resp = self.as_user(self.ravi_u).get(reverse("my_balance", args=[self.trip.id]))
        self.assertContains(resp, "401234567890")
        self.assertContains(self.client.get(self.page), "401234567890")

    def test_claim_without_utr_still_works(self):
        self.claim_as_anil("300")
        self.assertEqual(SettlementPayment.objects.get().utr, "")

    def test_bad_utr_is_rejected_and_nothing_is_created(self):
        self.as_user(self.anil_u)
        resp = self.client.post(self.claim, {"to_person": "Ravi", "amount": "300", "utr": "abc"}, follow=True)
        self.assertContains(resp, "12 digits")
        self.assertEqual(SettlementPayment.objects.count(), 0)

    def test_same_utr_cannot_be_reused_on_a_trip(self):
        self.claim_as_anil("100")
        SettlementPayment.objects.update(utr="401234567890")
        self.as_user(self.anil_u)
        resp = self.client.post(self.claim, {"to_person": "Ravi", "amount": "100", "utr": "401234567890"}, follow=True)
        self.assertContains(resp, "already used")
        self.assertEqual(SettlementPayment.objects.count(), 1)

    def test_qr_for_the_payer(self):
        resp = self.qr(self.anil_u, **{"from": "Anil", "to": "Ravi"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "image/svg+xml")
        self.assertIn("no-store", resp["Cache-Control"])
        self.assertTrue(resp.content.lstrip().startswith(b"<svg"))

    def test_qr_is_not_available_to_outsiders_or_for_unknown_payments(self):
        self.assertEqual(self.qr(self.stranger, **{"from": "Anil", "to": "Ravi"}).status_code, 403)
        self.assertEqual(self.qr(self.anil_u, **{"from": "Meena", "to": "Ravi"}).status_code, 403)
        self.assertEqual(self.qr(self.anil_u, **{"from": "Anil", "to": "Meena"}).status_code, 404)
        self.assertEqual(self.qr(self.anil_u, **{"from": "x", "to": "y"}).status_code, 404)
        TripMember.objects.filter(trip=self.trip, name="Ravi").update(upi_id="")
        self.assertEqual(self.qr(self.anil_u, **{"from": "Anil", "to": "Ravi"}).status_code, 404)

    def test_qr_amount_drops_once_a_claim_is_pending(self):
        self.claim_as_anil("300")
        self.assertEqual(self.qr(self.anil_u, **{"from": "Anil", "to": "Ravi"}).status_code, 404)

    def test_qr_reports_503_when_the_library_is_missing(self):
        with mock.patch("trip.views.qr_svg", return_value=None):
            self.assertEqual(self.qr(self.anil_u, **{"from": "Anil", "to": "Ravi"}).status_code, 503)


@override_settings(**VIEW_SETTINGS)
class UpiIdTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.trip = make_trip(self.owner)
        self.anil_u = User.objects.create_user("anil", password="x")
        self.ravi_u = User.objects.create_user("ravi", password="x")
        self.anil = svc.link_member(self.trip, self.trip.members.get(name="Anil"), self.anil_u)
        svc.link_member(self.trip, self.trip.members.get(name="Ravi"), self.ravi_u)
        self.url = reverse("set_upi_id", args=[self.trip.id])

    def save(self, user, member, value, **extra):
        self.client.force_login(user)
        data = {"member_id": member.id, "upi_id": value}
        data.update(extra)
        return self.client.post(self.url, data, follow=True)

    def test_user_saves_own_id_lowercased(self):
        self.save(self.anil_u, self.anil, " Anil@OkAxis ")
        self.anil.refresh_from_db()
        self.assertEqual(self.anil.upi_id, "anil@okaxis")

    def test_invalid_id_is_rejected(self):
        resp = self.save(self.anil_u, self.anil, "not a upi id")
        self.assertContains(resp, "doesn&#x27;t look like a UPI ID")
        self.anil.refresh_from_db()
        self.assertEqual(self.anil.upi_id, "")

    def test_user_cannot_set_someone_elses_id(self):
        ravi = self.trip.members.get(name="Ravi")
        self.client.force_login(self.anil_u)
        resp = self.client.post(self.url, {"member_id": ravi.id, "upi_id": "evil@bank"})
        self.assertEqual(resp.status_code, 403)
        ravi.refresh_from_db()
        self.assertEqual(ravi.upi_id, "")

    def test_edit_collaborator_cannot_either_but_owner_can(self):
        editor = User.objects.create_user("editor", password="x")
        TripCollaborator.objects.create(trip=self.trip, user=editor, permission="edit")
        meena = self.trip.members.get(name="Meena")
        self.client.force_login(editor)
        self.assertEqual(self.client.post(self.url, {"member_id": meena.id, "upi_id": "m@bank"}).status_code, 403)
        self.save(self.owner, meena, "meena@okhdfc", next="manage_access")
        meena.refresh_from_db()
        self.assertEqual(meena.upi_id, "meena@okhdfc")

    def test_blank_clears_it(self):
        self.save(self.anil_u, self.anil, "anil@okaxis")
        self.save(self.anil_u, self.anil, "")
        self.anil.refresh_from_db()
        self.assertEqual(self.anil.upi_id, "")

    def test_apply_to_all_my_trips(self):
        other = make_trip(self.owner, ("Anil", "Zed"), name="Hampi")
        svc.link_member(other, other.members.get(name="Anil"), self.anil_u)
        self.save(self.anil_u, self.anil, "anil@okaxis", apply_all="on")
        self.assertEqual(other.members.get(name="Anil").upi_id, "anil@okaxis")
        self.assertEqual(other.members.get(name="Zed").upi_id, "")     # nobody else touched

    def test_linking_reuses_the_users_existing_upi_id(self):
        self.save(self.anil_u, self.anil, "anil@okaxis")
        other = make_trip(self.owner, ("Anil", "Zed"), name="Hampi")
        member = svc.link_member(other, other.members.get(name="Anil"), self.anil_u)
        self.assertEqual(member.upi_id, "anil@okaxis")

    def test_redirect_target_is_whitelisted(self):
        self.client.force_login(self.anil_u)
        resp = self.client.post(self.url, {"member_id": self.anil.id, "upi_id": "a@okaxis",
                                           "next": "https://evil.example"})
        self.assertRedirects(resp, reverse("my_balance", args=[self.trip.id]), fetch_redirect_response=False)

    def test_my_balance_shows_the_inbox_and_the_form(self):
        sp = SplitBill.objects.create(trip=self.trip, title="D", total_amount=600, paid_by="Ravi")
        for person in ("Ravi", "Anil"):
            SplitEntry.objects.create(split=sp, person=person, amount_owed=300)
        SettlementPayment.objects.create(trip=self.trip, from_person="Anil", to_person="Ravi",
                                         amount=300, status="pending", marked_by=self.anil_u)
        self.client.force_login(self.ravi_u)
        resp = self.client.get(reverse("my_balance", args=[self.trip.id]))
        self.assertContains(resp, "Waiting for your confirmation")
        self.assertContains(resp, "My UPI ID")
        self.client.force_login(self.anil_u)
        resp = self.client.get(reverse("my_balance", args=[self.trip.id]))
        self.assertContains(resp, "Waiting for them to confirm")
        self.assertNotContains(resp, "Waiting for your confirmation")

    def test_owner_sees_upi_form_on_manage_access(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("manage_access", args=[self.trip.id]))
        self.assertContains(resp, "Save UPI")
