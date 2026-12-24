"""
Assessee statuses. One computation format serves all of them: a row that does not exist for a status is left out
(sheet_node.status_visibility), a head that a status cannot use is shown closed (status_head), and rates and caps come from
the rule table row for the status. Nothing else in the code should ask "is this a firm?": what the screens need to know
about a status is in the table below.

The -MMR statuses are the same persons where the law taxes all their income at the maximum marginal rate: an association or
body whose members' shares are not known, or one of whose members has other income above the exemption limit (s.167B), and a
private discretionary trust outside the exceptions of s.164(1). Which of the two a client is, the preparer decides.
"""
from typing import NamedTuple

INDIVIDUAL, HUF, FIRM, LLP = "INDIVIDUAL", "HUF", "FIRM", "LLP"
DOMESTIC_CO, FOREIGN_CO = "DOMESTIC_CO", "FOREIGN_CO"
AOP, BOI, PDT = "AOP", "BOI", "PDT"
AOP_MMR, BOI_MMR, PDT_MMR = "AOP_MMR", "BOI_MMR", "PDT_MMR"
TRUST, COOP, LOCAL_AUTHORITY, AJP = "TRUST", "COOP", "LOCAL_AUTHORITY", "AJP"

RESIDENT, RNOR, NON_RESIDENT = "resident", "rnor", "non_resident"  # Client.residential_status


class Status(NamedTuple):
    label: str  # in lists and headings
    one: str  # in a sentence: "not available for a partnership firm"
    pan: str  # fourth character of the PAN (CBDT PAN structure); several where the status covers several kinds of holder
    name: str  # the client form: what the name field is called
    born: str  # the client form: what the date is
    capacity: str  # in which capacity the return is signed: an option of the ITR Info field "capacity"
    signer: str = ""  # who that is, said where the return is verified
    residences: tuple = (RESIDENT, NON_RESIDENT)  # the first is the usual one
    hint: str = ""  # said on the client form while this status is chosen


PERSON = (RESIDENT, RNOR, NON_RESIDENT)  # only an individual or an HUF can be "not ordinarily resident" (s.6(6))
MEMBER, OFFICER = "A member or the principal officer signs.", "The principal officer signs."
SHARES = "the members' shares are not known, or a member has other income above the exemption limit (s.167B)"
BENEFICIARIES = ("no beneficiary has other income above the exemption limit, the trust was made by will and is the only one so made, or it is an old trust "
                 "for dependants or an employees' fund (s.164(1))")

TABLE = {
    INDIVIDUAL: Status("Individual", "an individual", "P", "Name", "Date of birth", "S", residences=PERSON),
    HUF: Status("Hindu Undivided Family", "a Hindu Undivided Family", "H", "Name of the HUF", "Date of formation", "K", "The Karta signs.", PERSON),
    FIRM: Status("Partnership firm", "a partnership firm", "F", "Name of the firm", "Date of formation", "P", "The managing partner signs."),
    LLP: Status("LLP (Limited Liability Partnership)", "an LLP", "F", "Name of the LLP", "Date of incorporation", "P", "A designated partner signs."),
    DOMESTIC_CO: Status("Domestic company", "a domestic company", "C", "Name of the company", "Date of incorporation", "D", residences=(RESIDENT,)),
    FOREIGN_CO: Status("Foreign company", "a foreign company", "C", "Name of the company", "Date of incorporation", "D", residences=(NON_RESIDENT, RESIDENT)),
    AOP: Status("AOP (Association of Persons)", "an AOP", "A", "Name of the AOP", "Date of formation", "M", MEMBER,
                hint=f"Taxed at the slab rates. Choose AOP-MMR instead if {SHARES}."),
    BOI: Status("BOI (Body of Individuals)", "a BOI", "B", "Name of the BOI", "Date of formation", "M", MEMBER,
                hint=f"Taxed at the slab rates. Choose BOI-MMR instead if {SHARES}."),
    PDT: Status("PDT (Private Discretionary Trust)", "a private discretionary trust", "T", "Name of the trust", "Date of the trust deed", "T", "A trustee signs.",
                hint=f"Taxed at the slab rates: only if {BENEFICIARIES}. Otherwise choose PDT-MMR."),
    AOP_MMR: Status("AOP-MMR (maximum marginal rate)", "an AOP-MMR", "A", "Name of the AOP", "Date of formation", "M", MEMBER,
                    hint=f"All income is taxed at the maximum marginal rate: {SHARES}."),
    BOI_MMR: Status("BOI-MMR (maximum marginal rate)", "a BOI-MMR", "B", "Name of the BOI", "Date of formation", "M", MEMBER,
                    hint=f"All income is taxed at the maximum marginal rate: {SHARES}."),
    PDT_MMR: Status("PDT-MMR (maximum marginal rate)", "a PDT-MMR", "T", "Name of the trust", "Date of the trust deed", "T",
                    "A trustee signs.", hint="All income is taxed at the maximum marginal rate: the general rule where the beneficiaries' shares are not fixed (s.164(1))."),
    TRUST: Status("Trust (ITR-7)", "a trust filing ITR-7", "TAC", "Name of the trust or institution", "Date of formation", "T", "A trustee or the principal officer signs.",
                  hint="For a trust, society or institution that files ITR-7 (s.139(4A) to (4D)). Enter the income in full; what is exempt u/s 11, 12 or 10(23C) has a row of its own."),
    COOP: Status("Co-operative society", "a co-operative society", "A", "Name of the society", "Date of formation", "O", OFFICER),
    LOCAL_AUTHORITY: Status("Local authority", "a local authority", "L", "Name of the local authority", "Date of formation", "O", OFFICER),
    AJP: Status("Artificial juridical person", "an artificial juridical person", "J", "Name", "Date of formation", "O", OFFICER),
}

CHOICES = [(code, s.label) for code, s in TABLE.items()]
ALL_STATUSES = list(TABLE)
LABELS = {code: s.label for code, s in TABLE.items()}
WITH_ARTICLE = {code: s.one for code, s in TABLE.items()}


def every_status() -> list[str]:
    """Default of sheet_node.status_visibility (a callable, as Django wants for mutable defaults)."""
    return list(ALL_STATUSES)


def pan_letters(status: str) -> str:
    """'F', or 'T', 'A' or 'C' where the PAN may show one of several."""
    letters = [f"'{c}'" for c in TABLE[status].pan]
    return letters[0] if len(letters) == 1 else f"{', '.join(letters[:-1])} or {letters[-1]}"
