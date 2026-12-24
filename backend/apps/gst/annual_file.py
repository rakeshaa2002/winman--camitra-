"""
GSTR-9 as a file for the portal, with the names the portal's own file has (intake/portal_json.py reads the same ones).

IT HAS NOT BEEN TRIED AGAINST THE PORTAL. Tables 4 to 8 follow the names in the files the portal hands out; the rest follows
the published interface. The record that goes with the file has every figure by its table and number, so it can be typed on
the portal as well.
"""
from __future__ import annotations

from .adapters import Job
from .models import GstHsn, GstReturn
from .sums import HEADS

NAMES = {"value": "txval", "igst": "iamt", "cgst": "camt", "sgst": "samt", "cess": "csamt"}
TABLE4 = {"b2c": "4A", "b2b": "4B", "exp": "4C", "sez": "4D", "deemed": "4E", "at": "4F", "rchrg": "4G", "ecom": "4G1", "cr_nt": "4I", "dr_nt": "4J", "amd_pos": "4K", "amd_neg": "4L"}
TABLE5 = {"zero_rtd": "5A", "sez": "5B", "rchrg": "5C", "ecom_14": "5C1", "exmt": "5D", "nil": "5E", "non_gst": "5F", "cr_nt": "5H", "dr_nt": "5I", "amd_pos": "5J", "amd_neg": "5K"}
KINDS = {"ip": "ip", "cg": "cg", "is": "is"}
TABLE6 = {"supp_non_rchrg": "6B", "supp_rchrg_unreg": "6C", "supp_rchrg_reg": "6D", "iog": "6E"}
TABLE6_ONE = {"itc_3b": "6A", "itc_3b_a1": "6A1", "ios": "6F", "isd": "6G", "itc_clmd": "6H", "tran1": "6K", "tran2": "6L", "other": "6M"}
TABLE7 = {"rule37": "7A", "rule37a": "7A1", "rule38": "7A2", "rule39": "7B", "rule42": "7C", "rule43": "7D", "sec17": "7E", "revsl_tran1": "7F", "revsl_tran2": "7G"}
TABLE8 = {"itc_2a": "8A", "itc_inwd_supp": "8C", "itc_nt_availd": "8E", "itc_nt_eleg": "8F", "iog_taxpaid": "8G", "iog_itc_nxt": "8H1"}
TABLE15 = {"rfd_clmd": "15A", "rfd_sanc": "15B", "rfd_rejt": "15C", "rfd_pend": "15D", "tax_dmd": "15E", "tax_paid": "15F", "dmd_pend": "15G"}
TABLE16 = {"comp_supp": "16A", "deemed_supp": "16B", "not_returned": "16C"}
PAID = {"igst": "iamt", "cgst": "camt", "sgst": "samt", "cess": "csamt", "interest": "intr", "fee": "fee", "penalty": "pen", "other": "other"}


def _of(of: dict) -> dict:
    return {NAMES[k]: float(v) for k, v in of.items() if k in NAMES}


def gstr9(job: Job, ret: GstReturn) -> dict:
    from . import annual
    n = annual.work(ret)
    t = lambda names: {name: _of(n.table[key]) for name, key in names.items() if key in n.table}  # noqa: E731
    paid = lambda key: {"txpyble": float(n.number(key, "payable")), "txpaid_cash": float(n.number(key, "cash")), **{f"tax_paid_itc_{NAMES[h]}": float(n.number(key, f"by_{h}")) for h in HEADS}}  # noqa: E731
    out = {
        "gstin": job.gstin, "fp": job.portal_code, "isnil": "N", "table4": t(TABLE4), "table5": {k: {"txval": v["txval"]} for k, v in t(TABLE5).items() if "txval" in v},
        "table6": {**t(TABLE6_ONE), **{name: [{"itc_typ": kind, **_of(n.table[f"{key}_{kind}"])} for kind in KINDS if f"{key}_{kind}" in n.table] for name, key in TABLE6.items()}},
        "table7": {**t(TABLE7), "other": [{"desc": "Other reversals", **_of(n.table["7H"])}]}, "table8": t(TABLE8),
        "table9": {name: paid(f"9_{k}") if k in HEADS else {"txpyble": float(n.number(f"9_{k}", "payable")), "txpaid_cash": float(n.number(f"9_{k}", "cash"))} for k, name in PAID.items()},
        "table10": {"dbn_amd": _of(n.table[annual.T10]), "cdn_amd": _of(n.table[annual.T11]), "itc_rvsl": _of(n.table["T12"]), "itc_availd": _of(n.table["T13"])},
        "table14": {PAID[k]: {"txpyble": float(n.number(f"14_{k}", "payable")), "txpaid": float(n.number(f"14_{k}", "paid"))} for k in (*HEADS, "interest")},
        "table17": {"items": _hsn(ret, "")}}
    if ret.optional_items:
        out |= {"table15": {name: {**_of({h: n.number(key, h) for h in HEADS}), "intr": float(n.number(key, "interest")), "pen": float(n.number(key, "penalty")), "fee": float(n.number(key, "fee"))} for name, key in TABLE15.items()}, "table16": t(TABLE16),
                "table18": {"items": _hsn(ret, "INW")}}
    return out


def _hsn(ret: GstReturn, to: str) -> list[dict]:
    rows = GstHsn.objects.filter(ret=ret, supplied_to=to)
    return [{"hsn_sc": x.hsn_code, "uqc": x.uqc or "NA", "desc": x.description, "qty": float(x.quantity), "rt": float(x.gst_rate), "txval": float(x.taxable_value), **{NAMES[h]: float(getattr(x, h)) for h in HEADS}} for x in rows]
