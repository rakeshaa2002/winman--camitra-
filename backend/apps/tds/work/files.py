"""
The files of the workspace: one TAN in one year, with all forms and quarters inside.

A NEW FILE is a real TAN record without a number, on a client that is marked "unsaved". So every screen, rate and check works in it
at once, and nothing of it is seen outside the workspace. The first Save gives it a name and a client: a new one, or one that is there.
Each user has one New File; "New" throws the old one away.

A TAN that was entered before the workspace existed has no file yet: complete() makes one for each year it has something in.
"""
from __future__ import annotations

import datetime as dt

from django.db import transaction
from django.db.models import Q

from apps.core import clock, statuses
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.gst.periods import QUARTER, Period, financial_year, start_of

from .. import deductor, fields, law, people, returns
from ..models import QUARTERLY, SALARY, SCREENS, Deductee, TanRegistration, TdsDraft, TdsListItem, TdsOpened, TdsReturn, TdsSalary, TdsYearFile

NEW = "New File"
GOVERNMENT = "GOVERNMENT"  # no status of the income tax module: a government office deducts tax and files no return of income
STATUSES = [(statuses.DOMESTIC_CO, "Company"), (statuses.FIRM, "Firm"), (statuses.LLP, "LLP"), (statuses.HUF, "HUF"), (statuses.TRUST, "Trust"), (GOVERNMENT, "Government"), (statuses.INDIVIDUAL, "Individual"),
            *[(k, v) for k, v in statuses.CHOICES if k not in (statuses.DOMESTIC_CO, statuses.FIRM, statuses.LLP, statuses.HUF, statuses.TRUST, statuses.INDIVIDUAL)]]

BY_TYPE = {"J": statuses.AJP, "P": statuses.AOP, "T": statuses.TRUST, "B": statuses.BOI, "M": statuses.DOMESTIC_CO, "K": statuses.DOMESTIC_CO, "F": statuses.FIRM}  # deductor's type; one letter stands for individual and HUF, so that one is asked
WITH_BIRTH = (statuses.INDIVIDUAL, statuses.HUF)


def years() -> list[str]:
    """The Tax Years of the list (TD-02), newest first, as far as they have begun."""
    today = financial_year(clock.today())
    listed = law.held("tds list years", lambda: list(TdsListItem.objects.filter(list_code="TD-02", firm=None).order_by("position").values_list("label", flat=True)))
    return [fy for fy in sorted({*listed, today}, reverse=True) if fy <= today]


def check_year(fy) -> str:
    fy = str(fy or "")
    if fy not in years() and not TdsYearFile.objects.filter(fy=fy).exists():
        raise BusinessRuleError("Pick a year from the list.")
    return fy


def query(firm):
    return TdsYearFile.objects.filter(firm=firm).select_related("tan__client", "tan__firm", "firm")


# ---------------------------------------------------------------- a New File

def new_of(user, fy: str = "") -> TdsYearFile | None:
    found = query(user.firm).filter(name="", created_by=user, tan__client__unsaved=True)
    return (found.filter(fy=fy) if fy else found).order_by("-id").first()


@transaction.atomic
def start(user, fy: str = "", *, empty: bool = False) -> TdsYearFile:
    """The New File of this user; empty: what was in it is thrown away."""
    firm, fy = user.firm, check_year(fy or financial_year(clock.today()))
    type(user).objects.select_for_update(of=("self",)).get(pk=user.pk)  # one at a time: two requests of one page may not make two New Files, or open one that is being thrown away
    if empty:
        for old in query(firm).filter(name="", created_by=user, tan__client__unsaved=True):
            _throw_away(old.tan)
    elif found := new_of(user, fy):
        return found
    client = Client.everyone.create(firm=firm, name=NEW, pan="", assessee_status=statuses.DOMESTIC_CO, date_of_birth=start_of(fy), unsaved=True)
    tan = TanRegistration.objects.create(firm=firm, client=client, tan="", in_charge=user)
    return TdsYearFile.objects.create(firm=firm, tan=tan, fy=fy, name="")


def _throw_away(tan: TanRegistration):
    """A New File holds nothing that was filed or saved for a client."""
    from apps.computation.models import Computation
    client = Client.everyone.get(pk=tan.client_id)
    if not client.unsaved:
        raise BusinessRuleError("This file is saved. Delete it from the list of files.", status_code=409)
    _empty(tan)
    TdsYearFile.objects.filter(tan=tan).delete()
    tan.profiles.all().delete()
    tan.delete()
    for p in Deductee.objects.filter(client=client):
        p.delete()
    for person in Client.everyone.filter(employee_of=client):
        Computation.objects.filter(client=person).delete()
        person.delete()
    client.delete()


def _empty(tan: TanRegistration, fy: str = ""):
    year = {"fy": fy} if fy else {}
    for s in TdsSalary.objects.filter(tan=tan, **year).select_related("computation__client"):
        from .. import salary
        salary.remove(s)
    for ret in tan.returns.filter(**year).order_by("-number"):
        for d in ret.deductions.all():
            d.delete()
        ret.drafts.all().delete()
        ret.delete()
    for c in tan.challans.filter(**year):
        if not c.deductions.exists():
            c.delete()


# ---------------------------------------------------------------- saving

@transaction.atomic
def save(file: TdsYearFile, given: dict, user) -> TdsYearFile:
    """The window Create New File. A file that has a name already is only renamed."""
    name = fields.text(given.get("name"), 100, "File name")
    if not name:
        raise BusinessRuleError("Enter the file name.", code="name")
    if query(file.firm).filter(name__iexact=name, fy=file.fy).exclude(pk=file.pk).exists():
        raise BusinessRuleError(f"There is a file {name} for {file.fy} already. Take another name.", code="twice", status_code=409)
    client = Client.everyone.select_for_update().get(pk=file.tan.client_id)
    if client.unsaved:
        if given.get("client"):
            target = Client.objects.filter(firm=file.firm, pk=given["client"]).first()
            if target is None:
                raise BusinessRuleError("This client is not in your list.", status_code=404)
            _move(file.tan, client, target)
        else:
            _become(client, file, given)
    file.name = name
    file.save()
    for other in TdsYearFile.objects.filter(tan=file.tan, name="").exclude(pk=file.pk):  # another year of the same New File
        other.name = name
        other.save()
    file.refresh_from_db()
    return query(file.firm).get(pk=file.pk)


def guess(file: TdsYearFile) -> str:
    """The status the New File speaks of: from the fourth letter of the deductor's PAN, else from the deductor's type. "" if neither says it."""
    letter = (deductor.profile(file.tan, file.fy).data.get("pan") or "")[3:4].upper()
    if letter == "G":
        return GOVERNMENT
    if letter:
        fits = [k for k, _ in STATUSES if k in statuses.TABLE and letter in statuses.TABLE[k].pan]
        found = next((k for k in fits if statuses.TABLE[k].pan == letter), fits[0] if fits else "")
        if found:
            return found
    from .form import government
    return GOVERNMENT if file.tan.deductor_type and government(file.tan) else BY_TYPE.get(file.tan.deductor_type, "")


def _become(client: Client, file: TdsYearFile, given: dict):
    """The deductor becomes a client of the firm, with what stands on the Deductor screen."""
    held = deductor.profile(file.tan, file.fy).data
    status = given.get("status") or guess(file)
    if status not in dict(STATUSES):
        raise BusinessRuleError("Pick the status of the new client.", code="status")
    client.name = fields.text(given.get("client_name") or held.get("name") or given.get("name"), 200, "Name of the client")
    client.pan = fields.pan(given.get("pan") or held.get("pan") if not str(given.get("pan") or held.get("pan") or "").startswith("PANNOT") else "")
    born = fields.date(given.get("born"), "Date of birth or formation")
    if born is None and status in WITH_BIRTH:
        raise BusinessRuleError(f"Enter the {statuses.TABLE[status].born.lower()}.", code="born")
    client.date_of_birth = born or client.date_of_birth
    same = Client.objects.filter(firm=client.firm, pan=client.pan).exclude(pk=client.pk).first() if client.pan else None
    if same:
        raise BusinessRuleError(f"{same.name} has this PAN and is a client already. Pick that client from the list.", code="same_pan", status_code=409, details={"same": same.pk, "same_name": same.name})
    client.assessee_status = statuses.AJP if status == GOVERNMENT else status
    client.residential_status = statuses.TABLE[client.assessee_status].residences[0]
    client.email, client.mobile = held.get("email", ""), held.get("mobile", "")[:15]
    client.unsaved = False
    client.save()


def _move(tan: TanRegistration, old: Client, new: Client):
    """Everything typed in the New File goes over to a client that is there. Somebody it has already, by PAN, stays one person."""
    for p in Deductee.objects.filter(client=old).order_by("id"):
        same = Deductee.objects.filter(client=new, pan=p.pan).first() if p.pan else None
        if same:
            p.pan, p.pan_state = "", "NOT_AVAILABLE"  # so that the two can lie side by side for the moment of joining
        p.client = new
        p.save()
        if same:
            same.forms = sorted({*same.forms, *p.forms})
            people.join(same, p)
    for person in Client.everyone.filter(employee_of=old):
        person.employee_of = new
        person.save()
    tan.client = new
    tan.save()
    old.delete()


# ---------------------------------------------------------------- the list

def complete(firm):
    """A file for every year of every TAN that has something in it, or for the present year of one that has nothing yet."""
    have = set(TdsYearFile.objects.filter(firm=firm).values_list("tan", "fy"))
    used: dict[int, set] = {}
    for tan, fy in {*TdsReturn.objects.filter(firm=firm).order_by().values_list("tan", "fy").distinct(), *firm_profiles(firm)}:
        used.setdefault(tan, set()).add(fy)
    now = financial_year(clock.today())
    for t in TanRegistration.objects.filter(firm=firm, client__unsaved=False).select_related("client"):
        for fy in used.get(t.pk) or {now}:
            if (t.pk, fy) not in have:
                TdsYearFile.objects.create(firm=firm, tan=t, fy=fy, name=name_of(t))


def firm_profiles(firm):
    from ..models import DeductorProfile
    return DeductorProfile.objects.filter(tan__firm=firm).order_by().values_list("tan", "fy").distinct()


def name_of(t: TanRegistration) -> str:
    return f"{t.client.name}{', ' + t.branch if t.branch else ''}"[:100]


def file_of(tan: TanRegistration, fy: str) -> TdsYearFile:
    """The file of a TAN for a year; the first time it is made, with the name the TAN has in its other years."""
    check_year(fy)
    found = TdsYearFile.objects.filter(tan=tan, fy=fy).first()
    if found is None:
        near = TdsYearFile.objects.filter(tan=tan).order_by("-fy").first()
        found = TdsYearFile.objects.create(firm=tan.firm, tan=tan, fy=fy, name=near.name if near else "" if tan.client.unsaved else name_of(tan))
    return query(tan.firm).get(pk=found.pk)


def listed(firm, text: str = "", fy: str = "") -> list[dict]:
    complete(firm)
    rows = query(firm).filter(tan__client__unsaved=False).exclude(name="")
    if fy:
        rows = rows.filter(fy=fy)
    if text := " ".join(text.split()):
        rows = rows.filter(Q(name__icontains=text) | Q(tan__client__name__icontains=text) | Q(tan__tan__iexact=text))
    filed = set(TdsReturn.objects.filter(firm=firm, locked=True).values_list("tan", "fy"))
    return [{"id": f.pk, "name": f.name, "fy": f.fy, "client": f.tan.client.name, "tan": returns.masked(f.tan.tan), "demo": f.tan.demo, "filed": (f.tan_id, f.fy) in filed} for f in rows.order_by("name", "-fy")]


@transaction.atomic
def delete(file: TdsYearFile):
    """The year of this TAN goes with everything in it. What was filed stays."""
    tan, fy = file.tan, file.fy
    if tan.returns.filter(fy=fy, locked=True).exists():
        raise BusinessRuleError("There is a filed return in this file, so it cannot be deleted.", code="filed", status_code=409)
    if tan.challans.filter(fy=fy, deductions__isnull=False).exclude(deductions__ret__fy=fy).exists():
        raise BusinessRuleError("A challan of this file is used in another year. Take it out there first.", code="in_use", status_code=409)
    if tan.client.unsaved:
        return _throw_away(tan)
    _empty(tan, fy)
    tan.profiles.filter(fy=fy).delete()
    file.delete()
    if not tan.returns.exists() and not tan.challans.exists() and not tan.year_files.exists():
        tan.delete()


# ---------------------------------------------------------------- where the user was

def remember(user, file: TdsYearFile, purpose: str, quarter: int, screen: str):
    TdsOpened.objects.update_or_create(user=user, defaults={"file": file, "purpose": purpose, "quarter": quarter, "screen": screen})


def last(user) -> dict:
    """Where TDS opens: in the file this user had open last, at the Deductor screen of the first form and quarter."""
    seen = TdsOpened.objects.filter(user=user, file__firm=user.firm).select_related("file__tan").first()
    file = seen.file if seen else demo_file(user.firm)
    if file is None:
        file = new_of(user)
        return {"file": "new", "id": file.pk if file else None, "purpose": SALARY, "quarter": 1, "screen": "deductor"}
    return {"file": "new" if not file.name else file.pk, "id": file.pk, "purpose": SALARY, "quarter": 1, "screen": "deductor"}


def recent(firm, most: int = 5) -> list[dict]:
    rows = query(firm).exclude(name="").filter(tan__client__unsaved=False).order_by("-updated_at")[:most]
    return [{"id": f.pk, "name": f.name, "fy": f.fy} for f in rows]


def demo_file(firm) -> TdsYearFile | None:
    return query(firm).filter(tan__demo=True).exclude(name="").order_by("-fy").first()


# ---------------------------------------------------------------- one return of it

def ret_of(file: TdsYearFile, purpose: str, quarter) -> TdsReturn:
    """The return that counts now for the form and quarter; it is made when somebody looks at it for the first time."""
    if purpose not in dict(QUARTERLY) or str(quarter) not in ("1", "2", "3", "4"):
        raise BusinessRuleError("Pick a form and a quarter.", status_code=404)
    found = returns.latest(file.tan, purpose, file.fy, int(quarter))
    if found is None:
        found = TdsReturn.objects.create(firm=file.firm, tan=file.tan, purpose=purpose, fy=file.fy, quarter=int(quarter), law=law.of_year(file.fy).code)
    found.tan = file.tan
    return found


def check_screen(screen: str, purpose: str, quarter: int) -> str:
    if screen not in dict(SCREENS) or (screen == "salary" and not (purpose == SALARY and int(quarter) == 4)):
        raise BusinessRuleError("There is no such screen in this form and quarter.", status_code=404)
    return screen


def has_drafts(ret: TdsReturn) -> bool:
    return TdsDraft.objects.filter(ret=ret).exists()


def quarter_of(day: dt.date) -> int:
    return Period.containing(QUARTER, day).quarter
