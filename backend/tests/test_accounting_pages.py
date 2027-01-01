"""Every list, record, tab, form and button of both demo clients opens without an error."""
import json
from collections import Counter

import pytest
from django.db import transaction
from rest_framework.test import APIClient

from apps.accounting import demo, records
from apps.accounting.models import AcMember, Book, Document
from apps.accounting.spec import spec
from apps.core.models import User


def login(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.fixture
def partner(firm):
    return User.objects.create_user("partner1", password="x", firm=firm, role="partner", first_name="Priya", last_name="P")


@pytest.fixture(params=["kaveri", "nandi"])
def books(request, firm, preparer, partner):
    b = demo.load(firm, request.param)
    return b, login(partner), f"/api/accounting/{b.client_id}/"


def _some(data):
    """Three records of every state: all kinds of pages, in a time that one can wait for."""
    seen, out = Counter(), []
    for r in data["rows"]:
        state = next((c["t"] for c in r["v"] if isinstance(c, dict) and c.get("t")), "") + str([c for c in r["v"] if isinstance(c, str) and c in STATES][:1])
        seen[state] += 1
        if seen[state] <= 3:
            out.append(r["id"])
    return out[:14]


STATES = {"Draft", "Pending Approval", "Void", "Paid", "Partially Paid", "Sent", "Overdue", "Open", "Closed"}


class Walk:
    """Collects what broke, so that one run shows all of it."""

    def __init__(self, api, base):
        self.api, self.base, self.bad = api, base, Counter()
        self.refused = Counter()

    def __call__(self, what, method, path, body=None, keep=False):
        try:
            with transaction.atomic():
                r = getattr(self.api, method)(self.base + path, body, format="json") if method == "post" else self.api.get(self.base + path)
                data = json.loads(r.content) if r.content and "json" in r.get("Content-Type", "") else {}
                if not keep:
                    transaction.set_rollback(True)
        except Exception as e:  # noqa: BLE001
            import traceback
            at = [f for f in traceback.extract_tb(e.__traceback__) if "accounting" in f.filename and "tests" not in f.filename]
            self.bad[f"{what}: {type(e).__name__} {str(e)[:140]} @ {at[-1].filename.rsplit(chr(92), 1)[-1]}:{at[-1].lineno}" if at else f"{what}: {type(e).__name__} {str(e)[:200]}"] += 1
            return None
        if r.status_code >= 400:
            self.refused[f"{what}: {data.get('detail')}"] += 1
            return None
        return data

    def done(self):
        assert not self.bad, "\n".join(f"{n} x {k}" for k, n in self.bad.most_common(40))


def test_lists_records_and_tabs_open(books):
    b, api, base = books
    go = Walk(api, base)
    for path in ("frame", "home", "home?ie=Previous Year&basis=Cash&cf=This Quarter&te=This Month"):
        go(path, "get", path)
    for page, z in spec("pages").items():
        data = go(f"list {page}", "get", f"list/{page}")
        if not data:
            continue
        for v in z["views"]:
            go(f"view {page}", "get", f"list/{page}?view={v}&q=a")
        for s in z["sort"]:
            go(f"sort {page} {s}", "get", f"list/{page}?sort={s}&dir=-1")
        for key in _some(data):
            go(f"strip {page}", "get", f"strip/{page}/{key}")
            for tab in z["tabs"] or [""]:
                go(f"record {page} {tab}", "get", f"record/{page}/{key}?tab={tab}")
            go(f"print {page}", "get", f"print?of={page}/{key}")
    assert not go.refused, go.refused
    go.done()


def test_forms_open_and_answer(books):
    b, api, base = books
    go = Walk(api, base)
    for page, z in spec("pages").items():
        states = [go(f"new {page}", "get", f"form/{page}")]
        for key in (go(f"list {page}", "get", f"list/{page}") or {}).get("ids", [])[:12]:
            states += [go(f"edit {page}", "get", f"form/{page}?key={key}"), go(f"clone {page}", "get", f"form/{page}?from={key}")]
        for st in filter(None, states):
            labels = [f["l"] for sec in st["form"]["sections"] for f in sec["fields"]]
            go(f"try {page}", "post", f"form/{page}/try", {"s": st["s"], "what": [f"v:{x}" for x in labels]})
            for t in range(len(st["form"]["tabs"])):
                go(f"tab {page} {t}", "post", f"form/{page}/try", {"s": {**st["s"], "tab": t}, "what": []})
            if st["s"].get("lines"):
                go(f"line {page}", "post", f"form/{page}/try", {"s": st["s"], "what": ["line:add", "line:0:qty", "line:0:rate", "line:del:0"]})
            for name in (st["form"]["table"] or {}).get("add", []):
                go(f"tool {page} {name}", "post", f"form/{page}/tool", {"s": st["s"], "do": name}) if name not in ("Add New Row", "New Header") else None
    go.done()


@pytest.mark.parametrize("part", [0, 1])
def test_every_button_answers(books, part):
    b, api, base = books
    go = Walk(api, base)
    for page, z in list(spec("pages").items())[part::2]:
        seen = Counter()
        for row in (go(f"list {page}", "get", f"list/{page}") or {}).get("ids", []):
            rec = go(f"record {page}", "get", f"record/{page}/{row}")
            if not rec or seen[rec["state"]] > 2:
                continue
            seen[rec["state"]] += 1
            names = [*rec["buttons"], *rec["more"], *([rec["main"]] if rec["main"] else []), *((rec["next"] or {}).get("do") or [])]
            for do in names:
                got = go(f"{page} {do}", "post", f"act/{page}/{row}", {"do": do})
                assert got is None or got, f"{page} {do} answers nothing"
                if got and got.get("go") and "/new?" in got["go"]:
                    where, _, q = got["go"].partition("/new?")
                    go(f"{page} {do} opens {where}", "get", f"form/{where}?{q}")
        for do in z["bulk"]:
            ids = (go(f"list {page}", "get", f"list/{page}") or {}).get("ids", [])[:3]
            if ids:
                go(f"bulk {page} {do}", "post", f"bulk/{page}", {"do": do, "keys": ids})
    print("\n".join(f"{n} x {k}" for k, n in go.refused.most_common(200)))
    assert not [k for k in go.refused if "not possible here" in k], [k for k in go.refused if "not possible here" in k]
    go.done()


def test_dropdowns_open(books):
    b, api, base = books
    go = Walk(api, base)
    for kind, args in {"party": ("customer", "vendor", "any", "ecom"), "account": ("bank", "expense", "income", "cost", "asset", "stock", "payable", "receivable", "vendadv", "same", "pl", "all"), "item": ("buy", "sell", "track"), "tax": ("", "inter", "intra"), "tags": ("",), "user": ("",),
                       "list": ("state", "tds", "s3", "terms", "invoice", "bill", "assettype", "pricelist", "project", "task", "godown", "year", "language", *spec("lists"))}.items():
        for of in args:
            got = go(f"pick {kind} {of}", "get", f"pick/{kind}?of={of}")
            assert got is None or all(len(x) == 4 for x in got["items"]), (kind, of)
    go.done()
