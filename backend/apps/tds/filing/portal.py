"""
The step on the portal, behind an adapter.

There is one adapter: a person signs in on the portal, picks the values that are listed here, uploads the file, verifies with DSC, Aadhaar OTP
or EVC, and submits. CA Mitra opens the page and nothing more. An authorised interface for software would be a second adapter with the same
four functions; what it submits would still wait for the click of a named user.
"""
from __future__ import annotations

import io
import zipfile

from apps.core.exceptions import BusinessRuleError

from .. import law
from ..making import service as making
from ..models import CORRECTION, TdsMake, TdsReturn
from ..rights import masked


class ByHand:
    submits = False  # whether the software can hand the file over

    def values(self, ret: TdsReturn, make: TdsMake | None) -> list[dict]:
        """What to pick on the upload page, in its order: {label, value}."""
        form, words = law.form_of_year(ret.purpose, ret.fy), law.of_year(ret.fy).words
        out = [("Signed in as", masked(ret.tan.tan)), ("Act", words["portal_act"]), ("Form", form.number), (words["year"], ret.fy), ("Quarter", f"Q{ret.quarter}"),
               ("Upload type", "Correction" if ret.kind == CORRECTION else "Regular")]
        if make:
            out.append(("File", self.name(ret)))
        return [{"label": a, "value": b} for a, b in out]

    def name(self, ret: TdsReturn) -> str:
        return f"{making.base_name(ret)}.fvu.zip"

    def package(self, ret: TdsReturn, make: TdsMake) -> tuple[str, bytes]:
        """The portal takes the checked file as a ZIP."""
        checked = make.files.filter(kind="FVU").order_by("-pk").first()
        if checked is None:
            raise BusinessRuleError("The checked file (.fvu) is not here. Make the return file again.", code="no_file", status_code=409)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(checked.name, bytes(checked.content))
        return self.name(ret), out.getvalue()

    def page(self, ret: TdsReturn) -> dict:
        return law.links(ret.law).get("PORTAL", {})


def way(ret: TdsReturn) -> ByHand:
    return ByHand()
