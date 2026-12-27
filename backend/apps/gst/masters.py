"""
The masters of a client: goods and services, customers, suppliers.

A GSTIN is checked here, once, with its check character. An invoice then takes GSTIN, name and state from the master, and
HSN, unit and rate from the goods, so that none of them is typed again for each invoice.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import gstin as gst_number
from . import hsn_list, rules
from .entries import HSN
from .hsn import digits_for
from .models import GstCustomer, GstItem, GstSupplier, GstUnit, RateLine

OF_SERVICES = hsn_list.SERVICES
RATES = {"gst_rate": "Tax Rate (%)", "cess_rate": "Cess (%)", "state_cess_rate": "State Cess (%)", "cess_per_unit": "Cess for each unit"}
KINDS = {"items": GstItem, "customers": GstCustomer, "suppliers": GstSupplier}


def kind(name: str):
    if name not in KINDS:
        raise BusinessRuleError(f"'{name}' is not a master.", status_code=404)
    return KINDS[name]


def _rate(value, label: str) -> Decimal:
    try:
        n = Decimal(str(value if value not in (None, "") else 0))
    except InvalidOperation:
        n = Decimal("NaN")
    if not n.is_finite() or n < 0:
        raise BusinessRuleError(f"{label}: '{value}' is not a rate.")
    return n


def _yes(value) -> bool:
    return value is True or str(value).lower() in ("true", "yes", "1")


@transaction.atomic
def save(client, name: str, data: dict, entry=None):
    """Enters or changes one entry. Returns it with what should be looked at."""
    model = kind(name)
    entry = entry or model(client=client)
    known = {"description", "is_service", "hsn_code", "uqc", *RATES} if model is GstItem else {"name", "gstin", "city", *(("kind",) if model is GstCustomer else ())}
    stray = set(data) - known
    if stray:
        raise BusinessRuleError(f"Not a field of this master: {', '.join(sorted(stray))}.")
    return (_item if model is GstItem else _party)(client, model, entry, data)


def _item(client, model, item: GstItem, data: dict):
    today = timezone.localdate()
    if "description" in data:
        item.description = " ".join(str(data["description"] or "").split())
    if "is_service" in data:
        item.is_service = _yes(data["is_service"])
    if "hsn_code" in data:
        item.hsn_code = re.sub(r"\s", "", str(data["hsn_code"] or ""))
    if "uqc" in data:
        item.uqc = str(data["uqc"] or "").upper()
    for field, label in RATES.items():
        if field in data:
            setattr(item, field, _rate(data[field], label))
    if not item.description:
        raise BusinessRuleError("Description is missing.")
    if not HSN.match(item.hsn_code):
        raise BusinessRuleError("HSN Code: 2, 4, 6 or 8 digits.")
    if item.is_service:
        item.uqc = ""  # a service has no unit of measurement
        if not item.hsn_code.startswith(OF_SERVICES):
            raise BusinessRuleError(f"The code of a service begins with {OF_SERVICES}. If these are goods, choose Goods.")
    else:
        if item.hsn_code.startswith(OF_SERVICES):
            raise BusinessRuleError(f"A code that begins with {OF_SERVICES} is of a service. Choose Service.")
        if not GstUnit.objects.filter(code=item.uqc).exists():
            raise BusinessRuleError("Unit of measurement is needed for goods. Choose it from the list.")
    if model.objects.filter(client=client, description__iexact=item.description, hsn_code=item.hsn_code, gst_rate=item.gst_rate).exclude(pk=item.pk).exists():
        raise BusinessRuleError(f"{item.description} is in the master already.", code="twice")
    few = rules.limited_warning(item.gst_rate, today)
    warnings = [few] if few else [] if item.gst_rate in rules.options("gst_rate", today) else [f"{item.gst_rate.normalize():f}% is not a rate of GST today."]
    need = digits_for(list(client.gst_registrations.all()), today)
    if len(item.hsn_code) < need.digits:
        warnings.append(f"HSN {item.hsn_code}: for sales to registered customers it needs {need.digits} digits. {need.why}")
    if strange := hsn_list.warning(item.hsn_code):
        warnings.append(strange)
    item.save()
    return item, warnings


def _party(client, model, party, data: dict):
    if "name" in data:
        party.name = " ".join(str(data["name"] or "").split())
    if "city" in data:
        party.city = str(data["city"] or "").strip()
    if "gstin" in data:
        party.gstin = gst_number.normalise(str(data["gstin"] or ""))
    if not party.name:
        raise BusinessRuleError("Name is missing.")
    wrong = gst_number.problem(party.gstin, customer=model is GstCustomer)
    if wrong:
        raise BusinessRuleError(wrong)
    if model is GstCustomer:
        said = str(data.get("kind", party.kind) or "")
        if said not in dict(GstCustomer.KINDS):
            raise BusinessRuleError("Type of customer: choose from the list.")
        party.kind = GstCustomer.UIN if gst_number.is_uin(party.gstin) else "" if said == GstCustomer.UIN else said
    rules.state(gst_number.state_of(party.gstin), timezone.localdate())
    there = model.objects.filter(client=client, gstin=party.gstin).exclude(pk=party.pk).first()
    if there:
        raise BusinessRuleError(f"{party.gstin} is in the master already: {there.name}.", code="twice")
    party.save()
    return party, []


def remove(entry):
    """Invoices keep their own copy of name and GSTIN. Goods are read by the HSN summary, so while they are used they stay."""
    if isinstance(entry, GstItem):
        used = sum(line.objects.filter(item=entry).count() for line in RateLine.__subclasses__())
        if used:
            raise BusinessRuleError(f"{entry.description} is used in {used} line{'' if used == 1 else 's'} of returns. Choose something else there first.", code="used")
    try:
        entry.delete()
    except ProtectedError:
        raise BusinessRuleError("It is still used and cannot be deleted.", code="used") from None


def as_json(entry) -> dict:
    if isinstance(entry, GstItem):
        return {"id": entry.id, "description": entry.description, "is_service": entry.is_service, "hsn_code": entry.hsn_code, "uqc": entry.uqc, **{f: Decimal(getattr(entry, f)).normalize() for f in RATES}}
    return {"id": entry.id, "name": entry.name, "gstin": entry.gstin, "city": entry.city, "state_code": entry.state_code, **({"kind": entry.kind} if isinstance(entry, GstCustomer) else {})}
