"""The files a person would bring from elsewhere, for the browser journey (tds_journey.cjs). Every name, PAN, TAN and number is made up.

python -m tests.browser.journey_files WHAT OUT '{"...": ...}', from the folder backend, with the settings of the throwaway database.
"""
import json
import os
import sys
from pathlib import Path


def excel(out: Path, a: dict) -> None:
    """The blank format of CA Mitra, filled in."""
    from openpyxl import load_workbook
    book = load_workbook(a["blank"])
    for sheet, rows in a["rows"].items():
        page = book[sheet]
        heads = {str(c.value).replace(" *", ""): c.column for c in page[2] if c.value}
        for i, row in enumerate(rows, 3):
            for name, value in row.items():
                page.cell(row=i, column=heads[name], value=value)
    book.save(out)


def table(out: Path, a: dict) -> None:
    """A list as the portal gives it, as Excel: pages of plain rows."""
    from openpyxl import Workbook
    book = Workbook()
    book.remove(book.active)
    for name, rows in a["pages"].items():
        page = book.create_sheet(name)
        for row in rows:
            page.append(row)
    book.save(out)


def receipt(out: Path, a: dict) -> None:
    from tests import tdsfilekit
    out.write_bytes(tdsfilekit.receipt_pdf(token=a["token"], tan=a["tan"], day=a["day"], quarter=1, year="2026-27"))


def consolidated(out: Path, a: dict) -> None:
    """Our own file with a made-up control number: no real consolidated file has been seen, and the official utility does not take this one."""
    from tests import tdsfilekit
    out.write_bytes(tdsfilekit.conso(a["ret"]))


def certificates(out: Path, a: dict) -> None:
    from tests import tdscertkit
    out.write_bytes(tdscertkit.zipped({f"{pan}_Q1_2027-28.pdf": tdscertkit.paper(pan, tax, tan=a["tan"], number=f"DEMO{n}") for n, (pan, tax) in enumerate(a["of"])}))


if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    what, to, given = sys.argv[1:4]
    {"excel": excel, "table": table, "receipt": receipt, "consolidated": consolidated, "certificates": certificates}[what](Path(to), json.loads(given))
