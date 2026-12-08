"""
Pure money helpers for Split Bill + Settlement.

Everything here works in exact Decimal / whole-paise arithmetic and has no
Django imports, so it is easy to unit-test.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP

CENT = Decimal("0.01")


class SplitError(ValueError):
    """A user-facing validation problem (message is safe to show)."""


def q(value):
    """Quantize to 2 decimal places (paise)."""
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def to_decimal(raw, field="Amount"):
    try:
        value = Decimal(str(raw).strip().replace(",", ""))
    except (InvalidOperation, AttributeError):
        raise SplitError(f"{field} must be a valid number.")
    if not value.is_finite():
        raise SplitError(f"{field} must be a valid number.")
    return value


def canonical_name(name, known):
    """Match a posted name to the stored participant name (trim + case-insensitive)."""
    wanted = (name or "").strip().casefold()
    for k in known:
        if k.strip().casefold() == wanted:
            return k
    return None


# ── Allocation ───────────────────────────────────────────────────────────────

def allocate(total, weights, prefer_index=None):
    """
    Split `total` across `weights` proportionally so the parts add up to
    `total` EXACTLY.

    If `prefer_index` (the payer) is given, every OTHER person gets their plain
    rounded share and the payer absorbs the leftover paise - so friends never
    owe different amounts for an "equal" split. Otherwise the leftover paise are
    handed out by the largest-remainder method.
    """
    total_c = int(q(total) * 100)
    wsum = sum(weights)
    if wsum <= 0:
        raise SplitError("Shares / percentages must add up to more than zero.")
    raw = [Decimal(total_c) * w / wsum for w in weights]

    if prefer_index is not None:
        cents = [int(r.quantize(Decimal(1), rounding=ROUND_HALF_UP)) for r in raw]
        cents[prefer_index] = total_c - sum(c for i, c in enumerate(cents) if i != prefer_index)
        if cents[prefer_index] >= 0:
            return [q(Decimal(c) / 100) for c in cents]

    floors = [int(r.to_integral_value(rounding=ROUND_DOWN)) for r in raw]
    leftover = total_c - sum(floors)
    order = sorted(range(len(weights)), key=lambda i: (-(raw[i] - floors[i]), i))
    for i in order[:leftover]:
        floors[i] += 1
    return [q(Decimal(f) / 100) for f in floors]


def build_split_entries(split_type, total, people, payer, extras):
    """
    Validate and build [(person, amount_owed, percentage, shares)].
    `extras` = {person: raw string typed in the percentage/exact/shares box}.
    The amounts ALWAYS add up to `total`.
    """
    total = q(total)
    if total <= 0:
        raise SplitError("Total amount must be greater than zero.")
    if not people:
        raise SplitError("Select at least one person.")
    if len(set(people)) != len(people):
        raise SplitError("A person was selected twice.")
    prefer = people.index(payer) if payer in people else None

    if split_type == "equal":
        amounts = allocate(total, [Decimal(1)] * len(people), prefer)
        return [(p, a, None, None) for p, a in zip(people, amounts)]

    if split_type == "percentage":
        pcts = [to_decimal(extras.get(p) or "0", f"{p}'s percentage") for p in people]
        if any(x < 0 for x in pcts):
            raise SplitError("Percentages cannot be negative.")
        if abs(sum(pcts) - 100) > Decimal("0.1"):
            raise SplitError(f"Percentages add up to {sum(pcts).normalize():f}%, but they must add up to 100%.")
        amounts = allocate(total, pcts, prefer)
        return [(p, a, pc, None) for p, a, pc in zip(people, amounts, pcts)]

    if split_type == "exact":
        amts = [q(to_decimal(extras.get(p) or "0", f"{p}'s amount")) for p in people]
        if any(x < 0 for x in amts):
            raise SplitError("Amounts cannot be negative.")
        diff = total - sum(amts)
        if diff != 0:
            word = "short" if diff > 0 else "over"
            raise SplitError(f"Exact amounts add up to ₹{sum(amts)} but the total is ₹{total} "
                             f"(₹{abs(diff)} {word}).")
        return [(p, a, None, None) for p, a in zip(people, amts)]

    if split_type == "shares":
        shares = []
        for p in people:
            v = to_decimal(extras.get(p) or "1", f"{p}'s shares")
            if v != v.to_integral_value() or v < 1:
                raise SplitError(f"{p}'s shares must be a whole number of 1 or more.")
            shares.append(int(v))
        amounts = allocate(total, [Decimal(s) for s in shares], prefer)
        return [(p, a, None, s) for p, a, s in zip(people, amounts, shares)]

    raise SplitError("Unknown split type.")


# ── Balances & settlement ────────────────────────────────────────────────────

def compute_balances(splits, payments):
    """
    net[person] > 0  → is owed money,  < 0 → owes money.
    `splits` need .paid_by and .entries.all(); `payments` need
    .from_person/.to_person/.amount.
    """
    net = defaultdict(Decimal)
    for split in splits:
        for e in split.entries.all():
            if e.person == split.paid_by:
                continue
            net[split.paid_by] += e.amount_owed
            net[e.person] -= e.amount_owed
    for p in payments:
        net[p.from_person] += p.amount      # debtor's debt shrinks
        net[p.to_person] -= p.amount        # creditor's credit shrinks
    return {k: q(v) for k, v in net.items()}


def connections(splits, payments):
    """Pairs of people who share a bill or a recorded payment."""
    links = []
    for split in splits:
        for e in split.entries.all():
            links.append((split.paid_by, e.person))
    for p in payments:
        links.append((p.from_person, p.to_person))
    return links


def _groups(people, links):
    """Union-find: people who are (indirectly) tied together by bills/payments."""
    parent = {p: p for p in people}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in links:
        if a in parent and b in parent:
            parent[find(a)] = find(b)
    groups = defaultdict(list)
    for p in people:
        groups[find(p)].append(p)
    return sorted((sorted(g) for g in groups.values()), key=lambda g: g[0])


def _greedy(net, members):
    creditors = sorted(([net[k], k] for k in members if net[k] > 0), key=lambda x: (-x[0], x[1]))
    debtors = sorted(([-net[k], k] for k in members if net[k] < 0), key=lambda x: (-x[0], x[1]))
    out, ci, di = [], 0, 0
    while ci < len(creditors) and di < len(debtors):
        settled = min(creditors[ci][0], debtors[di][0])
        if settled > 0:
            out.append({"from_person": debtors[di][1], "to_person": creditors[ci][1], "amount": q(settled)})
        creditors[ci][0] -= settled
        debtors[di][0] -= settled
        if creditors[ci][0] == 0:
            ci += 1
        if debtors[di][0] == 0:
            di += 1
    return out


def simplify(net, links=None):
    """
    Fewest sensible transfers. Works separately inside each group of people who
    actually share bills, so two independent groups (e.g. two tables at a
    restaurant) never get mixed - nobody is told to pay someone they never
    shared a bill with. Deterministic (ties broken by name).
    """
    people = list(net)
    groups = _groups(people, links) if links is not None else [sorted(people)]
    out = []
    for members in groups:
        out.extend(_greedy(net, members))
    return out


def validate_payment(net, from_person, to_person, amount):
    """
    A recorded payment may never exceed what the payer still owes or what the
    receiver is still owed – this stops double-clicks / duplicate POSTs from
    flipping the debt the other way round.
    """
    amount = q(amount)
    if amount <= 0:
        raise SplitError("Payment amount must be greater than zero.")
    if from_person == to_person:
        raise SplitError("A person cannot pay themselves.")
    owes = -net.get(from_person, Decimal(0))
    owed = net.get(to_person, Decimal(0))
    if owes <= 0:
        raise SplitError(f"{from_person} doesn't owe anything right now.")
    if owed <= 0:
        raise SplitError(f"{to_person} isn't owed anything right now.")
    limit = min(owes, owed)
    if amount > limit:
        raise SplitError(f"That is more than is due: at most ₹{limit} can be paid from "
                         f"{from_person} to {to_person} (it may already be marked paid).")
    return amount
