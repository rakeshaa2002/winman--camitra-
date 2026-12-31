"""
What is still to be done for TDS and TCS in the whole firm, and by when: tax to deposit, returns to file, certificates to give, requests at
TRACES to look after, forms by PAN. One place for the dashboard, the reminders and the tasks, so that they never disagree.

Everything is read for all TANs at once. A firm can have two thousand of them, so nothing here asks the database once for each.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Sum
from django.db.models.functions import TruncMonth

from apps.core import clock
from apps.gst.periods import MONTH, Period, financial_year, start_of
from apps.portal.models import PendingRequest

from .. import law, returns
from ..bypan import service as bypan
from ..bypan import tax as bypan_tax
from ..certs import firm as certs
from ..filing import asked, service
from ..models import DRAFT, FILED, READY, REVIEW, PanForm, TanRegistration, TdsCertificate, TdsDeduction, TdsDueDate, TdsReturn

ZERO = Decimal(0)
D = TdsDueDate
DEPOSIT, STATEMENT, CERTIFICATE, REQUEST = D.DEPOSIT, D.STATEMENT, D.CERTIFICATE, "REQUEST"
BEFORE_FILING = (DRAFT, REVIEW, READY)
NOT_BEGUN = "NOT_BEGUN"


@dataclass
class Due:
    """One thing to do, with its last day. day None: no last day is loaded for it."""
    what: str
    day: dt.date | None
    client: str
    who: int | None                 # the person in charge
    tan: int | None = None
    purpose: str = ""
    form: str = ""                  # the number of the form or certificate
    fy: str = ""
    quarter: int = 0
    period: str = ""                # November 2026, or Q3 2026-27
    amount: Decimal = ZERO
    count: int = 0
    link: str = ""
    begun: bool = True
    demo: bool = False
    more: dict = field(default_factory=dict)

    def late(self, today: dt.date) -> bool:
        return bool(self.day and self.day < today)


class Office:
    """The TANs of a firm with what is due for them. Each part is read when it is asked for, once."""

    def __init__(self, firm, tans=None):
        self.firm, self.today = firm, clock.today()
        found = TanRegistration.objects.filter(firm=firm, client__unsaved=False) if tans is None else tans
        self.tans: dict[int, TanRegistration] = {t.pk: t for t in found.select_related("client", "in_charge")}
        self.all = tans is None
        self.government = {t.pk: returns.government(t) for t in self.tans.values()}
        self._new = list(TanRegistration.objects.filter(firm=firm, client__unsaved=True).values_list("pk", flat=True)) if tans is None else []  # files nobody has saved yet
        self._days: dict = {}

    def _mine(self, rows, path: str = "tan"):
        if not self.all:
            return rows.filter(**{f"{path}__in": list(self.tans)})
        rows = rows.filter(**{f"{path}__firm": self.firm})
        return rows.exclude(**{f"{path}__in": self._new}) if self._new else rows  # a short list and no join: the join took ten times as long with many TANs

    def last_day(self, what: str, purpose: str, period: Period, tan: int | None = None) -> dt.date | None:
        key = (what, purpose, period.start, period.end, self.government.get(tan, False))
        if key not in self._days:
            self._days[key] = law.due(self.firm.pk, what, purpose, period, key[-1])
        return self._days[key]

    def _due(self, what: str, tan: int, day, **more) -> Due:
        t = self.tans[tan]
        return Due(what, day, t.client.name + (f", {t.branch}" if t.branch else ""), t.in_charge_id, tan, demo=t.demo, **more)

    # ------------------------------------------------------------ the tax

    def deposits(self) -> list[Due]:
        """Tax that was deducted and has no challan yet, for each TAN, form and month."""
        rows = self._mine(TdsDeduction.objects.filter(challan=None, total__gt=0, deducted_on__isnull=False, ret__superseded=False), "ret__tan")
        out = []
        for r in rows.order_by().annotate(m=TruncMonth("deducted_on")).values("ret__tan", "ret__purpose", "m").annotate(tax=Sum("total")):
            month = Period.containing(MONTH, r["m"])
            out.append(self._due(DEPOSIT, r["ret__tan"], self.last_day(DEPOSIT, r["ret__purpose"], month, r["ret__tan"]), purpose=r["ret__purpose"], fy=financial_year(month.start), quarter=month.quarter,
                                 period=month.label, amount=r["tax"], link=f"/tds/{r['ret__tan']}/payments?month={month.start:%Y-%m}"))
        return out

    # ------------------------------------------------------------ the returns

    def quarters(self, fy: str) -> dict[tuple[int, str, int], dict]:
        """Every form of a year that is begun or expected: {(TAN, purpose, quarter): the return that counts, or what is expected}."""
        year = start_of(fy)
        before = financial_year(year - dt.timedelta(days=1))
        found: dict = {}
        used: dict = defaultdict(set)
        with_rows = set(self._mine(TdsDeduction.objects.filter(ret__fy__in=(before, fy)), "ret__tan").order_by().values_list("ret_id", flat=True).distinct())
        rows = self._mine(TdsReturn.objects.filter(fy__in=(before, fy))).order_by("number").values("id", "tan_id", "purpose", "fy", "quarter", "status", "kind", "locked", "filed_on", "token_no", "number", "superseded")
        for r in rows:
            if r["id"] in with_rows or r["locked"]:
                used[(r["tan_id"], r["purpose"])].add((r["fy"], r["quarter"]))
            if r["fy"] == fy:
                key = (r["tan_id"], r["purpose"], r["quarter"])
                earlier = found.get(key, {})
                r["regular_on"] = earlier.get("regular_on") or r["filed_on"]  # a correction after it does not make the quarter late
                r["filled"] = r["id"] in with_rows or r["locked"]
                found[key] = r
        for (tan, purpose), quarters in used.items():
            first = min(quarters)
            for quarter in (1, 2, 3, 4):
                period = returns.period_of(fy, quarter)
                if period.start <= self.today and (fy, quarter) > first and (tan, purpose, quarter) not in found:
                    found[(tan, purpose, quarter)] = {"id": None, "tan_id": tan, "purpose": purpose, "fy": fy, "quarter": quarter, "status": NOT_BEGUN, "locked": False, "filled": False, "filed_on": None, "regular_on": None}
        for (tan, purpose, quarter), r in found.items():
            r["expected"] = r["filled"] or bool(r["regular_on"]) or any(q < (fy, quarter) for q in used[(tan, purpose)])
            r["due"] = self.last_day(STATEMENT, purpose, returns.period_of(fy, quarter), tan)
            r["late"] = bool(r["due"] and not r["regular_on"] and r["expected"] and self.today > r["due"])
        return found

    def statements(self) -> list[Due]:
        """The returns that are not filed yet, of this year and of the years before it."""
        this = financial_year(self.today)
        years = {this, financial_year(start_of(this) - dt.timedelta(days=1))}
        years |= set(self._mine(TdsReturn.objects.filter(locked=False, superseded=False, deductions__isnull=False)).order_by().values_list("fy", flat=True).distinct())
        out = []
        for fy in sorted(years):
            for (tan, purpose, quarter), r in self.quarters(fy).items():
                if r["status"] not in (*BEFORE_FILING, NOT_BEGUN) or not r["expected"]:
                    continue
                if not r["filled"] and self.today <= returns.period_of(fy, quarter).end:
                    continue  # the quarter still runs, and nothing was deducted yet
                correction = bool(r["regular_on"])
                out.append(self._due(STATEMENT, tan, None if correction else r["due"], purpose=purpose, form=law.form_of_year(purpose, fy).number, fy=fy, quarter=quarter, period=f"Q{quarter} {fy}", begun=r["filled"],
                                     link=f"/tds/returns/{r['id']}" if r["id"] else f"/tds/{tan}?fy={fy}", more={"status": r["status"], "correction": correction}))
        return out

    # ------------------------------------------------------------ after filing

    def certificates(self) -> list[Due]:
        """The certificates that are not given yet, for each filed return that leads to some."""
        by_pk = self.tans
        return [self._due(CERTIFICATE, x["tan_id"], x["due"], purpose=x["purpose"], form=x["form"], fy=x["fy"], quarter=x["quarter"], period=x["fy"] if x["yearly"] else f"Q{x['quarter']} {x['fy']}",
                          count=x["needed"] - x["sent"], link=f"/tds/returns/{x['id']}?tab=certificates")
                for x in certs.overview(self.firm, {}, None)["rows"] if x["needed"] > x["sent"] and x["tan_id"] in by_pk]

    def follow_ups(self) -> list[Due]:
        """Requests at TRACES that can be ready, and filed returns of which nobody has looked yet what became of them."""
        out = []
        rows = self._mine(PendingRequest.objects.filter(tds_return__isnull=False, status__in=(asked.WAITING, asked.READY)), "tds_return__tan").select_related("tds_return")
        for p in rows:
            r = p.tds_return
            out.append(self._due(REQUEST, r.tan_id, asked.look_on(p) or self.today, purpose=r.purpose, form=law.form_of_year(r.purpose, r.fy).number, fy=r.fy, quarter=r.quarter, period=f"Q{r.quarter} {r.fy}", count=1,
                                 link=f"/tds/returns/{r.pk}?tab=filing", more={"about": p.get_source_display(), "ready": p.status == asked.READY}))
        for r in self._mine(TdsReturn.objects.filter(status=FILED, superseded=False)).defer("as_filed"):
            if day := service.look_on(r):
                out.append(self._due(REQUEST, r.tan_id, day, purpose=r.purpose, form=law.form_of_year(r.purpose, r.fy).number, fy=r.fy, quarter=r.quarter, period=f"Q{r.quarter} {r.fy}", count=1,
                                     link=f"/tds/returns/{r.pk}?tab=filing", more={"about": "Was it accepted?", "ready": False}))
        return out

    # ------------------------------------------------------------ by PAN, without a TAN

    def by_pan(self) -> list[Due]:
        """Form 141 and the ones before it: the form itself, then its certificates. The person who began the form is in charge."""
        out = []
        for f in bypan.with_all(PanForm.objects.filter(firm=self.firm).exclude(status=PanForm.NOT_FILED)):
            common = {"purpose": f.purpose, "form": law.form(f.purpose, f.day).number, "fy": f.fy, "period": Period.containing(MONTH, f.month).label, "link": f"/tds/by-pan/{f.pk}", "demo": f.demo}
            rows = list(f.rows.all())
            if f.status == PanForm.DRAFT:
                if tax := sum((r.total for r in rows), ZERO):
                    out.append(Due(STATEMENT, bypan_tax.due(f), f.client.name, f.created_by_id, amount=tax, more={"by_pan": True, "status": f.status}, **common))
                continue
            left = sum(1 for c in bypan.certificates(f, rows) if c["state"] not in (TdsCertificate.SENT, "NO_PAN"))
            if left:
                common["form"] = bypan.certificate_name(f)
                out.append(Due(CERTIFICATE, bypan_tax.due(f, CERTIFICATE), f.client.name, f.created_by_id, count=left, more={"by_pan": True}, **common))
        return out

    def everything(self) -> list[Due]:
        return [*self.deposits(), *self.statements(), *self.certificates(), *self.follow_ups(), *self.by_pan()]
