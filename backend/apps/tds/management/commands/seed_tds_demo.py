"""
manage.py seed_tds_demo -- one demo firm with made-up data, to look around in the TDS and TCS module: a company with two TANs, the returns of
two years under both Acts, a default, a correction, and one form without a TAN. What it holds stands in demo.json.

Everything goes through the services the screens use, so it is as if two people had typed it. Its pages and files say "Demo".
For a computer to try things out on. It refuses to run on a live site.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core import clock
from apps.core.context import acting_as
from apps.core.models import Client, Firm, User
from apps.core.reading import one_job
from apps.gst.periods import MONTH, Period, month_start
from apps.tds import bank, challans, deductions, deductor, law, people, returns, salary
from apps.tds.bypan import service as by_pan
from apps.tds.bypan import tax
from apps.tds.correct import base
from apps.tds.filing import justify, service
from apps.tds.firm import reminders, tasks
from apps.tds.making import writer
from apps.tds.models import OLD_LAW, TanRegistration, TdsDueDate, TdsReturn

DATA = Path(__file__).resolve().parents[2] / "demo.json"
PASSWORD = "camitra-demo"


class Demo:
    def __init__(self, given: dict, password: str):
        self.given, self.serials = given, defaultdict(int)
        self.firm = Firm.objects.create(name=given["firm"])
        self.users = {}
        for name, role, first in given["users"]:
            self.users[name] = User.objects.create_user(username=name, password=password, firm=self.firm, role=role, first_name=first)
        self.preparer, self.reviewer = (next(u for u in self.users.values() if u.role == r) for r in ("preparer", "reviewer"))

    def make(self):
        g = self.given
        with acting_as(self.preparer):
            self.company = Client.objects.create(firm=self.firm, **{k: v if k != "date_of_birth" else dt.date.fromisoformat(v) for k, v in g["company"].items()})
            self.tans = {k: self._tan(v) for k, v in g["tans"].items()}
            self.people = {k: people.save(self.company, v) for k, v in g["people"].items()}
            corrections = [(ret, spec["correction"]) for spec in g["returns"] for ret in self._returns(spec) if spec.get("correction")]
            for ret, spec in corrections:
                self._correct(ret, spec)
            self._by_pan(g["by_pan"])
        with acting_as(self.reviewer):
            tasks.create(self.firm, {**g["tasks"], "reviewer": self.reviewer.pk})
        reminders.run(self.firm)

    def _tan(self, spec: dict) -> TanRegistration:
        tan = returns.add_tan(self.company, {"tan": spec["tan"], "branch": spec["branch"], "deductor_type": spec["deductor_type"], "in_charge": self.users[spec["in_charge"]].pk})
        tan.demo = True
        tan.save()
        for fy in self.given["years"]:
            known = {b.key for part in deductor.boxes(law.of_year(fy).code, tan.deductor_type) for b in part}
            deductor.save(tan, fy, {k: v for k, v in self.given["deductor"].items() if k in known})
        return tan

    # ------------------------------------------------------------ returns

    def _returns(self, spec: dict) -> list[TdsReturn]:
        out = []
        for n, quarter in enumerate(spec["quarters"]):
            ret = returns.open_(self.tans[spec["tan"]], spec["purpose"], spec["fy"], quarter)
            rows = spec.get("rows") or [[*r[:3], day, r[3]] for day in self._month_ends(ret) for r in spec["every_month"]]
            by_month = self._fill(ret, rows, spec)
            for who, figures in (spec.get("salaries") or {}).items() if quarter == spec["quarters"][-1] else ():
                salary.change(ret, figures, self.people[who])
            if spec.get("filed"):
                self._filed(ret, *spec["filed"][n], spec, by_month)
            out.append(ret)
        return out

    @staticmethod
    def _month_ends(ret: TdsReturn) -> list[str]:
        start = returns.period_of(ret.fy, ret.quarter).start
        return [Period.containing(MONTH, month_start(start, n)).end.isoformat() for n in range(3)]

    def _fill(self, ret: TdsReturn, rows: list, spec: dict) -> dict:
        """The payments, and for each month one challan with what was deducted in it. Under the 1961 Act a challan has one section."""
        given = []
        for who, code, amount, day, *more in rows:
            tax, rate, extra = (*more, None, None, None)[:3]
            given.append({"deductee": self.people[who].pk, "code": code, "amount": amount, "paid_on": day, **({"tax": tax} if tax is not None else {}), **({"rate": rate} if rate is not None else {}),
                          **({"extra": extra} if extra else {})})
        deductions.save(ret, given)
        months: dict = defaultdict(lambda: defaultdict(list))
        for r in ret.deductions.order_by("deducted_on", "position"):
            month = f"{r.deducted_on:%Y-%m}"
            if month not in spec.get("open_months", ()):
                months[(month, r.code if ret.law == OLD_LAW else "")][r.code].append(r)
        made = {}
        for (month, section), codes in months.items():
            sums = {code: sum((r.total for r in held), Decimal(0)) for code, held in codes.items()}
            c = self._challan(ret, month, sums, section, spec)
            made.setdefault(month, c)
            deductions.save(ret, [{"id": r.pk, "challan": c.pk} for held in codes.values() for r in held])
        return made

    def _challan(self, ret: TdsReturn, month: str, sums: dict, section: str, spec: dict):
        tan = next(v for v in self.given["tans"].values() if v["tan"] == ret.tan.tan)
        self.serials[ret.tan_id] += 1
        first = dt.date.fromisoformat(f"{month}-01")
        paid = (spec.get("late") or {}).get(month) or law.due(self.firm.pk, TdsDueDate.DEPOSIT, ret.purpose, Period.containing(MONTH, first)).isoformat()
        c = challans.save(ret.tan, ret.fy, ret.quarter, ret.purpose, {"date": paid, "tax": sum(sums.values()), "bsr": tan["bsr"], "serial_no": f"{self.serials[ret.tan_id]:05d}",
                                                                    **({"section": section} if section else {"codes": [{"code": k, "tax": v} for k, v in sums.items()]})})
        if spec.get("filed"):
            bank.by_hand(c, bank.MATCHED, "demo")
        return c

    def _filed(self, ret: TdsReturn, token: str, day: str, status: str, spec: dict, by_month: dict):
        with acting_as(self.reviewer):
            service.filed(ret, {"token_no": token, "ack_no": f"DEMO{token[-6:]}", "filed_on": day, "elsewhere": True}, None, {})
            if spec.get("defaults"):
                justify.save(ret, [{"kind": kind, "amount": amount, "challan": by_month[month].pk} for kind, month, amount in spec["defaults"]])
            else:
                service.said_by_department(ret, status, dt.date.fromisoformat(day), "Demo")

    def _correct(self, ret: TdsReturn, spec: dict):
        """The return was filed with a wrong PAN. The consolidated file is made here from the return itself: it has no control number of the department."""
        ret = TdsReturn.objects.select_related("tan__client", "tan__firm", "previous").get(pk=ret.pk)
        made = writer.regular(ret)
        lines = [line.split("^") for line in made.lines]
        lines[1][[f[0] for f in made.layout.records["BH"]].index("token")] = ret.token_no
        base.start(ret, f"DEMO_{ret.tan.tan}.tds", ("\r\n".join("^".join(x) for x in lines) + "\r\n").encode("ascii"), clock.today())
        who = self.people[spec["who"]]
        who.refresh_from_db()
        people.save(self.company, {"pan": spec["pan"]}, who)

    # ------------------------------------------------------------ a form without a TAN

    def _by_pan(self, spec: dict):
        client = Client.objects.create(firm=self.firm, **{k: v if k != "date_of_birth" else dt.date.fromisoformat(v) for k, v in spec["client"].items()})
        form = by_pan.open_(client, {"purpose": spec["purpose"], "day": spec["day"]}, self.preparer)
        form.demo = True
        by_pan.change(form, {"data": spec["data"]})
        by_pan.save_row(form, spec["payee"])
        form.refresh_from_db()
        rows = list(form.rows.select_related("deductee"))
        sums = tax.totals(form, rows)
        with acting_as(self.reviewer):
            by_pan.mark_filed(form, {**spec["filed"], **{k: sums[k] for k in ("tax", "interest", "fee")}}, None, self.reviewer)


class Command(BaseCommand):
    help = "One demo firm with made-up TDS and TCS data. Only for a computer to try things out on."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("This is made-up data. It is only for a computer to try things out on (DJANGO_DEBUG=1), never for a live site.")
        given = json.loads(DATA.read_text(encoding="utf-8"))
        if Firm.objects.filter(name=given["firm"]).exists() or User.objects.filter(username__in=[u[0] for u in given["users"]]).exists():
            self.stdout.write("The demo firm is there already.")
            return
        if clock.today() < dt.date.fromisoformat(given["last_day"]):
            raise CommandError(f"The demo data goes up to {given['last_day']}, and that day has not come yet.")
        password = os.environ.get("DEMO_PASSWORD", PASSWORD)
        with transaction.atomic(), one_job():
            Demo(given, password).make()
        names = " and ".join(u[0] for u in given["users"])
        self.stdout.write(self.style.SUCCESS(f"Demo firm '{given['firm']}' is ready. Log in as {names} (password: {'from DEMO_PASSWORD' if 'DEMO_PASSWORD' in os.environ else password})."))
