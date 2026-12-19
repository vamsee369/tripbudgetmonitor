import json
import secrets
from datetime import timedelta
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from decimal import Decimal


def expense_today():
    """Default for Expense.expense_date: today's date in the project time zone (IST)."""
    return timezone.localdate()


def new_invite_token():
    return secrets.token_urlsafe(18)


def default_invite_expiry():
    return timezone.now() + timedelta(days=7)


class Trip(models.Model):
    name = models.CharField(max_length=200)
    destination = models.CharField(max_length=200)
    start_date = models.DateField()
    end_date = models.DateField()
    participants = models.TextField(default="[]")  # store as JSON string
    budget = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)  # ✅ Trip timestamp

    # ✅ NEW — Member birthdays, stored as {"Name": "MM-DD"} JSON
    member_birthdays = models.TextField(default="{}", blank=True)

    # ── Feature 13: Weather History (stored after trip completes) ─────────────
    weather_history = models.JSONField(default=list, blank=True)

    # ── Daily spending plan (see trip/budget_utils.py) ────────────────────────
    # Optional manual daily limit. Blank = "safe to spend today" is derived from
    # what is left of the budget divided by the days that are left.
    daily_limit = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    # Hotel / flight bookings are paid upfront and would distort a daily figure;
    # when True the Accommodation category is kept out of the daily calculation.
    daily_excludes_accommodation = models.BooleanField(default=False)

    # ── Travel Memories: cover photo ──────────────────────────────────────────
    # Uploaded by the trip creator (stored in Cloudinary through the default
    # media storage). NULL/blank = a generated destination cover is shown.
    # Expense photos are NEVER used as the cover any more.
    cover_image = models.ImageField(upload_to="covers/", blank=True, null=True)
    # How the photo is framed: focal point (0-100 %) and zoom (1.0 - 3.0).
    cover_pos_x = models.FloatField(default=50.0)
    cover_pos_y = models.FloatField(default=50.0)
    cover_zoom = models.FloatField(default=1.0)

    # DEPRECATED — kept only so existing migrations/data stay valid. Unused.
    cover_expense = models.ForeignKey(
        "Expense", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )

    # ── Cover helpers ─────────────────────────────────────────────────────────
    @staticmethod
    def _cloudinary_resize(url, width):
        """Ask Cloudinary for a width-limited, auto-quality/auto-format copy."""
        marker = "/upload/"
        if url and "res.cloudinary.com" in url and marker in url:
            return url.replace(marker, f"{marker}c_limit,w_{width},q_auto,f_auto/", 1)
        return url

    def _cover_raw_url(self):
        try:
            return self.cover_image.url if self.cover_image else None
        except Exception:
            return None

    @property
    def has_cover(self):
        return bool(self._cover_raw_url())

    @property
    def cover_url(self):
        """Optimised cover URL for cards / hero (None when no cover is set)."""
        return self._cloudinary_resize(self._cover_raw_url(), 1600)

    @property
    def cover_thumb_url(self):
        return self._cloudinary_resize(self._cover_raw_url(), 700)

    @property
    def cover_style(self):
        """Inline CSS that frames the photo identically everywhere it is shown."""
        x = min(max(float(self.cover_pos_x), 0.0), 100.0)
        y = min(max(float(self.cover_pos_y), 0.0), 100.0)
        z = min(max(float(self.cover_zoom), 1.0), 3.0)
        return (f"object-position:{x:.2f}% {y:.2f}%;"
                f"transform-origin:{x:.2f}% {y:.2f}%;transform:scale({z:.3f});")

    def get_participants(self):
        """Return participants as a clean list (no empty strings)."""
        try:
            participants = json.loads(self.participants)
            return [p.strip() for p in participants if p.strip()]
        except Exception:
            return []

    def get_member_birthdays(self):
        """Return {"Name": "MM-DD"} dict, ignoring any bad/missing entries."""
        try:
            data = json.loads(self.member_birthdays or "{}")
            return {k: v for k, v in data.items() if k and v}
        except Exception:
            return {}

    @property
    def status(self):
        """Check if trip is ongoing or completed."""
        from datetime import date
        return "Ongoing" if self.end_date >= date.today() else "Completed"

    def __str__(self):
        return f"{self.name} - {self.destination}"


class Expense(models.Model):
    trip = models.ForeignKey(
        Trip, on_delete=models.CASCADE, related_name="expenses"
    )
    title = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    paid_by = models.CharField(max_length=100)

    CATEGORY_CHOICES = [
        ("Accommodation", "Accommodation"),
        ("Transport", "Transport"),
        ("Food & Dining", "Food & Dining"),
        ("Drinks", "Drinks"),
        ("Activities & Entertainment", "Activities & Entertainment"),
        ("Shopping & Souvenirs", "Shopping & Souvenirs"),
        ("Emergency / Medical", "Emergency / Medical"),
        ("Tips & Service Charges", "Tips & Service Charges"),
        ("Other", "Other"),
    ]
    category = models.CharField(
        max_length=50, choices=CATEGORY_CHOICES, default="Other"
    )
    custom_category = models.CharField(max_length=100, blank=True)

    PAYMENT_CHOICES = [
        ("UPI", "UPI"),
        ("Cash", "Cash"),
        ("Card", "Card"),
    ]
    payment_mode = models.CharField(
        max_length=20, choices=PAYMENT_CHOICES, default="Cash"
    )
    description = models.TextField(blank=True)

    # From Part 1 — Receipt upload
    RECEIPT_TYPE_CHOICES = [
        ("bill", "Bill"),
        ("receipt", "Receipt"),
        ("photo", "Photo"),
    ]
    receipt = models.ImageField(upload_to="receipts/", blank=True, null=True)
    receipt_type = models.CharField(
        max_length=10, choices=RECEIPT_TYPE_CHOICES, blank=True, null=True
    )

    # ✅ NEW — OCR Extracted Fields
    merchant_name = models.CharField(max_length=200, blank=True, null=True)
    gst_amount = models.DecimalField(
        max_digits=10, decimal_places=2, blank=True, null=True
    )

    # ✅ NEW — Recurring Expense
    is_recurring = models.BooleanField(default=False)
    RECURRENCE_CHOICES = [
        ("daily", "Daily"),
        ("weekly", "Weekly"),
        ("monthly", "Monthly"),
    ]
    recurrence_type = models.CharField(
        max_length=10, choices=RECURRENCE_CHOICES, blank=True, null=True
    )
    is_favorite = models.BooleanField(default=False)

    # ── Feature 12: GPS Location ─────────────────────────────────────────────
    latitude      = models.DecimalField(max_digits=9,  decimal_places=6, null=True, blank=True)
    longitude     = models.DecimalField(max_digits=9,  decimal_places=6, null=True, blank=True)
    location_name = models.CharField(max_length=300, blank=True, null=True)
    # The day the money was actually spent (IST). created_at is only when the row
    # was entered, which differs for back-dated and offline-synced expenses.
    expense_date = models.DateField(default=expense_today, db_index=True)
    # Client-generated UUID (offline-first sync). Lets the server recognise an
    # expense it has already stored, so retries never create duplicates.
    client_uuid = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    # ✅ Timestamp — auto-set at creation, never changes
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)       # updates every save
    

    def __str__(self):
        return f"{self.title} - ₹{self.amount}"
# ─────────────────────────────────────────────────────────────────────────────
# ADD THIS BLOCK AT THE BOTTOM OF  trip/models.py
# ─────────────────────────────────────────────────────────────────────────────

class SplitBill(models.Model):
    """Represents one bill that needs to be split among participants."""
    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="splits")
    expense = models.ForeignKey(
        Expense, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="splits",
        help_text="Link to an existing expense (optional)"
    )
    title       = models.CharField(max_length=200)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    paid_by     = models.CharField(max_length=100)

    SPLIT_TYPE_CHOICES = [
        ("equal",      "Equal Split"),
        ("percentage", "Percentage"),
        ("exact",      "Exact Amount"),
        ("shares",     "Shares"),
    ]
    split_type = models.CharField(max_length=12, choices=SPLIT_TYPE_CHOICES, default="equal")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.title} – ₹{self.total_amount} ({self.split_type})"

    @property
    def total_owed_back(self):
        """Sum of what everyone owes the payer (everyone except the payer)."""
        return sum(
            e.amount_owed
            for e in self.entries.all()
            if e.person != self.paid_by
        )


class SplitEntry(models.Model):
    """One person's share inside a SplitBill."""
    split  = models.ForeignKey(SplitBill, on_delete=models.CASCADE, related_name="entries")
    person = models.CharField(max_length=100)

    # For percentage split → store the percentage (e.g. 33.33)
    percentage  = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    # For shares split → store the number of shares (e.g. 2)
    shares      = models.PositiveIntegerField(null=True, blank=True)
    # Always stored: the final ₹ amount this person owes
    amount_owed = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        return f"{self.person}: ₹{self.amount_owed}"


class SettlementPayment(models.Model):
    """
    A recorded real-world payment between two people for a trip.
    Used to net out 'Who Owes Whom' so Mark Paid actually persists.
    """
    trip        = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="settlement_payments")
    from_person = models.CharField(max_length=100)   # who paid (the debtor)
    to_person   = models.CharField(max_length=100)   # who received (the creditor)
    amount      = models.DecimalField(max_digits=10, decimal_places=2)
    created_at  = models.DateTimeField(auto_now_add=True)

    # Added by migration 0016_upi_settlement_and_trip_member (already applied on the live DB).
    # Existing rows are 'confirmed'; the UPI flow will use 'pending' until the receiver confirms.
    STATUS_CHOICES = [("pending", "Awaiting confirmation"), ("confirmed", "Confirmed")]
    status       = models.CharField(max_length=10, choices=STATUS_CHOICES, default="confirmed")
    marked_by    = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    confirmed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    confirmed_at = models.DateTimeField(null=True, blank=True)
    # Optional 12-digit UPI reference (UTR/RRN) the payer typed in. Evidence for the
    # receiver, not proof: nothing here verifies it with the bank.
    utr          = models.CharField(max_length=12, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.from_person} → {self.to_person}: ₹{self.amount}"


class TripCollaborator(models.Model):
    """
    Grants a specific user access to a trip they don't own.
    'view'  -> can see the trip, expenses, dashboards, exports (read-only).
    'edit'  -> can also add/edit expenses, splits, settlements, and trip details.
    The trip owner (Trip.created_by) always has full access and never needs a row here.
    """
    PERMISSION_CHOICES = [
        ("view", "View only"),
        ("edit", "Can edit"),
    ]
    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="collaborators")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="shared_trips")
    permission = models.CharField(max_length=10, choices=PERMISSION_CHOICES, default="view")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("trip", "user")

    def __str__(self):
        return f"{self.user.username} → {self.trip.name} ({self.permission})"


class TripChecklist(models.Model):
    """
    Stores the checklist state for a specific user on a specific trip.
    - manual_items: JSON dict of {key: bool} for user-toggled checklist items.
    - Auto-checked items (budget set, participants added, etc.) are computed
      dynamically in views and never stored here.
    One row per (trip, user) pair — enforced by unique_together.
    """
    trip = models.ForeignKey(
        Trip, on_delete=models.CASCADE, related_name="checklists"
    )
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="checklists"
    )
    # {"id_docs": true, "hotel_booked": false, ...}
    manual_items = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("trip", "user")

    def __str__(self):
        return f"Checklist — {self.user.username} / {self.trip.name}"


class ChecklistItem(models.Model):
    """One thing on a trip's shared checklist.

    The trip owner writes the list; every person with access sees the same list
    and confirms each item for themselves (see ChecklistConfirmation).
    """
    CATEGORY_CHOICES = [
        ("docs", "Documents"),
        ("booking", "Bookings"),
        ("packing", "Packing"),
        ("money", "Money"),
        ("other", "Other"),
    ]
    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="checklist_items")
    title = models.CharField(max_length=120)
    note = models.CharField(max_length=200, blank=True, default="")
    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES, default="other")
    position = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return f"{self.trip.name} · {self.title}"


class ChecklistConfirmation(models.Model):
    """\"I have done / packed / booked this\" - one row per (item, person)."""
    item = models.ForeignKey(ChecklistItem, on_delete=models.CASCADE, related_name="confirmations")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="checklist_confirmations")
    confirmed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("item", "user")

    def __str__(self):
        return f"{self.user.username} ✓ {self.item.title}"


class MemoryLink(models.Model):
    """A Google Drive (or any https) folder of photos/videos/etc. for one trip.

    Shown on the trip's Memories page. Trip owners and editors manage them
    from that page; they can also be edited in the Django admin.
    """
    KIND_CHOICES = [
        ("photos", "Photos"),
        ("videos", "Videos"),
        ("documents", "Documents"),
        ("other", "Other"),
    ]
    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="memory_links")
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, default="photos")
    label = models.CharField(max_length=60)
    url = models.URLField(max_length=500)
    position = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]

    ICONS = {"photos": "ti-photo", "videos": "ti-video", "documents": "ti-file-text", "other": "ti-folder"}

    @property
    def icon(self):
        return self.ICONS.get(self.kind, "ti-folder")

    @property
    def host(self):
        """Short site name shown under the label, e.g. 'drive.google.com'."""
        from urllib.parse import urlparse
        host = urlparse(self.url).netloc.lower()
        return host[4:] if host.startswith("www.") else host

    def __str__(self):
        return f"{self.trip.name} — {self.label}"



class CategoryBudget(models.Model):
    """A spending cap for one expense category inside one trip."""
    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="category_budgets")
    category = models.CharField(max_length=50, choices=Expense.CATEGORY_CHOICES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        unique_together = ("trip", "category")
        ordering = ["id"]

    def __str__(self):
        return f"{self.trip.name} · {self.category}: ₹{self.amount}"


class TripMember(models.Model):
    """
    One person who shares costs on a trip.

    `name` is the same plain-text name that is stored in Trip.participants and in
    Expense.paid_by / SplitBill / SplitEntry / SettlementPayment - those columns
    are unchanged. `user` optionally links the name to a real login, which powers
    the personal "you owe / you are owed" view; `upi_id` is the payee UPI ID used
    for settlement links. Split members and collaborators (TripCollaborator = who
    may open the trip) stay separate, but linking a member also grants access.

    The table itself comes from migration 0016_upi_settlement_and_trip_member;
    `position` and `linked_at` are added on top of it.
    """
    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="members")
    name = models.CharField(max_length=100)
    user = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="trip_memberships"
    )
    upi_id = models.CharField(max_length=100, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)
    position = models.PositiveSmallIntegerField(default=0)
    linked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["trip", "name"], name="uniq_trip_member_name"),
            models.UniqueConstraint(
                fields=["trip", "user"], condition=models.Q(user__isnull=False),
                name="uniq_trip_member_user",
            ),
        ]

    def __str__(self):
        who = self.user.username if self.user_id else "unlinked"
        return f"{self.trip.name} · {self.name} ({who})"


class TripInvite(models.Model):
    """A revocable share link. Whoever opens it (logged in) joins the trip and
    picks which participant they are."""
    PERMISSION_CHOICES = TripCollaborator.PERMISSION_CHOICES

    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="invites")
    token = models.CharField(max_length=64, unique=True, default=new_invite_token, editable=False)
    permission = models.CharField(max_length=10, choices=PERMISSION_CHOICES, default="view")
    expires_at = models.DateTimeField(null=True, blank=True, default=default_invite_expiry)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name="trip_invites")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def is_usable(self):
        if not self.is_active:
            return False
        return self.expires_at is None or timezone.now() < self.expires_at

    def __str__(self):
        return f"Invite to {self.trip.name} ({self.permission})"
