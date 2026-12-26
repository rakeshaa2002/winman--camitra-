"""
Fills the new sheet with the figures of the earlier one, once, when a return is first opened on it. Nothing of the earlier
sheet is changed. A figure the new sheet has no place for is never dropped quietly: it is listed in `carried["left"]`, and the
page shows that list.

The figures are read from the earlier engine under the old regime, because that is where every exemption and deduction has its
amount: the new sheet itself counts 0 for what the regime of the return does not allow. An exemption that the new sheet allows
in both regimes is taken as the regime of the return gives it.
"""
from __future__ import annotations

from decimal import Decimal

from apps.computation import deductions, house
from apps.computation.engine import Engine, to_rupee
from apps.computation.labels import Labels
from apps.computation.models import ComputationRow, ScheduleData
from apps.computation.schedule_registry import to_decimal
from apps.core import clock
from apps.computation.picker_catalogue import label as kind_label
from apps.core.statuses import DOMESTIC_CO, HUF, INDIVIDUAL
from apps.salary.schedules import GOVT

from . import rules

ZERO = Decimal(0)
OLD = "OLD"

SALARY = {  # window of the salary details -> {row of it: row here}; "" is every other row of that group
    "s17_1": {"basic": "basic", "da": "da", "advance_salary": "adv", "arrears": "arr", "bonus": "allow", "commission": "allow", "commission_turnover": "allow", "fees": "allow",
              "commutation": "cpen", "nps_employer": "nps", "gratuity": "grat", "gratuity_taxable": "grat", "leave_retirement": "leave", "leave_salary": "leave", "annuity_pension": "pen",
              "abroad": "foreign", "": "oth"},
    "allowances": {"hra": "hra", "children": "edu", "children_1": "edu", "children_2": "edu", "hostel": "edu", "hostel_1": "edu", "hostel_2": "edu", "conveyance": "duty", "daily": "duty",
                   "tour": "duty", "lta": "lta", "transport": "trans", "entertainment": "entall", "da_other": "da2", "special": "special", "": "allow"},
    "s17_2": {"accommodation": "house", "asset_bought": "asset", "asset_used": "asset", "club": "club", "servants": "help", "utilities": "help", "education": "school",
              "retirement_excess": "epf", "accretion": "epf", "superannuation": "epf", "esop": "esop", "esop_deferred": "esop", "food": "meal", "gifts": "gift", "loan": "loan", "car": "car",
              "": "perq"},
    "s17_3": {"early_pf": "pfw", "retrenchment": "retr", "vrs": "vrs", "": "pils"},
    "s10": {"hra": "hra", "gratuity": "grat", "leave": "leave", "commuted_pension": "cpen", "lta": "lta", "transport": "trans", "children": "edu", "hostel": "edu", "": "allow"},
}
EXEMPT = {  # the exempt part of a row, by the row here
    "hra": "xhra16", "edu": "xedu", "duty": "xduty", "lta": "xlta", "trans": "xtrans", "grat": "xgrat", "leave": "xleave", "cpen": "xcpen", "retr": "xretr", "vrs": "xvrs"}
EXEMPT_PERQS = {"abroad": "xabroad", "ltc": "xlta", "tax_paid": "xptx"}
FORM_16 = {"lta": "xlta", "gratuity": "xgrat", "commuted_pension": "xcpen", "leave": "xleave", "hra": "xhra16", "duty": "xduty", "duty_other": "x14", "children": "xedu", "transport": "xtrans",
           "retrenchment": "xretr", "vrs": "xvrs", "ptx": "xptx", "abroad": "xabroad"}
PLAIN = {  # one figure of the earlier sheet -> one row here
    "pf_10_11_1": "os.pf1", "pf_10_11_2": "os.pf2", "pf_10_12_1": "os.pf3", "pf_10_12_2": "os.pf4", "pt_employer": "sal.ptax", "ent_allowance": "sal.ent", "pension": "sal.pen",
    "sal_89a": "os.ret1", "os_89a": "os.ret1", "os_kvp": "os.kvp", "os_nsc": "os.nsc", "os_revocable": "os.club", "os_taxable_58": "os.s59", "hp_pass_through": "hp.pti",
    "biz_profit": "bp.np", "biz_add": "bp.add", "biz_less": "bp.less", "biz_depreciation": "bp.depit", "biz_35ad": "bp.sb", "agri_income": "ex.agri", "relief_90_91": "rel.ftc",
}
SIGNED = {"biz_fno": ("bp.fop", "bp.fol"), "biz_speculation": ("bp.spp", "bp.spl")}  # a profit in one row, a loss in another
WITH_NOTHING_ELSE = {"employer", "sop", "letout", "deemed", "biz_n", "biz_special", "os_slot", "via_slot", "via_80c", "pf_interest"}  # rows that only hold other rows
OF_A_HOUSE = {f"{prefix}_{part}" for _, prefix in house.BLOCKS.values() for part in ("gav", "municipal", "interest", "arrears")}
WINDOWS = {  # detail windows that are a list: (list, amount, name, {kind: row})
    "os_bank_interest": ("items", "amount", "bank", {"savings": "sb", "fd": "fd", "rd": "fd", "": "oint"}),
    "os_dividends": ("items", "amount", "company", {"foreign": "fordiv", "": "div"}),
    "os_interest": ("items", "amount", "name", {"bonds": "bond", "refund": "refund", "loans": "loan", "": "oint"}),
    "os_minor_child": ("children", "amount", "name", {"": "minor"}),
    "os_other_person": ("items", "amount", "name", {"": "club"}),
    "os_other": ("items", "amount", "description", {"": "oth"}),
}
GIFTS = {"money": "gmoney", "movable": "gprop", "immovable": "gland"}
RENT = {"plant": "plant", "building": "plantb", "land": "vland"}
LOSSES = {"business": "bp", "house_property": "hp", "ltcl": "lt", "stcl": "st", "speculation": "sp", "depreciation": "dep"}
LIST_80C = {"fd5": "fd5", "tuition": "tuition", "elss": "elss", "epf": "epf", "lic": "li", "nsc": "nsc", "housing_principal": "principal", "ppf": "ppf", "scss": "scss", "ssy": "ssy",
            "ulip": "ulip", "": "c80o"}
DONATIONS = {"100_no_limit": "g1", "50_no_limit": "g2", "100_limit": "g3", "50_limit": "g4"}
OLDER = {"d_80ccc": "ccc", "d_80ccd1": "ccd1", "d_80ccd1b": "ccd1b", "d_80e": "e", "d_80ee": "ee", "d_80eea": "eea", "d_80eeb": "eeb", "d_80gg": "gg", "d_80gga": "gga", "d_80ggb": "ggb",
         "d_80ggc": "ggc", "d_80ia": "ia", "d_80iab": "iab", "d_80iac": "iac", "d_80ib": "ib", "d_80iba": "iba", "d_80ic": "ic", "d_80ie": "ie", "d_80jja": "jja", "d_80jjaa": "jjaa", "d_80la": "la1",
         "d_80m": "m", "d_80qqb": "qqb", "d_80rrb": "rrb"}
EXEMPT_INCOME = {"ppf": "ppf", "agri": "agri", "gift_relative": "relgift", "life_insurance": "lic", "": "oth"}
TAX_CREDIT = {"194IA": "prop", "194S": "vda", "206C": "tcs", "": "oth"}
QUARTER_ENDS = ("06-15", "09-15", "12-15", "03-15")  # the instalments of advance tax, s.211


def whole(x) -> str:
    """A figure for a box; blank when there is none."""
    x = to_rupee(to_decimal(x))  # the windows keep "1,80,000" as it was typed
    return "" if not x else f"{x:.0f}"


class Carry:
    def __init__(self, comp, sheet):
        self.comp, self.sheet = comp, sheet
        wide = "old" if comp.assessee_status in (INDIVIDUAL, HUF) else comp.filing_regime
        self.wide, self.own = Engine(comp, regime=wide), Engine(comp)
        self.wide.run()
        self.result = self.own.run()
        self.old_only, self.known = set(rules.call(comp.ay, "oldOnly")), rules.catalogue(comp.ay)
        self.words = Labels(self.own.rules, self.own.regime, self.own)
        self.rows, self.left = [], []

    # ---------------------------------------------------------------- small tools
    def put(self, code: str, **boxes):
        """Kept only if an amount or a tick is there: a name without a figure is not a row."""
        kinds = self.known[code]
        typed = {k: (whole(v) if kinds[k] == "n" else v) for k, v in boxes.items()}
        typed = {k: v for k, v in typed.items() if v not in ("", None, False)}
        if any(kinds[k] in ("n", "c") for k in typed) or not any(k == "n" for k in kinds.values()):
            self.rows.append((code, typed))

    def keep(self, label: str, amount, why: str):
        self.left.append({"label": label, "amount": whole(amount), "why": why})

    def label(self, row) -> str:
        return row.description or self.words.text(row.sheet_node)

    def data(self, row, engine=None) -> dict:
        """The saved details behind a row in their present shape; {} when the figure was typed on the sheet."""
        from apps.computation import schedule_registry as registry
        engine = engine or self.wide
        sd = engine.schedules.get(row.id) if row.sheet_node.node_type == "schedule" else engine.governing_schedule(row)
        if sd is None or not registry.has(sd.schedule_code):
            return {}
        return registry.get(sd.schedule_code).clean(sd.data)

    def out(self, row, engine=None) -> dict:
        return (engine or self.wide).outputs.get(row.id) or {}

    def typed(self, row) -> Decimal:
        return self.wide.entered.get(row.id) or row.value or ZERO

    def exempt(self, code: str, wide, own, label: str):
        """An exemption of the old regime only stands with its old figure (the sheet counts 0 in the new). One that both regimes
        have stands as this return's regime gives it."""
        code = f"sal.{code}"
        amount = wide if code in self.old_only else own
        self.put(code, v=amount)
        if to_rupee(wide) > to_rupee(amount):
            self.keep(f"{label}: exempt part", wide - amount, "Exempt in the old regime only. Add it if you change to the old regime.")

    # ---------------------------------------------------------------- salary
    def salary_details(self, row):
        data, out, own = self.data(row), self.out(row), self.out(row, self.own)
        if not data or not out.get("items"):
            return self.put("sal.oth", v=self.typed(row))
        for group, places in SALARY.items():
            for i, r, mine in zip(data.get(group) or [], out["items"].get(group) or [], own["items"].get(group) or []):
                code = places.get(i["kind"], places[""])
                received = r.get("net") if group == "s17_2" else r.get("received")
                if not i.get("in_gross"):
                    self.put(f"sal.{code}", v=received)
                if group != "s17_2" and (r.get("exempt") or mine.get("exempt")):
                    self.exempt(EXEMPT.get(code, "x14" if group in ("allowances", "s10") else "xoth") if i["kind"] != "foreign" else "xabroad", r.get("exempt") or ZERO,
                                mine.get("exempt") or ZERO, i.get("own_name") or kind_label(f"salary_detail.{group}", i["kind"]))
        for i, r, mine in zip(data.get("exempt_perqs") or [], out["items"].get("exempt_perqs") or [], own["items"].get("exempt_perqs") or []):
            self.exempt(EXEMPT_PERQS.get(i["kind"], "xoth"), r.get("amount") or ZERO, mine.get("amount") or ZERO, "Exempt perquisite")

    def form_16(self, row):
        data, out, own = self.data(row), self.out(row), self.out(row, self.own)
        block = self.wide.block_meta(row.parent_row_id)
        name = {"emp": data.get("employer_name") or block.get("name") or "", "tan": data.get("tan") or block.get("tan") or ""}
        if not data:
            return self.put("sal.f16", v=self.typed(row), **name)
        self.put("sal.f16", v=out["s17_1"], b=out["s17_2"], c=out["s17_3"], basic=out["basic_da"], nps=out["nps_employer"], hra=out["hra_received"], **name)
        for i, x, y in zip(data["exemptions"], out["form"]["exempts"], own["form"]["exempts"]):
            self.exempt(FORM_16.get(i["kind"], "xoth"), x, y, i.get("description") or "Form 16, item 2")
        for i, x, y in zip(data["exempt_perqs"], out["form"]["perq_exempts"], own["form"]["perq_exempts"]):
            self.exempt(EXEMPT_PERQS.get(i["kind"], "xoth"), x, y, "Exempt perquisite")

    def monthly(self, row):
        out = self.out(row)
        if not out:
            return self.put("sal.oth", v=self.typed(row))
        named = {"basic": out["basic"], "da": out["basic_da"] - out["basic"], "nps": out["nps_employer"], "hra": out["hra_received"], "perq": out.get("s17_2") or ZERO}
        for code, amount in named.items():
            self.put(f"sal.{code}", v=amount)
        self.put("sal.allow", v=out["gross"] - sum(named.values(), ZERO))
        self.put("sal.xhra16", v=out["hra_exempt"])

    # ---------------------------------------------------------------- house property
    def house(self, block):
        f = house.load(block)
        lenders = "; ".join(" ".join(x for x in (n["name"], n["account"]) if x) for n in f["loans"])[:200]
        both = {"interest": f["interest"], "preInterest": f["preInterest"], "address": ", ".join(x for x in (f["address"], f["city"], f["pin"]) if x), "lender": lenders}
        if f["type"] == "self":
            if f["interest"] or f["preInterest"]:
                self.put("hp.self", **both, limit30=f["limit30"])
            elif f["address"]:
                self.keep(f"Self-occupied house: {both['address']}", 0, "There is no loan interest, so it does not change the tax.")
        else:
            both |= {"municipal": f["municipal"], "share": "" if f["share"] == "100" else f["share"], "tenant": f["tenant"], "expected": f["expected"]}
            if f["type"] == "let":
                both |= {"rent": f["rent"], "vacant": f["vacant"], "unrealised": f["unrealised"]}
            else:
                both["expected"] = f["expected"] or f["rent"]
            self.put(f"hp.{f['type']}", **both)

    # ---------------------------------------------------------------- everything that has a list behind it
    def window(self, row):
        name, amount, words, codes = WINDOWS[row.sheet_node.key]
        data, before = self.data(row), len(self.rows)
        for i in data.get(name) or []:
            self.put(f"os.{codes.get(i.get('kind'), codes[''])}", v=i[amount], **{"from": i.get(words) or ""})
        if len(self.rows) == before:
            self.put(f"os.{codes[''] if row.sheet_node.key != 'os_bank_interest' else 'sb'}", v=self.typed(row))
        if data.get("expenses"):
            self.keep("Bank interest: expenses", data["expenses"], "Enter it in an interest row that has a box for expenses.")

    def gifts(self, row):
        data, out = self.data(row), self.out(row)
        for i, r in zip(data.get("items") or [], (out.get("items") or {}).get("items") or []):
            self.put(f"os.{GIFTS[i['kind']]}", v=r["amount"], **{"from": i.get("name") or ""})
        if not data:
            self.put("os.gmoney", v=self.typed(row))

    def rent(self, row):
        data = self.data(row)
        if not data.get("income"):
            return self.put("os.plantb", v=self.typed(row))
        spent = sum((i["amount"] for i in data["deductions"]), ZERO)
        for n, i in enumerate(data["income"]):  # the expenses are not split by kind of rent, so they stand with the first
            self.put(f"os.{RENT[i['kind']]}", v=i["amount"], exp=spent if n == 0 else ZERO, **{"from": i["description"]})

    def shares(self, row):
        data = self.data(row)
        for i in data.get("scrips") or []:
            self.put("cg.l112a", sale=i["sale"], cost=i["cost"], exp=i["expenses"], fmv=i["fmv_2018"])
        if not data and self.typed(row) > 0:
            self.put("cg.l112a", sale=self.typed(row))
            self.keep(self.label(row), self.typed(row), "Only the gain was entered. It stands as sale value with no cost: enter the real sale value and cost.")
        elif not data and self.typed(row):
            self.keep(self.label(row), self.typed(row), "Only the loss was entered. Add the sale value and the cost.")

    def losses(self, row):
        data = self.data(row)
        for i in data.get("items") or []:
            self.put(f"bf.{LOSSES[i['kind']]}", v=i["brought_forward"] or i["amount"], year=i["ay_origin"])
        if not data:
            self.keep(self.label(row), self.typed(row), "The kind of loss was not entered. Add it under Losses brought forward.")

    # ---------------------------------------------------------------- deductions
    def deduction(self, row):
        """An item of the full list: the same item with the same boxes."""
        item = deductions.NODES[row.sheet_node.key]
        kinds = self.known[f"via.{item.k}"]
        boxes = {k: v for k, v in deductions.boxes_of(self.wide, row).items() if k in kinds and v not in (None, "", False)}
        if "v" in kinds:
            boxes["v"] = row.value
        self.put(f"via.{item.k}", **boxes)

    def older_deduction(self, row):
        """A deduction entered before the full list came."""
        key, data, typed = row.sheet_node.key, self.data(row), self.typed(row)
        if key == "d_80c" and data.get("items"):
            for i in data["items"]:
                self.put(f"via.{LIST_80C.get(i['kind'], 'c80o')}", v=i["amount"], policy=i["description"])
        elif key == "d_80c":
            self.put("via.c80o", v=typed)
        elif key == "d_80g" and data.get("donations"):
            for i in data["donations"]:
                self.put(f"via.{DONATIONS[i['kind']]}", v=i["amount"], donee=i.get("donee") or "", pan=i.get("donee_pan") or "", address=i.get("address") or "", ref=i.get("reference") or "",
                         ifsc=i.get("ifsc") or "", cash=i["amount"] if i.get("mode") == "cash" else ZERO)
        elif key == "d_80d" and data.get("items"):
            for i in data["items"]:
                own = i["kind"] == "self_premium" or i.get("whom") == "self"
                senior = bool(data.get("family_senior" if own else "parents_senior"))
                if i["kind"].endswith("_premium"):
                    self.put(f"via.d{1 if own else 2}", v=i["amount"], insurer=i.get("insurer") or "", policy=i.get("policy") or "", senior=senior)
                else:
                    self.put(f"via.{'dc' if i['kind'] == 'preventive' else 'dm'}{1 if own else 2}", v=i["amount"])
        elif key == "d_80cch" and data.get("items"):
            for i in data["items"]:
                self.put(f"via.cch{1 if i['kind'] == 'own' else 2}", v=i["amount"])
        elif key in ("d_80dd", "d_80u") and data:
            self.rows.append((f"via.{key[4:]}", {k: v for k, v in {"severe": data["severity"] == "severe", "udid": data["udid"], "ia": data["form_10ia"]}.items() if v}))
        elif key == "d_80ddb" and data:
            self.put("via.ddb", v=data["expenditure"], back=data["reimbursed"], senior=data["patient_senior"])
        elif key == "d_80ccd2":
            pass  # the new sheet takes it from the employer's contribution in the salary
        elif key in OLDER:
            self.put(f"via.{OLDER[key]}", v=typed)
        elif typed:
            self.keep(self.label(row), typed, "This sheet has no such deduction for this type of client.")

    # ---------------------------------------------------------------- taxes paid, reliefs, exempt income
    def tds(self, row):
        for x in self.data(row).get("entries") or []:
            if x["claim_ay"] and x["claim_ay"] != self.comp.ay:
                self.keep(f"{x['section']}: {x['name']}", x["claimed"], f"This credit belongs to A.Y. {x['claim_ay']}.")
            else:
                self.put(f"paid.{TAX_CREDIT.get(x['section'], 'oth')}", v=x["claimed"], party=x["name"], tan=x["tan"])

    def salary_tds(self, row):
        block = self.wide.block_meta(row.parent_row_id)
        self.put("paid.sal", v=self.typed(row), party=block.get("name") or "", tan=block.get("tan") or "")

    def advance_tax(self, row):
        paid, year = {}, int(self.comp.ay[:4]) - 1
        ends = [f"{year + (m[:2] == '03')}-{m}" for m in QUARTER_ENDS]
        for i in self.data(row).get("items") or []:
            day = i["date"].isoformat() if i["date"] else ""
            n = next((n for n, end in enumerate(ends, 1) if day and day <= end), 5)
            paid[f"q{n}"] = paid.get(f"q{n}", ZERO) + i["amount"]
        if paid:
            self.put("paid.adv", **paid)
        elif self.typed(row):
            self.keep(self.label(row), self.typed(row), "The dates of payment were not entered. Add it under Advance tax.")

    def self_assessment(self, row):
        challans = self.data(row).get("challans") or []
        for c in challans:
            self.put("paid.sat", v=c["amount"], date=c["date"].isoformat() if c["date"] else "", bsr=" / ".join(x for x in (c["bsr"], c["serial"]) if x))
        if not challans:
            self.put("paid.sat", v=self.typed(row))

    def exempt_income(self, row):
        for i in self.data(row).get("items") or []:
            self.put(f"ex.{EXEMPT_INCOME.get(i['nature'], 'oth')}", v=i["amount"])

    def firm(self, row):
        items = self.data(row).get("items") or []
        for i in items:
            self.put("bp.firm", v=i["amount"])
            self.put("ex.share", v=i["share"])
        if not items:
            self.put("bp.firm", v=self.typed(row))

    def family_pension(self, row):
        self.put("os.fam", v=self.data(row).get("gross") or self.typed(row))

    # ---------------------------------------------------------------- the whole sheet
    def run(self):
        own = {"sal_detail": self.salary_details, "sal_form16": self.form_16, "sal_monthly": self.monthly, "tds_salary": self.salary_tds, "ltcg_112a": self.shares, "os_gifts": self.gifts,
               "os_rental": self.rent, "os_family_pension": self.family_pension, "bf_losses": self.losses, "tds_tcs": self.tds, "advance_tax": self.advance_tax,
               "sa_tax": self.self_assessment, "exempt_income": self.exempt_income, "biz_firm": self.firm}
        houses = {block for block, _ in house.BLOCKS.values()}
        for row in self.wide.rows:
            key = row.sheet_node.key
            if row.sheet_node.node_type == "computed":
                if row.value is not None:
                    self.keep(self.label(row), row.value, "Typed over the computed figure on the earlier sheet. The new sheet works this out itself.")
            elif key in self.wide.sheet.absent or key in self.wide.hidden:
                if row.value:
                    self.keep(self.label(row), row.value, "Not counted on the earlier sheet for this type of client or regime.")
            elif key in houses:
                self.house(row)
            elif key in own:
                own[key](row)
            elif key in WINDOWS:
                self.window(row)
            elif key in deductions.NODES:
                self.deduction(row)
            elif key.startswith("d_"):
                self.older_deduction(row)
            elif key.startswith("relief_89"):
                self.put("rel.r89", v=self.own.row_values.get(row.id))
            elif key in PLAIN:
                self.put(PLAIN[key], v=self.typed(row))
            elif key in SIGNED:
                gain, loss = SIGNED[key]
                self.put(gain if self.typed(row) > 0 else loss, v=abs(self.typed(row)))
            elif key.endswith("_arrears"):
                self.put("hp.arrears", v=self.typed(row))
            elif key not in OF_A_HOUSE and key not in WITH_NOTHING_ELSE and self.typed(row):
                self.keep(self.label(row), self.typed(row), "It needs more than one figure on the new sheet. Add it there.")
        return self


def stamp(comp) -> str:
    """Changes when the figures of the earlier sheet change."""
    marks = []
    for model in (ComputationRow, ScheduleData):
        rows = model.objects.filter(computation=comp).order_by("-updated_at").values_list("updated_at", flat=True)
        marks.append(f"{len(rows)}:{rows[0].isoformat() if rows else ''}")
    return "|".join(marks)


def carry_over(comp, sheet):
    from .models import ItemRow
    from .services import WHO, _boxes
    done = Carry(comp, sheet).run()
    who = WHO[comp.assessee_status]
    for n, (code, boxes) in enumerate(done.rows, 1):
        ItemRow.objects.create(computation=comp, code=code, boxes=_boxes(comp.ay, code, boxes), position=n, source=OLD)
    choices = dict(sheet.choices)
    if comp.assessee_status == DOMESTIC_CO and "opt" not in choices:
        choices["opt"] = "115BAA" if comp.filing_regime == "115BAA" else "Normal"
    employers = [r.meta.get("employer_category") or "" for r in done.wide.rows if r.sheet_node.key == "employer"]
    if who == "i" and "employer" not in choices and any(c in GOVT for c in employers):
        choices["employer"] = "govt"
    result = done.result
    sheet.choices = choices
    sheet.carried = {
        "on": clock.today().isoformat(), "rows": len(done.rows), "left": done.left, "stamp": stamp(comp), "regime": comp.filing_regime,
        "ti": whole(result.total("total_income")) or "0", "tax": whole(result.total("net_tax_liability")) or "0",
    } if done.rows or done.left else {}
    sheet.save()
