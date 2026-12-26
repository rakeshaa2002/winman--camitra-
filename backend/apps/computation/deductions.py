"""
The drop-down of Chapter VI-A and what each of its rows is allowed (A.Y. 2026-27).

The list, the boxes and the rules are those of the user's ca-mitra-deductions-dropdown.zip (deductions.js, 26-12-2026), carried
over rule by rule; its nineteen tests run against calc() in tests/test_deductions.py. Three things differ, each because the
return knows more than the sample did:
  80CCD(2)  has no row of its own here: it is the row d_80ccd2, which takes its amount from the salary of each employer
  80JJAA    needs business income, and asks for the year of employment (the practice's rule of 24-12-2026)
  limits    come from the rule table of the year (`p`), and so does the answer whether a regime allows a section (`allowed`)

ONE NODE FOR EACH ITEM (v_<code>), under the slot via_slot. The amount is the value of the row; what "..." asks is kept in the
ScheduleData of the row and never holds the amount. The rows share limits across nodes, so all of them are worked out together.

THREE ROUNDS. 80GG rests on the income left after the other deductions, and 80G on what is left after 80GG as well. The sheet
has a node for each of these two incomes, so the rows are worked out in rounds: everything else, then 80GG, then 80G. Every
round runs the same calc(); a round reads only its own rows from it (Rounds.allowed).

THE ROWS OF BEFORE (d_80c, d_80d ...) stay as they were entered, with their own forms and amounts. They are no longer offered.
They use up a common limit first, and the new rows share what is left (Used).
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Callable

from django.core.exceptions import ValidationError

from apps.core.statuses import ALL_STATUSES, COOP, DOMESTIC_CO, FIRM, FOREIGN_CO, HUF, INDIVIDUAL, LLP, LOCAL_AUTHORITY

from .schedule_registry import Schedule, amount, boolean, date, register, text, to_decimal

ZERO = Decimal(0)
SLOT = "via_slot"
NPS = "ccd2"  # the item whose row is d_80ccd2

GROUP = {INDIVIDUAL: "ind", HUF: "huf", FIRM: "firm", LLP: "firm", DOMESTIC_CO: "co", COOP: "coop"}  # every other status: "aop"

# Boxes in the "..." window. code: (label, type); n = amount, t = text, d = date, c = tick
BOX = {
    "policy": ("Policy or account number", "t"), "pran": ("PRAN", "t"), "insurer": ("Insurance company", "t"), "senior": ("Patient or insured person is 60 or above", "c"),
    "lender": ("Bank or lender", "t"), "account": ("Loan account number", "t"), "date": ("Loan sanction date", "d"), "loan": ("Loan amount", "n"), "balance": ("Balance on 31 March", "n"),
    "stamp": ("Stamp duty value of house", "n"), "vehicle": ("Vehicle registration number", "t"),
    "donee": ("Name of donee", "t"), "address": ("Address of donee", "t"), "pan": ("PAN of donee", "t"), "ref": ("Transaction reference number", "t"), "ifsc": ("IFSC of bank", "t"),
    "cash": ("Part paid in cash", "n"), "arn": ("Donation reference number (ARN)", "t"), "clause": ("Clause of 80GGA", "t"),
    "party": ("Name of party or trust", "t"), "ppan": ("PAN of party or trust", "t"), "paid": ("Date of payment", "d"),
    "severe": ("Severe disability (80% or more)", "c"), "relation": ("Relation", "t"), "dpan": ("PAN of dependant", "t"), "aadhaar": ("Aadhaar of dependant", "t"),
    "ia": ("Form 10-IA acknowledgement number", "t"), "iadate": ("Form 10-IA filing date", "d"), "udid": ("UDID number", "t"),
    "disease": ("Name of disease", "t"), "back": ("Amount received from insurer or employer", "n"), "months": ("Months of rent", "n"), "ba": ("Form 10BA acknowledgement number", "t"),
    "audit": ("Report form acknowledgement number", "t"), "start": ("Date of incorporation", "d"), "cert": ("DPIIT certificate number", "t"),
    "year": ("Year of employment (1, 2 or 3)", "t"),
}
UPPER = {"pan", "ppan", "dpan", "ifsc"}
LOAN = ("lender", "account", "date", "loan", "balance")
DON = ("donee", "address", "pan", "ref", "ifsc", "cash")
P, I, EVERY = ("ind", "huf"), ("ind",), ("ind", "huf", "firm", "co", "coop", "aop")


@dataclass(frozen=True)
class Item:
    k: str
    label: str
    who: tuple
    section: str  # of the rule table: whether a regime allows it
    box: tuple = ()
    need: tuple = ()  # the return asks for these
    itr: int = 1  # the lowest return form: 1, 2 or 3
    due: bool = False  # only if the return is filed by the due date, s.80AC
    res: bool = False  # only for a resident
    one: bool = False  # added once
    auto: bool = False  # the amount fills by itself
    amt: str = ""  # what to type, where it is not simply the amount paid
    old: str = ""  # the row of before for the same claim: while it is on the sheet, a "one" item is not offered
    ref: str = ""  # the section label of the year (SectionRef), for the search

    @property
    def node(self) -> str:
        return "d_80ccd2" if self.k == NPS else f"v_{self.k}"

    @property
    def group_c(self) -> bool:
        return self.section in ("80C", "80CCC", "80CCD(1)")

    @property
    def statuses(self) -> list[str]:
        return [s for s in ALL_STATUSES if (GROUP.get(s, "aop") in self.who or (self.k, s) == ("la1", FOREIGN_CO)) and (self.k, s) != ("ggc", LOCAL_AUTHORITY)]


def _c(k, label, who=P):
    return Item(k, f"80C: {label}", who, "80C", ("policy",), ("policy",), ref="80c")


def _audited(k, label, section, who=EVERY, **more):
    return Item(k, label, who, section, ("audit",), ("audit",), 3, True, ref=section.lower().replace("(", "").replace(")", ""), **more)


LIST = [
    _c("li", "Life insurance premium"), _c("epf", "Employee PF (EPF)", I), _c("ppf", "Public Provident Fund (PPF)"), _c("elss", "ELSS tax saving mutual fund"),
    _c("principal", "Home loan principal repaid"), _c("stamp", "Stamp duty and registration of house"), _c("tuition", "Children tuition fees", I),
    _c("fd5", "Tax saving fixed deposit, 5 years"), _c("nsc", "NSC, with interest reinvested"), _c("ssy", "Sukanya Samriddhi account", I),
    _c("scss", "Senior Citizen Savings Scheme", I), _c("potd", "Post office time deposit, 5 years", I), _c("ulip", "ULIP"), _c("annuity", "Deferred annuity", I),
    _c("supf", "Superannuation fund", I), _c("nabard", "NABARD bonds"), _c("tier2", "NPS Tier II, Central Government employee", I), _c("c80o", "Other eligible investment"),
    Item("ccc", "80CCC: Pension fund of LIC or other insurer", I, "80CCC", ("policy",), ("policy",), ref="80ccc"),
    Item("ccd1", "80CCD(1): Own contribution to NPS", I, "80CCD(1)", ("pran",), ("pran",), ref="80ccd1"),
    Item("ccd1b", "80CCD(1B): Own contribution to NPS, extra {p:ded_80ccd1b_cap}", I, "80CCD(1B)", ("pran",), ("pran",), ref="80ccd1b"),
    Item(NPS, "80CCD(2): Employer's contribution to NPS", I, "80CCD(2)", one=True, old="d_80ccd2", ref="80ccd2"),
    Item("cch1", "80CCH(1): Own contribution to Agniveer Corpus Fund", I, "80CCH(1)", one=True, old="d_80cch", ref="80cch"),
    Item("cch2", "80CCH(2): Government contribution to Agniveer Corpus Fund", I, "80CCH(2)", one=True, old="d_80cch", ref="80cch"),
    Item("d1", "80D: Health insurance, self, spouse and children", P, "80D", ("insurer", "policy", "senior"), ("insurer", "policy"), ref="80d"),
    Item("d2", "80D: Health insurance, parents", I, "80D", ("insurer", "policy", "senior"), ("insurer", "policy"), ref="80d"),
    Item("dc1", "80D: Preventive health check-up, self and family", P, "80D", one=True, ref="80d"),
    Item("dc2", "80D: Preventive health check-up, parents", I, "80D", one=True, ref="80d"),
    Item("dm1", "80D: Medical expenses, senior citizen, self or spouse", P, "80D", one=True, ref="80d"),
    Item("dm2", "80D: Medical expenses, senior citizen parents", I, "80D", one=True, ref="80d"),
    Item("dd", "80DD: Dependant with disability", P, "80DD", ("severe", "relation", "dpan", "aadhaar", "ia", "iadate", "udid"), ("relation", "ia"), auto=True, res=True, one=True, old="d_80dd", ref="80dd"),
    Item("ddb", "80DDB: Treatment of specified disease", P, "80DDB", ("disease", "senior", "back"), ("disease",), res=True, one=True, old="d_80ddb", ref="80ddb"),
    Item("e", "80E: Interest on education loan", I, "80E", LOAN, LOAN, ref="80e"),
    Item("ee", "80EE: Interest on home loan, sanctioned in FY 2016-17", I, "80EE", LOAN, LOAN, one=True, old="d_80ee", ref="80ee"),
    Item("eea", "80EEA: Interest on affordable home loan, sanctioned April 2019 to March 2022", I, "80EEA", (*LOAN, "stamp"), (*LOAN, "stamp"), one=True, old="d_80eea", ref="80eea"),
    Item("eeb", "80EEB: Interest on electric vehicle loan", I, "80EEB", (*LOAN, "vehicle"), LOAN, one=True, old="d_80eeb", ref="80eeb"),
    Item("g1", "80G: Donation, 100% deduction, no limit", EVERY, "80G", DON, ("donee", "pan"), ref="80g"),
    Item("g2", "80G: Donation, 50% deduction, no limit", EVERY, "80G", DON, ("donee", "pan"), ref="80g"),
    Item("g3", "80G: Donation, 100% deduction, with limit", EVERY, "80G", DON, ("donee", "pan"), ref="80g"),
    Item("g4", "80G: Donation, 50% deduction, with limit", EVERY, "80G", (*DON, "arn"), ("donee", "pan", "arn"), ref="80g"),
    Item("gg", "80GG: Rent paid, no HRA received", I, "80GG", ("months", "ba"), ("months", "ba"), one=True, amt="Rent paid in the year", old="d_80gg", ref="80gg"),
    Item("gga", "80GGA: Donation for scientific research or rural development", EVERY, "80GGA", ("clause", *DON), ("clause", "donee", "pan"), ref="80gga"),
    Item("ggb", "80GGB: Political contribution by a company", ("co",), "80GGB", ("party", "ppan", "paid", "ref", "ifsc", "cash"), ("party", "ppan", "paid", "ref"), 3, ref="80ggb"),
    Item("ggc", "80GGC: Political contribution", ("ind", "huf", "firm", "coop", "aop"), "80GGC", ("party", "ppan", "paid", "ref", "ifsc", "cash"), ("party", "ppan", "paid", "ref"), ref="80ggc"),
    _audited("ia", "80-IA: Infrastructure, power and other undertakings", "80IA"),
    _audited("iab", "80-IAB: Developer of special economic zone", "80IAB"),
    Item("iac", "80-IAC: Eligible start-up", ("firm", "co"), "80IAC", ("start", "cert", "audit"), ("start", "cert", "audit"), 3, True, ref="80iac"),
    _audited("ib", "80-IB: Certain industrial undertakings", "80IB"),
    _audited("iba", "80-IBA: Affordable housing projects", "80IBA"),
    _audited("ic", "80-IC: Undertakings in special category states", "80IC"),
    _audited("ie", "80-IE: Undertakings in north-eastern states", "80IE"),
    Item("jja", "80JJA: Business of processing bio-degradable waste", EVERY, "80JJA", itr=3, due=True, ref="80jja"),
    Item("jjaa", "80JJAA: Deduction for Additional employee cost", EVERY, "80JJAA", ("audit", "year"), ("audit", "year"), 3, True, amt="Additional employee cost", ref="80jjaa"),
    Item("la1", "80LA(1): Offshore banking unit", ("co",), "80LA(1)", ("audit",), ("audit",), 3, True, ref="80la"),
    Item("la1a", "80LA(1A): Unit in IFSC", EVERY, "80LA(1A)", ("audit",), ("audit",), 3, True, ref="80la"),
    Item("m", "80M: Dividend passed on to shareholders", ("co",), "80M", itr=3, due=True, one=True, old="d_80m", ref="80m"),
    Item("p", "80P: Income of co-operative society", ("coop",), "80P", itr=3, due=True, ref="80p"),
    Item("qqb", "80QQB: Royalty of an author", I, "80QQB", ("audit",), ("audit",), 2, True, True, ref="80qqb"),
    Item("rrb", "80RRB: Royalty on patent", I, "80RRB", ("audit",), ("audit",), 2, True, True, ref="80rrb"),
    Item("tta", "80TTA: Savings account interest", P, "80TTA", auto=True, one=True, ref="80tta"),
    Item("ttb", "80TTB: Interest of senior citizen", I, "80TTB", auto=True, one=True, res=True, ref="80ttb"),
    Item("u", "80U: Client with disability", I, "80U", ("severe", "ia", "iadate", "udid"), ("ia",), auto=True, one=True, res=True, old="d_80u", ref="80u"),
]
ITEM = {d.k: d for d in LIST}
NODES = {d.node: d for d in LIST if d.k != NPS}  # key of the sheet -> item; d_80ccd2 keeps its own way
BY_NODE = {d.node: d for d in LIST}
OFFERED = [d.node for d in LIST]  # what the drop-down offers, in its order

# ---------------------------------------------------------------- the rounds, as the sheet orders them
DONATIONS = ("g1", "g2", "g3", "g4")
RENT = ("gg",)
FIRST = [n for n, d in NODES.items() if d.k not in (*DONATIONS, *RENT)]
RENT_NODES, DONATION_NODES = ["v_gg"], [f"v_{k}" for k in DONATIONS]
# Part C of Chapter VI-A except 80P: a claim makes alternate minimum tax arise (s.115JC, 115JEE)
PART_C = [f"v_{k}" for k in ("ia", "iab", "iac", "ib", "iba", "ic", "ie", "jja", "jjaa", "la1", "la1a", "qqb", "rrb")]
# The rows of before. They still take part in the return and in imports, but the drop-down offers the items above instead.
SUPERSEDED = {"d_80c", "d_80ccc", "d_80ccd1", *(f"d_{k}" for k in (
    "80ccd1b", "80cch", "80d", "80dd", "80ddb", "80e", "80ee", "80eea", "80eeb", "80g", "80gg", "80gga", "80ggb", "80ggc", "80ia", "80iab", "80iac", "80ib", "80iba", "80ic", "80ie",
    "80jja", "80jjaa", "80la", "80m", "80p", "80pa", "80qqb", "80rrb", "80u"))}
SALARY = ("sal_detail", "sal_monthly", "sal_form16")
_FACTS = ("gti", "ltcg_112a", "os_115a", "salary_basic_da", "business", "savings_interest", "deposit_interest", "os_dividends", *SALARY)
_SHARED = ("group_80cce", "d_80ccd1", "d_80ccd1b", "d_80cch", "d_80d", "d_80qqb", "d_80rrb")  # rows of before that use up a common limit


def depends_on(key: str) -> tuple[str, ...]:
    """The nodes that must be known before the rows of this node can be worked out."""
    if key in RENT_NODES:
        return (*_FACTS, *_SHARED, "adjusted_ti_80gg")
    if key in DONATION_NODES:
        return (*_FACTS, *_SHARED, "adjusted_ti_80gg", "v_gg", "adjusted_gti_80g", "d_80g")
    return (*_FACTS, *_SHARED)


def offered(status: str, resident: bool = True) -> list[Item]:
    """The list of this kind of client, in its order."""
    return [d for d in LIST if status in d.statuses and (resident or not d.res)]


def room_for(key: str, here: set[str]) -> bool:
    """May another row of this type be added? here: the row types the sheet has already."""
    d = NODES.get(key)
    if d is None:
        return key not in here
    return not d.one or key not in here and d.old not in here


def refusal(regime: str) -> str:
    return "old regime only" if regime == "new" else f"not under s.{regime}"


def cch_label(data: dict | None) -> str:
    """The name of a row of before under 80CCH: its details say whose contribution it was. "" if they do not."""
    kinds = {i.get("kind") for i in (data or {}).get("items") or [] if num(i.get("amount"))}
    names = [ITEM[k].label for kind, k in (("own", "cch1"), ("government", "cch2")) if kind in kinds]
    return names[0] if len(names) == 1 else "80CCH(1) and 80CCH(2): Own and Government contribution to Agniveer Corpus Fund" if names else ""


# ---------------------------------------------------------------- the rules
def rupee(x) -> Decimal:
    return Decimal(math.floor(Decimal(x) + Decimal("0.5")))


def num(v) -> Decimal:
    """An amount in whole rupees; blank, negative or no number: 0."""
    try:
        n = rupee(to_decimal(v))
    except ValidationError:
        return ZERO
    return n if n > 0 else ZERO


def inr(v) -> str:
    from .engine import indian  # the engine uses this module
    return indian(rupee(v))


@dataclass
class Used:
    """What the rows of before have taken of a limit the new rows share."""
    c: Decimal = ZERO
    ccd1: Decimal = ZERO
    ccd1b: Decimal = ZERO
    cch: Decimal = ZERO
    d_self: Decimal = ZERO
    d_parents: Decimal = ZERO
    checkup: Decimal = ZERO
    donations: Decimal = ZERO  # of the qualifying limit
    qqb: Decimal = ZERO
    rrb: Decimal = ZERO


@dataclass
class Facts:
    """What the main sheet says, so that nobody is asked again."""
    p: Callable[[str], Decimal]  # a figure of the rule table for this status and regime
    text: Callable[[str], str]  # the same for a date
    allowed: Callable[[str], bool]  # does the regime allow the section
    status: str = INDIVIDUAL
    gti: Decimal = ZERO  # without income at special rates and gains u/s 111A, 112, 112A
    basic_da: Decimal = ZERO
    salary_171: Decimal = ZERO
    hra: bool = False
    business: bool = False
    savings: Decimal = ZERO
    deposits: Decimal = ZERO
    senior: bool = False
    resident: bool = True
    on_time: bool = True
    government: bool = False
    dividends: Decimal | None = None
    refused: str = "in the new regime"
    other: Decimal = ZERO  # deductions of the rows of before
    used: Used = field(default_factory=Used)


def calc(f: Facts, given: list[dict]) -> dict:
    """given: [{"k", "v", box: value ...}] in the order of the sheet. The amounts allowed, and what is wrong or worth saying."""
    gti, pay, p, used = num(f.gti), num(f.basic_da), f.p, f.used
    R = [(ITEM[r["k"]], num(r.get("v")), r) for r in given]
    out, notes, errors = [ZERO] * len(R), [], []
    note = lambda i, words: notes.append({"i": i, "text": words})
    bad = lambda i, words: errors.append({"i": i, "text": words})
    box = lambda r, name: num(r.get(name))

    on = []
    for i, (d, _, r) in enumerate(R):
        ok = False
        if f.status not in d.statuses or d.res and not f.resident:
            note(i, "Not allowed for this client.")
        elif not f.allowed(d.section):
            note(i, f"Not allowed {f.refused}. Saved for comparison.")
        elif d.due and not f.on_time:
            note(i, "Not allowed, because the return is filed after the due date (s.80AC).")
        else:
            ok = True
        on.append(ok)

    def share(which, limit, wanted=lambda paid, r: paid) -> Decimal:
        """One limit shared by the rows, in order. limit None: there is none. Returns what they took of it."""
        taken = ZERO
        for i, (d, paid, r) in enumerate(R):
            if not on[i] or not (which(d) if callable(which) else d.k in which):
                continue
            want = wanted(paid, r) if not getattr(wanted, "by_item", False) else wanted(d, paid)
            out[i] = want if limit is None else min(want, max(limit - taken, ZERO))
            taken += out[i]
            if want > out[i]:
                note(i, f"Limited to {inr(out[i])}.")
        return taken

    def within(is_it, limit):
        """A limit of its own for some of the rows, inside the limit they share with others."""
        left = [max(limit, ZERO)]

        def wanted(d, paid):
            if not is_it(d):
                return paid
            v = min(paid, left[0])
            left[0] -= v
            return v
        wanted.by_item = True
        return wanted

    has = lambda k: next((i for i, (d, _, _) in enumerate(R) if d.k == k and on[i]), None)

    # 80C, 80CCC and 80CCD(1) have one limit together. 80CCD(1): a share of salary, or of income where there is no salary
    if any(d.group_c and on[i] for i, (d, _, _) in enumerate(R)):
        own = rupee(pay * p("ded_80ccd1_salary_pct") / 100 if pay else gti * p("ded_80ccd1_income_pct") / 100) if has("ccd1") is not None else ZERO
        share(lambda d: d.group_c, p("cap_80cce") - used.c, within(lambda d: d.k == "ccd1", own - used.ccd1))
    if has("ccd1b") is not None:
        share(("ccd1b",), p("ded_80ccd1b_cap") - used.ccd1b)
    if has(NPS) is not None:
        share((NPS,), rupee(pay * p("ded_80ccd2_pct_govt" if f.government else "ded_80ccd2_pct") / 100))
        if not pay:
            note(has(NPS), "Enter basic and DA in the salary form.")
    if has("cch1") is not None or has("cch2") is not None:
        share(("cch1", "cch2"), rupee(num(f.salary_171) * p("ded_80cch_pct") / 100) - used.cch)

    # 80D: one limit for the family and one for parents, higher where a senior citizen is covered. Check-ups have one limit in
    # all, inside these two
    if any(d.section == "80D" and on[i] for i, (d, _, _) in enumerate(R)):
        check = within(lambda d: d.k.startswith("dc"), p("ded_80d_preventive") - used.checkup)
        for ks, key, own_age, taken in ((("d1", "dc1", "dm1"), "ded_80d_self", True, used.d_self), (("d2", "dc2", "dm2"), "ded_80d_parents", False, used.d_parents)):
            old60 = own_age and f.senior or any(on[i] and d.k in ks and (r.get("senior") or d.k.startswith("dm")) for i, (d, _, r) in enumerate(R))
            share(ks, p(f"{key}_senior" if old60 else key) - taken, check)

    for k in ("dd", "u"):
        if (i := has(k)) is not None:
            out[i] = p(f"ded_80{k}_severe" if R[i][2].get("severe") else f"ded_80{k}")
    if (i := has("ddb")) is not None:
        share(("ddb",), p("ded_80ddb_cap_senior" if R[i][2].get("senior") else "ded_80ddb_cap"), lambda paid, r: max(ZERO, paid - box(r, "back")))
    share(("e",), None)
    for k, taken in (("ee", ZERO), ("eea", ZERO), ("eeb", ZERO), ("qqb", used.qqb), ("rrb", used.rrb)):
        if has(k) is not None:
            share((k,), p(f"ded_80{k}_cap") - taken)
    if (i := has("tta")) is not None:
        out[i] = ZERO if f.senior else min(p("ded_80tta_cap"), num(f.savings))
        if f.senior:
            note(i, "Senior citizens use 80TTB instead.")
    if (i := has("ttb")) is not None:
        out[i] = min(p("ded_80ttb_cap"), num(f.savings) + num(f.deposits)) if f.senior else ZERO
        if not f.senior:
            note(i, "Only for a resident aged 60 or above.")
    if has("jjaa") is not None and f.business:
        pct = p("ded_80jjaa_pct")
        share(("jjaa",), None, lambda paid, r: rupee(paid * pct / 100))
    share(("ia", "iab", "iac", "ib", "iba", "ic", "ie", "jja", "la1", "la1a", "m", "p"), None)
    if (i := has("m")) is not None and f.dividends is not None and R[i][1] > num(f.dividends):
        note(i, f"More than the dividends shown under other sources, {inr(f.dividends)}. Please check.")

    # Donations: a larger sum in cash is not allowed in 80G and 80GGA. No cash at all for political contributions
    cash_limit = p("ded_80g_cash_limit") if any(d.k in (*DONATIONS, "gga") for d, _, _ in R) else ZERO

    def given_away(paid, r):
        cash = min(paid, box(r, "cash"))
        return paid - cash + (ZERO if box(r, "cash") > cash_limit else cash)

    if f.business:
        for i, (d, _, _) in enumerate(R):
            if d.k == "gga" and on[i]:
                note(i, "Not allowed with business income. Claim it u/s 35 in business.")
    else:
        share(("gga",), None, given_away)
    share(("ggb", "ggc"), None, lambda paid, r: paid - min(paid, box(r, "cash")))

    # 80GG and 80G use the income left after the other deductions
    left = lambda: max(ZERO, gti - num(f.other) - sum(out, ZERO))
    if (i := has("gg")) is not None:
        if f.hra:
            note(i, "Not allowed for the months HRA is claimed.")
        else:
            months, income = min(Decimal(12), box(R[i][2], "months")), left()
            a_month, part, over = p("ded_80gg_monthly"), p("ded_80gg_income_pct"), p("ded_80gg_rent_excess_pct")
            out[i] = max(ZERO, rupee(min(a_month * months, income * part / 100, R[i][1] - income * over / 100 * months / 12)))
            note(i, f"Lowest of {inr(a_month)} a month, {part.normalize():f}% of income, and rent less {over.normalize():f}% of income: {inr(out[i])}.")
    limit = ZERO
    if any(d.k in DONATIONS and on[i] for i, (d, _, _) in enumerate(R)):
        half = p("ded_80g_half_pct") / 100
        limit = rupee(left() * p("ded_80g_qualifying_pct") / 100)
        halved = lambda paid, r: rupee(given_away(paid, r) * half)
        share(("g1",), None, given_away)
        share(("g2",), None, halved)
        taken = share(("g3",), limit - used.donations, given_away)
        share(("g4",), rupee(max(limit - used.donations - taken, ZERO) * half), halved)

    for i, (d, paid, r) in enumerate(R):
        cash = box(r, "cash")
        if not d.auto and not paid:
            bad(i, "Enter the amount, or remove the row.")
        if cash > paid:
            bad(i, "Cash cannot be more than the amount.")
        if on[i] and cash > 0 and d.k in ("ggb", "ggc"):
            note(i, "Cash is not allowed.")
        if on[i] and d.k in (*DONATIONS, "gga") and cash > cash_limit:
            note(i, f"Cash above {inr(cash_limit)} is not allowed.")
        day = str(r.get("date") or "")
        if d.k in ("ee", "eea", "eeb") and day and not f.text(f"ded_80{d.k}_from") <= day <= f.text(f"ded_80{d.k}_to"):
            bad(i, "Loan sanction date is outside the allowed period.")
        if d.k == "ee" and box(r, "loan") > p("ded_80ee_loan_max"):
            bad(i, f"Loan cannot be more than {_lakh(p('ded_80ee_loan_max'))}.")
        if d.k == "eea" and box(r, "stamp") > p("ded_80eea_stamp_value_max"):
            bad(i, f"Stamp duty value cannot be more than {_lakh(p('ded_80eea_stamp_value_max'))}.")
        if d.k == "iac" and r.get("start") and str(r["start"]) <= f.text("ded_80iac_from"):
            bad(i, f"The start-up must be incorporated after {_day(f.text('ded_80iac_from'))}.")
        if d.k == "jjaa" and on[i] and not f.business:
            bad(i, "80JJAA is allowed only against business income, and this return has none.")
        if d.k == "jjaa" and str(r.get("year") or "").strip() not in ("", "1", "2", "3"):
            bad(i, "The year of employment is 1, 2 or 3.")
        missing = [BOX[b][0] for b in d.need if str(r.get(b) if r.get(b) is not None else "").strip() == ""] if out[i] else []
        if missing:
            note(i, f"The return also asks for: {', '.join(missing)}.")
    if has("ee") is not None and has("eea") is not None:
        bad(has("eea"), "Claim only one: 80EE or 80EEA.")
    for d in LIST:
        same = [i for i, (x, _, _) in enumerate(R) if x.k == d.k]
        if d.one and len(same) > 1:
            bad(same[-1], "Add this only once.")
    total = sum(out, ZERO)
    return {"rows": out, "sum": total, "total": min(total, gti), "limited": total > gti, "limit80G": limit, "form": max([1, *(d.itr for d, _, _ in R)]), "errors": errors, "notes": notes}


def _lakh(v) -> str:
    return f"{(Decimal(v) / 100000).normalize():f} lakh"


def _day(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{d.day} {d:%B %Y}"


def needed(d: Item, boxes: dict) -> list[str]:
    """The boxes the return asks for that are still blank."""
    return [b for b in d.need if str(boxes.get(b) if boxes.get(b) is not None else "").strip() == ""]


# ---------------------------------------------------------------- on the sheet
def rows_of(engine) -> list:
    """The rows of the items, in the order in which they stand on the sheet."""
    found = [r for key in NODES for r in engine.rows_by_node.get(key, [])]
    return sorted(found, key=lambda r: (r.position, r.id))


def boxes_of(engine, row) -> dict:
    sd = engine.schedules.get(row.id)
    return dict(sd.data or {}) if sd is not None else {}


class Rounds:
    """The rows of the items worked out for one run of the engine: a calc() for each round, kept until the run ends."""

    def __init__(self, engine):
        self.e, self.done, self.rows = engine, {}, rows_of(engine)
        self.at = {r.id: i for i, r in enumerate(self.rows)}

    def facts(self) -> Facts:
        e = self.e
        t = lambda k: e.totals.get(k, ZERO)
        out = lambda k, name: sum((Decimal(e.outputs.get(r.id, {}).get(name) or 0) for key in SALARY for r in e.rows_by_node.get(key, [])), ZERO) if k == "salary" else \
            sum((Decimal(e.outputs.get(r.id, {}).get(name) or 0) for r in e.rows_by_node.get(k, [])), ZERO)
        sides = [e.outputs.get(r.id, {}).get("sides") or {} for r in e.rows_by_node.get("d_80d", [])] if t("d_80d") else []
        side = lambda who, name: sum((Decimal((s.get(who) or {}).get(name) or 0) for s in sides), ZERO)
        given = [e.outputs.get(r.id, {}).get("allowed") or {} for r in e.rows_by_node.get("d_80g", [])] if t("d_80g") else []
        half = e.rules.param(e.regime, "ded_80g_half_pct") / 100
        used = Used(c=t("group_80cce"), ccd1=t("d_80ccd1"), ccd1b=t("d_80ccd1b"), cch=t("d_80cch"), d_self=side("self", "allowed"), d_parents=side("parents", "allowed"),
                    checkup=side("self", "preventive") + side("parents", "preventive"), donations=sum((Decimal(g.get("100_limit") or 0) + Decimal(g.get("50_limit") or 0) / half for g in given), ZERO),
                    qqb=t("d_80qqb"), rrb=t("d_80rrb"))
        due = any(ITEM[NODES[r.sheet_node.key].k].due for r in self.rows)
        resident = bool(e.context_flag("is_resident", None))
        return Facts(
            p=lambda key: e.rules.param(e.regime, key), text=lambda key: e.rules.param_text(e.regime, key), allowed=lambda section: e.rules.allowed(e.regime, section),
            status=e.status, gti=max(t("gti") - t("ltcg_112a") - t("os_115a"), ZERO), basic_da=t("salary_basic_da"), salary_171=out("salary", "s17_1"), hra=out("salary", "hra_exempt") > 0,
            business=t("business") > 0, savings=t("savings_interest"), deposits=t("deposit_interest"), senior=e.status == INDIVIDUAL and resident and bool(e.context_flag("is_senior", None)),
            resident=resident, on_time=not due or e.first_filed() <= e.due_date(), government=bool(e.context_flag("is_govt_employer", None)), dividends=t("os_dividends"),
            refused="in the new regime" if e.regime == "new" else f"under s.{e.regime}", used=used)

    def of(self, key: str) -> dict:
        """The calc() of the round this node belongs to. `other`: the rows of before (and 80CCD(2)), as the sheet has added them up."""
        name = "donations" if key in DONATION_NODES else "rent" if key in RENT_NODES else "first"
        if name not in self.done:
            facts = self.facts()
            if name != "first":
                mine = sum((self.e.totals.get(k, ZERO) for k in [*FIRST, *(RENT_NODES if name == "donations" else [])]), ZERO)
                facts = replace(facts, other=max(facts.gti - self.e.totals.get("adjusted_gti_80g" if name == "donations" else "adjusted_ti_80gg", ZERO) - mine, ZERO))
            self.done[name] = calc(facts, [{**boxes_of(self.e, r), "k": NODES[r.sheet_node.key].k, "v": r.value} for r in self.rows])
        return self.done[name]

    def allowed(self, row) -> Decimal:
        return self.of(row.sheet_node.key)["rows"][self.at[row.id]]

    def said(self, row) -> dict:
        """{"errors", "notes"} of a row, from the round that works it out."""
        if row.id not in self.at:
            return {"errors": [], "notes": []}
        found, i = self.of(row.sheet_node.key), self.at[row.id]
        return {k: [x["text"] for x in found[k] if x["i"] == i] for k in ("errors", "notes")}

    @property
    def form(self) -> int:
        """The lowest return form the rows need: 1, 2 or 3."""
        return max([1, *(NODES[r.sheet_node.key].itr for r in self.rows)])


# ---------------------------------------------------------------- the window behind "..."
class DeductionItem(Schedule):
    """The boxes of one item. The amount is the figure of the row itself, so it is never kept here."""
    item: Item
    KINDS = {"n": amount, "t": text, "d": date, "c": boolean}

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "", "fields": [self.KINDS[BOX[b][1]](b, BOX[b][0]) for b in self.item.box]}] if self.item.box else []}

    def clean(self, data: dict) -> dict:
        out = {}
        for b in self.item.box:
            label, kind = BOX[b]
            v = (data or {}).get(b)
            if kind == "c":
                out[b] = self._clean_value({"type": "bool"}, v)
            elif kind == "d":
                day = self._clean_value({"type": "date", "label": label}, v)
                out[b] = day.isoformat() if day else ""
            elif kind == "n":  # blank is not 0: the return asks for a balance, and 0 is an answer
                n = None if v is None or str(v).strip() == "" else rupee(to_decimal(v, label))
                if n is not None and n < 0:
                    raise ValidationError(f"{label}: cannot be negative.")
                out[b] = None if n is None else str(n)
            else:
                out[b] = " ".join(str(v or "").split())[:200]
                if b in UPPER:
                    out[b] = out[b].upper().replace(" ", "")
        return out

    def compute(self, d, ctx):
        return {}


for _d in NODES.values():
    register(type(f"Deduction_{_d.k}", (DeductionItem,), {"code": f"via_{_d.k}", "title": _d.label.replace("{p:ded_80ccd1b_cap}", "over the common limit"), "item": _d}))


def is_item(row) -> bool:
    return row.sheet_node.key in NODES


def window(comp, row, engine=None) -> dict:
    """What the window shows beside the boxes: the item, what is allowed at the moment, and what is wrong."""
    from .engine import Engine
    from .labels import Labels
    if engine is None:
        engine = Engine(comp)
        engine.run()
    d = NODES[row.sheet_node.key]
    fill = Labels(engine.rules, engine.regime, engine)
    return {"label": fill.text(row.sheet_node), "auto": d.auto, "amt": d.amt or "Amount", "boxes": [{"name": b, "label": BOX[b][0], "type": BOX[b][1], "upper": b in UPPER} for b in d.box],
            "lists": {b: suggestions(b) for b in d.box if suggestions(b)}, "allowed": engine.row_values.get(row.id, ZERO), **engine.deductions.said(row)}


def _entered(row, data: dict) -> tuple[Decimal | None, dict]:
    """(the amount, the boxes) as typed in the window."""
    from .schedule_registry import get
    boxes, value = get(row.sheet_node.schedule_code).clean(data), row.value
    if "amount" in data and not NODES[row.sheet_node.key].auto:
        typed = data["amount"]
        value = None if typed is None or str(typed).strip() == "" else rupee(to_decimal(typed, "Amount"))
        if value is not None and value < 0:
            raise ValidationError("Amount: cannot be negative.")
    return value, boxes


def preview(comp, row, data: dict) -> dict:
    """The window for what is typed and not yet saved."""
    from .engine import Engine
    from .models import ScheduleData
    value, boxes = _entered(row, data)
    engine = Engine(comp)
    live = engine.row_by_id[row.id]
    live.value = value
    engine.schedules[row.id] = ScheduleData(computation=comp, row=live, schedule_code=row.sheet_node.schedule_code, data=boxes)
    engine.run()
    return window(comp, live, engine)


def suggestions(box: str) -> list[str]:
    """Words the return knows, offered while typing. Anything else may be typed; the return file then asks for one of these."""
    from .schedules import DISEASES, GGA_CLAUSES
    return {"relation": list(RELATIONS), "disease": [name for _, name in DISEASES if name], "clause": [name for _, name in GGA_CLAUSES if name]}.get(box, [])


RELATIONS = {"Spouse": "1", "Son": "2", "Daughter": "3", "Father": "4", "Mother": "5", "Brother": "6", "Sister": "7"}


def store(comp, row, data: dict, source: str = "MANUAL") -> dict:
    """The amount goes to the row, the boxes behind it. Errors of the item do not stop saving: they stay in red on the row."""
    from .models import ScheduleData
    from .schedule_registry import get
    sched = get(row.sheet_node.schedule_code)
    row.value, boxes = _entered(row, data)
    row.source = source
    row.save()
    if boxes != sched.clean({}) or ScheduleData.objects.filter(row=row).exists():
        sd, _ = ScheduleData.objects.get_or_create(row=row, defaults={"computation": comp, "schedule_code": sched.code})
        sd.schedule_code, sd.data, sd.outputs = sched.code, boxes, {}
        sd.save()
    return boxes
