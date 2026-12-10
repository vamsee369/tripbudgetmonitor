"""
Trip members: the bridge between plain-text participant names and real users.

Trip.participants (JSON list of names) stays the source of truth for *who is on
the trip*; TripMember rows mirror it and optionally carry a user link. Every
place that stores a person as text (expenses, splits, settlements) keeps working
unchanged.
"""
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from .models import (
    Expense, SettlementPayment, SplitBill, SplitEntry,
    TripCollaborator, TripMember,
)


class MemberError(ValueError):
    """A user-facing problem (the message is safe to show)."""


# ── Keeping TripMember rows in step with Trip.participants ────────────────────

def sync_members(trip):
    """Create missing members, drop removed ones, keep the order. Idempotent."""
    existing = list(trip.members.all())
    by_key = {m.name.casefold(): m for m in existing}
    seen = set()
    for pos, name in enumerate(trip.get_participants()):
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        member = by_key.get(key)
        if member is None:
            TripMember.objects.create(trip=trip, name=name, position=pos)
        else:
            changed = []
            if member.name != name:
                member.name = name
                changed.append("name")
            if member.position != pos:
                member.position = pos
                changed.append("position")
            if changed:
                member.save(update_fields=changed)
    for member in existing:
        if member.name.casefold() not in seen:
            member.delete()
    return trip.members.all()


def ensure_members(trip):
    """Cheap guard for trips that pre-date TripMember or were edited elsewhere
    (e.g. in the admin): only syncs when the names really differ."""
    wanted = {n.casefold() for n in trip.get_participants()}
    have = {m.name.casefold() for m in trip.members.all()}
    if wanted != have:
        sync_members(trip)


def apply_renames(trip, renames):
    """
    Rename people everywhere a name is stored. `renames` = [(old, new), ...].

    Done in two passes through unique temporary names so that swapping two
    people (A->B and B->A) cannot collide or merge their data.
    """
    renames = [(o, n) for o, n in renames if o and n and o != n]
    if not renames:
        return

    def tmp(i):
        return f"__rename_{i}__"

    for phase in (1, 2):
        for i, (old, new) in enumerate(renames):
            src, dst = (old, tmp(i)) if phase == 1 else (tmp(i), new)
            SplitBill.objects.filter(trip=trip, paid_by=src).update(paid_by=dst)
            SplitEntry.objects.filter(split__trip=trip, person=src).update(person=dst)
            SettlementPayment.objects.filter(trip=trip, from_person=src).update(from_person=dst)
            SettlementPayment.objects.filter(trip=trip, to_person=src).update(to_person=dst)
            Expense.objects.filter(trip=trip, paid_by=src).update(paid_by=dst)
            TripMember.objects.filter(trip=trip, name=src).update(name=dst)


# ── Lookups ───────────────────────────────────────────────────────────────────

def member_for_user(trip, user):
    if not user.is_authenticated:
        return None
    return trip.members.filter(user=user).first()


def unclaimed_members(trip):
    return trip.members.filter(user__isnull=True)


def find_user(identifier):
    """Find an account by username or e-mail address (case-insensitive)."""
    ident = (identifier or "").strip()
    if not ident:
        raise MemberError("Enter a username or email.")
    if "@" in ident:
        users = list(User.objects.filter(email__iexact=ident, is_active=True)[:2])
        if not users:
            raise MemberError(
                "No account uses that email. Ask them to sign up first, "
                "or send them an invite link instead."
            )
        if len(users) > 1:
            raise MemberError("More than one account uses that email - use the username instead.")
        return users[0]
    exact = User.objects.filter(username=ident, is_active=True).first()
    if exact:
        return exact
    users = list(User.objects.filter(username__iexact=ident, is_active=True)[:2])
    if len(users) == 1:
        return users[0]
    if len(users) > 1:
        raise MemberError("Several usernames match that - type it exactly.")
    raise MemberError("No user with that username. Ask them to sign up first, or use an invite link.")


# ── Linking ───────────────────────────────────────────────────────────────────

def ensure_access(trip, user, permission="view"):
    """Give `user` access to the trip without ever downgrading existing access."""
    if user.id == trip.created_by_id:
        return None
    collab, created = TripCollaborator.objects.get_or_create(
        trip=trip, user=user, defaults={"permission": permission},
    )
    return collab


def link_member(trip, member, user, permission="view"):
    """
    Link `member` to `user` (and make sure the user can open the trip).
    Raises MemberError if the member is taken or the user is already someone else.
    """
    with transaction.atomic():
        member = TripMember.objects.select_for_update().get(pk=member.pk, trip=trip)
        if member.user_id == user.id:
            return member
        if member.user_id:
            raise MemberError(f"{member.name} is already linked to @{member.user.username}. Unlink them first.")
        other = trip.members.filter(user=user).exclude(pk=member.pk).first()
        if other:
            raise MemberError(f"@{user.username} is already linked to {other.name} on this trip.")
        ensure_access(trip, user, permission)
        member.user = user
        member.linked_at = timezone.now()
        fields = ["user", "linked_at"]
        if not member.upi_id:
            # Reuse the UPI ID this person already saved on another trip.
            known = (TripMember.objects.filter(user=user).exclude(upi_id="")
                     .order_by("-updated_at").values_list("upi_id", flat=True).first())
            if known:
                member.upi_id = known
                fields.append("upi_id")
        member.save(update_fields=fields)
    return member


def unlink_member(member):
    member.user = None
    member.linked_at = None
    member.save(update_fields=["user", "linked_at"])
    return member
