"""
How the lines of an AIS correspond to rows of the computation. The table is data, and the comparison screen prints it, so
that a preparer can see which row was compared with which category.

A line is recognised by its information code and, where one code covers two things (SFT-012 is both sides of a property
deal), by the words of its description. Codes are compared in one spelling: SFT-016(SB) is "SFT:16(SB)", TDS-194A is
"TDS:194A". A bank often reports the same interest twice, in its TDS return and in its statement of financial
transactions (SFT); `channel` keeps the two apart, and the comparison counts the larger of them for each source.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Category:
    key: str
    label: str
    codes: str  # as shown to the preparer
    match: tuple = ()  # (pattern on the code, pattern on the description); either may be ""
    row: str = ""  # what it is compared with, in words; "" = not income, nothing to compare
    node: str = ""  # row of the sheet to go to
    remark: str = ""
    enter: tuple = ()  # (row, option of its picker, text column) the figure can be written to

    @property
    def income(self) -> bool:
        return bool(self.row)


CATEGORIES = {c.key: c for c in [
    # ---- payments and purchases first: they share codes with the income they resemble
    Category("purchase_securities", "Purchase of securities and mutual fund units", "SFT-017 and SFT-018 (purchase), SFT-008 to SFT-010",
             (("SFT:1[78]", "purchase"), (r"SFT:1[78]\(PUR", ""), ("SFT:([789]|10)$", ""))),
    Category("time_deposits", "Time deposits made", "SFT-005", (("SFT:5$", ""), ("", "(purchase of|investment in) time deposit"))),
    Category("cash", "Cash deposits, withdrawals and payments", "SFT-001 to SFT-004, SFT-013, SFT-014, TDS-194N",
             (("SFT:([1-4]|13|14)$", ""), ("TDS:194N$", ""), ("", "cash (deposit|withdraw|payment)"))),
    Category("credit_card", "Credit card payments", "SFT-006", (("SFT:6$", ""), ("", "credit.?card"))),
    Category("foreign_currency", "Foreign currency and remittances", "SFT-011, TCS-206CQ, Form 15CC",
             (("SFT:11$", ""), ("TCS:206CQ", ""), ("", "foreign (currency|remittance|travel)|15C[AC]"))),
    Category("property_purchase", "Purchase of land or building", "SFT-012 (purchase)", (("SFT:12", "purchase"), ("", "purchase of (land|immovable|building)"))),
    Category("gst", "GST turnover and purchases", "EXC-GSTR", (("[A-Z]*:GST", ""), ("", r"\bgst"))),
    Category("tcs", "Tax collected at source on purchases", "TCS-206C", (("TCS:", ""),)),
    # ---- income
    Category("salary", "Salary", "TDS-192, TDS annexure II", (("TDS:192(?!A)", ""), ("TDS:ANN", ""), ("", "^salary")),
             "Salary received from all employers, before exemptions", "salaries"),
    Category("savings_interest", "Interest on savings accounts", "SFT-016(SB)", ((r"SFT:16\(SB", ""), ("SFT:16", "saving")),
             "Bank Interest: savings accounts", "os_bank_interest", enter=("os_bank_interest", "savings", "bank")),
    Category("refund_interest", "Interest on income-tax refund", "by its description", (("", "interest.*refund"),),
             "Interest income: interest on income-tax refund", "os_interest", enter=("os_interest", "refund", "name")),
    Category("deposit_interest", "Interest on deposits", "SFT-016(TD), SFT-016(RD), TDS-194A", (("SFT:16", ""), ("TDS:194A$", "")),
             "Bank Interest: deposits of every kind, with loans given and other interest under Interest income", "os_bank_interest", enter=("os_bank_interest", "fd", "bank")),
    Category("securities_interest", "Interest on securities", "TDS-193", (("TDS:193$", ""), ("", "interest.*(securit|bond|debenture)")),
             "Interest income: bonds and debentures", "os_interest", enter=("os_interest", "bonds", "name")),
    Category("dividend", "Dividend", "SFT-015, TDS-194, TDS-194K", (("SFT:15", ""), ("TDS:194K?$", ""), ("", "^dividend")),
             "Dividends", "os_dividends", enter=("os_dividends", "domestic", "company")),
    Category("rent", "Rent received", "TDS-194I, TDS-194IB", ((r"TDS:194I(B|\([AB]\))?$", ""), ("", "^rent")),
             "Gross annual value of the let-out properties, and rental income under Other Sources", "house_property"),
    Category("securities_sale", "Sale of securities and mutual fund units", "SFT-017, SFT-018 (sale)",
             (("SFT:1[78]", ""), ("", "sale of (listed|securit|share|unit|equity|mutual)")),
             "Sale consideration in the s.112A form", "ltcg_112a", "Short-term gains, and gains other than u/s 112A, need ITR-2"),
    Category("property_sale", "Sale of land or building", "SFT-012 (sale), TDS-194IA", (("SFT:12", ""), ("TDS:194IA$", ""), ("", "sale of (land|immovable|building)")),
             "No row on this sheet", "capital_gains", "The gain is reported in ITR-2"),
    Category("winnings", "Winnings from lottery, games and races", "TDS-194B, TDS-194BA, TDS-194BB", (("TDS:194B[ABP]?$", ""), ("", "winning|lotter|horse race")),
             "No row on this sheet", "other_sources", "Winnings are taxed at a special rate and reported in ITR-2"),
    Category("business", "Business and professional receipts", "TDS-194C, 194D, 194G, 194H, 194J, 194M, 194O, 194R",
             ((r"TDS:194([CDGHMORS]|J[AB]?)(\([AB]\))?$", ""), ("", "(business|professional|contract|commission|brokerage) (receipt|fee|income)")),
             "Business or professional income", "business", "Business income is reported in ITR-3 or ITR-4"),
    Category("other_receipts", "Other receipts with tax deducted", "any other TDS code", (("TDS:", ""),),
             "'Other' under Other Sources, and exempt income", "os_other", "Provident fund, insurance and similar receipts may be exempt; if so, give that as the reason"),
    # ---- anything else is shown, never hidden
    Category("unmapped", "Not recognised", "any other code", (("", ""),), remark="Not matched with a row. Judge by hand whether it is income"),
]}


def spelling(code: str) -> str:
    """'SFT-016 (SB)' -> 'SFT:16(SB)'."""
    c = re.sub(r"\s+", "", code.upper())
    family, _, number = c.partition("-")
    return f"{family}:{number.lstrip('0')}" if number else f":{c}"


def classify(code: str, description: str) -> Category:
    """The first category that fits, in the order above."""
    c, words = spelling(code), re.sub(r"\s+", " ", description).strip()
    return next(cat for cat in CATEGORIES.values() for on_code, on_words in cat.match
                if re.match(on_code, c) and (not on_words or re.search(on_words, words, re.I)))


def channel(code: str) -> str:
    """Who reported it. The yearly salary annexure repeats the quarterly TDS returns, so it is a channel of its own."""
    family, _, number = spelling(code).partition(":")
    return "ANNEXURE" if number.startswith("ANN") else family if family in ("TDS", "TCS", "SFT", "EXC") else "OTHER"
