"""Tests for TripMember, linking (username / email / share link) and the personal balance view."""
import json
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import members as svc
from .models import (
    Expense, SettlementPayment, SplitBill, SplitEntry, Trip, TripCollaborator,
    TripInvite, TripMember,
)
from .test_budgets import VIEW_SETTINGS


def make_trip(owner, names=("Ravi", "Anil", "Meena")):
    today = timezone.localdate()
    trip = Trip.objects.create(
        name="Goa", destination="Goa", start_date=today, end_date=today + timedelta(days=3),
        budget=D("5000"), created_by=owner, participants=json.dumps(list(names)),
    )
    svc.sync_members(trip)
    return trip


def add_split(trip, payer, shares, title="Dinner"):
    total = sum(shares.values())
    sp = SplitBill.objects.create(trip=trip, title=title, total_amount=total, paid_by=payer)
    for person, amount in shares.items():
        SplitEntry.objects.create(split=sp, person=person, amount_owed=amount)
    return sp


class SyncAndRenameTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.trip = make_trip(self.owner)

    def names(self):
        return list(self.trip.members.values_list("name", flat=True))

    def test_sync_creates_in_order_and_is_idempotent(self):
        self.assertEqual(self.names(), ["Ravi", "Anil", "Meena"])
        svc.sync_members(self.trip)
        self.assertEqual(self.trip.members.count(), 3)

    def test_sync_adds_and_removes(self):
        self.trip.participants = json.dumps(["Ravi", "", "Meena", "Zoya", "ravi"])  # blank + case-duplicate
        self.trip.save()
        svc.sync_members(self.trip)
        self.assertEqual(self.names(), ["Ravi", "Meena", "Zoya"])

    def test_ensure_members_heals_old_trips(self):
        TripMember.objects.filter(trip=self.trip).delete()
        svc.ensure_members(self.trip)
        self.assertEqual(self.trip.members.count(), 3)

    def test_rename_everywhere_and_keeps_link(self):
        friend = User.objects.create_user("ravi_login", password="x")
        svc.link_member(self.trip, self.trip.members.get(name="Ravi"), friend)
        add_split(self.trip, "Ravi", {"Ravi": D("100"), "Anil": D("100")})
        Expense.objects.create(trip=self.trip, title="Taxi", amount=50, paid_by="Ravi")
        SettlementPayment.objects.create(trip=self.trip, from_person="Anil", to_person="Ravi", amount=10)

        svc.apply_renames(self.trip, [("Ravi", "Ravindra")])

        m = self.trip.members.get(name="Ravindra")
        self.assertEqual(m.user, friend)
        self.assertEqual(SplitBill.objects.get().paid_by, "Ravindra")
        self.assertTrue(SplitEntry.objects.filter(person="Ravindra").exists())
        self.assertEqual(Expense.objects.get().paid_by, "Ravindra")
        self.assertEqual(SettlementPayment.objects.get().to_person, "Ravindra")

    def test_swapping_two_names_does_not_collide(self):
        svc.link_member(self.trip, self.trip.members.get(name="Ravi"), User.objects.create_user("u1", password="x"))
        add_split(self.trip, "Ravi", {"Ravi": D("60"), "Anil": D("40")})
        svc.apply_renames(self.trip, [("Ravi", "Anil"), ("Anil", "Ravi")])
        self.assertEqual(SplitBill.objects.get().paid_by, "Anil")
        self.assertEqual(self.trip.members.get(name="Anil").user.username, "u1")
        owed = {e.person: e.amount_owed for e in SplitEntry.objects.all()}
        self.assertEqual(owed, {"Anil": D("60.00"), "Ravi": D("40.00")})


@override_settings(**VIEW_SETTINGS)
class EditTripFormTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.trip = make_trip(self.owner, ("Ravi", "Anil"))
        self.client.force_login(self.owner)
        self.url = reverse("edit_trip", args=[self.trip.id])

    def post(self, names):
        data = {"trip_name": "Goa", "destination": "Goa", "start_date": "2026-12-01",
                "end_date": "2026-12-05", "budget": "5000"}
        for i in range(1, 16):
            data[f"friend{i}"] = names[i - 1] if i <= len(names) else ""
        return self.client.post(self.url, data)

    def test_make_trip_creates_members(self):
        self.client.post(reverse("make_trip"), {
            "trip_name": "Hampi", "destination": "Hampi", "start_date": "2026-12-01",
            "end_date": "2026-12-03", "budget": "1000", "friend1": "A", "friend2": "B"})
        t = Trip.objects.get(name="Hampi")
        self.assertEqual(list(t.members.values_list("name", flat=True)), ["A", "B"])

    def test_rename_via_form_keeps_user_link_and_data(self):
        friend = User.objects.create_user("f", password="x")
        svc.link_member(self.trip, self.trip.members.get(name="Anil"), friend)
        add_split(self.trip, "Anil", {"Ravi": D("50"), "Anil": D("50")})
        self.post(["Ravi", "Anil Kumar"])
        self.assertEqual(self.trip.members.get(name="Anil Kumar").user, friend)
        self.assertEqual(SplitBill.objects.get().paid_by, "Anil Kumar")

    def test_removing_a_person_removes_the_member_and_adding_one_creates_it(self):
        self.post(["Ravi", "", "Zoya"])
        self.assertEqual(sorted(self.trip.members.values_list("name", flat=True)), ["Ravi", "Zoya"])

    def test_duplicate_names_are_refused(self):
        resp = self.post(["Ravi", "ravi"])
        self.assertContains(resp, "same name")
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.get_participants(), ["Ravi", "Anil"])


class FindUserAndLinkTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.trip = make_trip(self.owner)
        self.ravi = User.objects.create_user("ravi", email="Ravi@Example.com", password="x")

    def test_find_by_username_and_email(self):
        self.assertEqual(svc.find_user("ravi"), self.ravi)
        self.assertEqual(svc.find_user("RAVI"), self.ravi)
        self.assertEqual(svc.find_user("ravi@example.com"), self.ravi)

    def test_find_errors(self):
        for bad in ("", "nobody", "x@y.com"):
            with self.assertRaises(svc.MemberError):
                svc.find_user(bad)
        User.objects.create_user("ravi2", email="ravi@example.com", password="x")
        with self.assertRaisesMessage(svc.MemberError, "More than one"):
            svc.find_user("ravi@example.com")

    def test_link_grants_view_access_and_never_downgrades(self):
        m = self.trip.members.get(name="Ravi")
        svc.link_member(self.trip, m, self.ravi, "view")
        self.assertEqual(TripCollaborator.objects.get(user=self.ravi).permission, "view")

        anil = self.trip.members.get(name="Anil")
        editor = User.objects.create_user("editor", password="x")
        TripCollaborator.objects.create(trip=self.trip, user=editor, permission="edit")
        svc.link_member(self.trip, anil, editor, "view")
        self.assertEqual(TripCollaborator.objects.get(user=editor).permission, "edit")

    def test_owner_gets_no_collaborator_row(self):
        svc.link_member(self.trip, self.trip.members.get(name="Ravi"), self.owner)
        self.assertFalse(TripCollaborator.objects.filter(user=self.owner).exists())

    def test_one_member_per_user_and_one_user_per_member(self):
        svc.link_member(self.trip, self.trip.members.get(name="Ravi"), self.ravi)
        with self.assertRaisesMessage(svc.MemberError, "already linked to Ravi"):
            svc.link_member(self.trip, self.trip.members.get(name="Anil"), self.ravi)
        other = User.objects.create_user("other", password="x")
        with self.assertRaisesMessage(svc.MemberError, "already linked to @ravi"):
            svc.link_member(self.trip, self.trip.members.get(name="Ravi"), other)

    def test_unlink(self):
        m = self.trip.members.get(name="Ravi")
        svc.link_member(self.trip, m, self.ravi)
        svc.unlink_member(m)
        m.refresh_from_db()
        self.assertIsNone(m.user)


@override_settings(**VIEW_SETTINGS)
class ManageAccessTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.trip = make_trip(self.owner)
        self.ravi = User.objects.create_user("ravi", email="ravi@example.com", password="x")
        self.url = reverse("manage_access", args=[self.trip.id])
        self.client.force_login(self.owner)

    def post(self, **data):
        return self.client.post(self.url, data, follow=True)

    def test_only_owner_can_open(self):
        self.client.force_login(self.ravi)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        editor = User.objects.create_user("ed", password="x")
        TripCollaborator.objects.create(trip=self.trip, user=editor, permission="edit")
        self.client.force_login(editor)
        self.assertEqual(self.client.post(self.url, {"action": "create_invite"}).status_code, 403)

    def test_page_lists_members_even_for_pre_existing_trips(self):
        TripMember.objects.all().delete()
        resp = self.client.get(self.url)
        self.assertContains(resp, "Who is who?")
        self.assertEqual(self.trip.members.count(), 3)

    def test_add_collaborator_by_email(self):
        self.post(action="add", username="ravi@example.com", permission="edit")
        self.assertEqual(TripCollaborator.objects.get(user=self.ravi).permission, "edit")

    def test_cannot_add_owner_or_stranger(self):
        resp = self.post(action="add", username="owner")
        self.assertContains(resp, "already own")
        resp = self.post(action="add", username="ghost")
        self.assertContains(resp, "No user")

    def test_link_member_by_username_and_by_email(self):
        m = self.trip.members.get(name="Ravi")
        self.post(action="link_member", member_id=m.id, identifier="ravi", permission="view")
        m.refresh_from_db()
        self.assertEqual(m.user, self.ravi)
        self.assertTrue(TripCollaborator.objects.filter(user=self.ravi, trip=self.trip).exists())

        anil = self.trip.members.get(name="Anil")
        u2 = User.objects.create_user("u2", email="u2@example.com", password="x")
        self.post(action="link_member", member_id=anil.id, identifier="u2@example.com")
        anil.refresh_from_db()
        self.assertEqual(anil.user, u2)

    def test_this_is_me(self):
        m = self.trip.members.get(name="Meena")
        self.post(action="link_member", member_id=m.id, identifier="")
        m.refresh_from_db()
        self.assertEqual(m.user, self.owner)

    def test_cannot_link_a_member_of_another_trip(self):
        other_trip = make_trip(self.owner, ("Zed",))
        zed = other_trip.members.get()
        resp = self.client.post(self.url, {"action": "link_member", "member_id": zed.id, "identifier": "ravi"})
        self.assertEqual(resp.status_code, 404)

    def test_unlink_and_remove_access_unlinks(self):
        m = self.trip.members.get(name="Ravi")
        svc.link_member(self.trip, m, self.ravi)
        self.post(action="unlink_member", member_id=m.id)
        m.refresh_from_db()
        self.assertIsNone(m.user)

        svc.link_member(self.trip, m, self.ravi)
        collab = TripCollaborator.objects.get(user=self.ravi)
        self.post(action="remove", collab_id=collab.id)
        m.refresh_from_db()
        self.assertIsNone(m.user)
        self.assertFalse(TripCollaborator.objects.filter(user=self.ravi).exists())

    def test_create_and_revoke_invite(self):
        self.post(action="create_invite", permission="edit", expiry="30")
        inv = TripInvite.objects.get()
        self.assertEqual(inv.permission, "edit")
        self.assertTrue(inv.is_usable)
        self.assertGreater(inv.expires_at, timezone.now() + timedelta(days=29))
        resp = self.client.get(self.url)
        self.assertContains(resp, f"/join/{inv.token}/")
        self.post(action="revoke_invite", invite_id=inv.id)
        inv.refresh_from_db()
        self.assertFalse(inv.is_usable)

    def test_never_expiring_invite_and_cap(self):
        self.post(action="create_invite", expiry="never")
        self.assertIsNone(TripInvite.objects.get().expires_at)
        for _ in range(6):
            self.post(action="create_invite", expiry="7")
        self.assertEqual(TripInvite.objects.count(), 5)


@override_settings(**VIEW_SETTINGS)
class JoinTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.trip = make_trip(self.owner)
        self.invite = TripInvite.objects.create(trip=self.trip, created_by=self.owner, permission="view")
        self.url = reverse("join_trip", args=[self.invite.token])
        self.friend = User.objects.create_user("friend", password="x")

    def test_anonymous_is_sent_to_login_and_back(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/accounts/login/", resp["Location"])
        self.assertIn("next=", resp["Location"])

    def test_page_lists_only_free_names(self):
        svc.link_member(self.trip, self.trip.members.get(name="Anil"), User.objects.create_user("a", password="x"))
        self.client.force_login(self.friend)
        resp = self.client.get(self.url)
        self.assertContains(resp, "I'm Ravi")
        self.assertNotContains(resp, "I'm Anil")

    def test_claiming_a_name_links_and_grants_access(self):
        self.client.force_login(self.friend)
        member = self.trip.members.get(name="Meena")
        resp = self.client.post(self.url, {"member_id": member.id})
        self.assertRedirects(resp, reverse("my_balance", args=[self.trip.id]))
        member.refresh_from_db()
        self.assertEqual(member.user, self.friend)
        self.assertEqual(TripCollaborator.objects.get(user=self.friend).permission, "view")
        self.assertEqual(self.client.get(reverse("trip_dashboard", args=[self.trip.id])).status_code, 200)

    def test_invite_permission_is_applied(self):
        self.invite.permission = "edit"
        self.invite.save()
        self.client.force_login(self.friend)
        self.client.post(self.url, {"member_id": self.trip.members.get(name="Ravi").id})
        self.assertEqual(TripCollaborator.objects.get(user=self.friend).permission, "edit")

    def test_name_cannot_be_claimed_twice(self):
        member = self.trip.members.get(name="Meena")
        svc.link_member(self.trip, member, User.objects.create_user("first", password="x"))
        self.client.force_login(self.friend)
        resp = self.client.post(self.url, {"member_id": member.id}, follow=True)
        self.assertContains(resp, "already linked")
        member.refresh_from_db()
        self.assertEqual(member.user.username, "first")
        self.assertFalse(TripCollaborator.objects.filter(user=self.friend).exists())

    def test_just_open_the_trip(self):
        self.client.force_login(self.friend)
        resp = self.client.post(self.url, {"member_id": "none"})
        self.assertRedirects(resp, reverse("trip_dashboard", args=[self.trip.id]))
        self.assertTrue(TripCollaborator.objects.filter(user=self.friend).exists())
        self.assertFalse(self.trip.members.filter(user=self.friend).exists())

    def test_revoked_expired_and_unknown_links_are_dead(self):
        self.client.force_login(self.friend)
        self.invite.is_active = False
        self.invite.save()
        self.assertEqual(self.client.get(self.url).status_code, 410)
        self.invite.is_active = True
        self.invite.expires_at = timezone.now() - timedelta(minutes=1)
        self.invite.save()
        self.assertEqual(self.client.get(self.url).status_code, 410)
        self.assertEqual(self.client.post(self.url, {"member_id": "none"}).status_code, 410)
        self.assertFalse(TripCollaborator.objects.exists())
        self.assertEqual(self.client.get(reverse("join_trip", args=["nope"])).status_code, 410)

    def test_owner_and_already_linked_are_redirected(self):
        self.client.force_login(self.owner)
        self.assertRedirects(self.client.get(self.url), reverse("trip_dashboard", args=[self.trip.id]))
        self.client.force_login(self.friend)
        self.client.post(self.url, {"member_id": self.trip.members.get(name="Ravi").id})
        self.assertRedirects(self.client.get(self.url), reverse("my_balance", args=[self.trip.id]))


@override_settings(**VIEW_SETTINGS)
class MyBalanceTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x")
        self.trip = make_trip(self.owner)                     # Ravi, Anil, Meena
        self.ravi = User.objects.create_user("ravi", password="x")
        self.anil = User.objects.create_user("anil", password="x")
        svc.link_member(self.trip, self.trip.members.get(name="Ravi"), self.ravi)
        svc.link_member(self.trip, self.trip.members.get(name="Anil"), self.anil)
        # Ravi pays 900 for dinner: 300 each
        add_split(self.trip, "Ravi", {"Ravi": D("300"), "Anil": D("300"), "Meena": D("300")})
        self.url = reverse("my_balance", args=[self.trip.id])

    def test_creditor_sees_what_they_are_owed(self):
        self.client.force_login(self.ravi)
        resp = self.client.get(self.url)
        self.assertEqual(resp.context["net"], D("600.00"))
        self.assertEqual(resp.context["total_owed"], D("600.00"))
        self.assertEqual(sorted(t["from_person"] for t in resp.context["owed_to_me"]), ["Anil", "Meena"])
        self.assertContains(resp, "You are owed")

    def test_debtor_sees_what_they_owe(self):
        self.client.force_login(self.anil)
        resp = self.client.get(self.url)
        self.assertEqual(resp.context["net"], D("-300.00"))
        self.assertEqual([(t["to_person"], t["amount"]) for t in resp.context["i_owe"]], [("Ravi", D("300.00"))])
        self.assertContains(resp, "You owe")
        self.assertEqual(resp.context["shares"][0]["share"], D("300.00"))

    def test_recorded_payment_is_netted_out(self):
        SettlementPayment.objects.create(trip=self.trip, from_person="Anil", to_person="Ravi", amount=300)
        self.client.force_login(self.anil)
        resp = self.client.get(self.url)
        self.assertEqual(resp.context["net"], D("0.00"))
        self.assertContains(resp, "All settled")

    def test_each_user_only_sees_their_own_numbers(self):
        self.client.force_login(self.anil)
        resp = self.client.get(self.url)
        self.assertNotContains(resp, "₹600")

    def test_unlinked_collaborator_is_told_to_ask_the_owner(self):
        stranger = User.objects.create_user("stranger", password="x")
        TripCollaborator.objects.create(trip=self.trip, user=stranger, permission="view")
        self.client.force_login(stranger)
        resp = self.client.get(self.url)
        self.assertIsNone(resp.context["me"])
        self.assertContains(resp, "Ask the trip owner")
        self.assertNotContains(resp, "This is me")           # no self-claim for non-owners

    def test_no_access_means_403(self):
        self.client.force_login(User.objects.create_user("nobody", password="x"))
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_owner_can_pick_themselves_but_nobody_else_can(self):
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.url), "This is me")
        member = self.trip.members.get(name="Meena")
        link = reverse("link_me", args=[self.trip.id])
        self.client.post(link, {"member_id": member.id})
        member.refresh_from_db()
        self.assertEqual(member.user, self.owner)

        stranger = User.objects.create_user("s2", password="x")
        TripCollaborator.objects.create(trip=self.trip, user=stranger, permission="edit")
        self.client.force_login(stranger)
        self.assertEqual(self.client.post(link, {"member_id": self.trip.members.get(name="Ravi").id}).status_code, 403)

    def test_dashboard_and_settlement_link_to_my_balance(self):
        self.client.force_login(self.ravi)
        for name in ("trip_dashboard", "settlement"):
            resp = self.client.get(reverse(name, args=[self.trip.id]))
            self.assertContains(resp, self.url)
