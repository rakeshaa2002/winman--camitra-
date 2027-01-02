"""Item groups, composite items, transfer orders, the timer, projects and price lists: what the forms of these pages do (brief, D2, D4-D6, D26, D27)."""
import datetime as dt
from decimal import Decimal as D

import pytest
from django.utils import timezone

from apps.accounting import godowns, ledger, projects, stock
from apps.accounting.books import Books
from apps.accounting.models import Document, Item, Simple
from test_accounting_books import checks
from test_accounting_steps import Desk, desk, people  # noqa: F401

OK = ["Credit limit", "Not enough stock"]


def grid(desk, start):
    return next(f for s in desk.got["form"]["sections"] for f in s["fields"] if f["k"] == "grid" and f["l"].startswith(start))


def rows(desk, page):
    return {r["id"]: r for r in desk.get(f"list/{page}?view=All")["rows"]}



# ------------------------------------------------ item groups

def group(desk, **more):
    desk.form("itemgroups", **{"Item Group Name": "Stool", "Attribute": "Colour; size", "Options": "black, grey; small, large", "HSN Code": "9401", **more})
    return grid(desk, "Item Name")["key"]


def test_each_combination_of_a_group_is_an_item(desk):  # noqa: F811
    k = group(desk)
    lines = desk.got["s"]["g"][k]
    assert [r[0] for r in lines] == ["Stool, black, small", "Stool, black, large", "Stool, grey, small", "Stool, grey, large"]
    lines[0][2:6] = ["4", "1000", "260", "450"]
    desk.got = desk.post("form/itemgroups/tool", {"s": desk.got["s"], "do": "copy_all"})
    assert [r[2:6] for r in desk.got["s"]["g"][k]] == [["4", "1000", "260", "450"]] * 4
    key = desk.save("Save")["key"]
    b = Books(desk.book)
    made = [i for i in b.items.values() if i.data.get("group") == key]
    assert len(made) == 4 and {(i.gst, i.hsn, i.rate, i.cost, i.open_qty, i.open_rate) for i in made} == {(D(18), "9401", D(450), D(260), D(4), D(250))}
    assert sum(stock.on_hand(b)[i.pk][1] for i in made) == 4000
    checks(b)
    v = rows(desk, "itemgroups")[key]
    assert "Colour: black, grey; size: small, large" in str(v) and "16" in str(v)
    assert "Stool, grey, large" in str(desk.get(f"record/itemgroups/{key}"))


def test_a_group_is_changed(desk):  # noqa: F811
    k = group(desk)
    key = desk.save("Save")["key"]
    first = {i.name: i.pk for i in Item.objects.filter(book=desk.book, data__group=key)}
    desk.form("itemgroups", f"key={key}").type("Options", "black, white; small, large").type("Item Group Name", "Bar stool")
    assert [r[0] for r in desk.got["s"]["g"][k]] == ["Bar stool, black, small", "Bar stool, black, large", "Bar stool, white, small", "Bar stool, white, large"]
    desk.save("Save")
    now = {i.name: i.pk for i in Item.objects.filter(book=desk.book, data__group=key)}
    assert len(now) == 4 and now["Bar stool, black, small"] == first["Stool, black, small"]
    desk.act("itemgroups", key, "Mark as Inactive")
    assert not Item.objects.filter(book=desk.book, data__group=key, active=True).exists()
    desk.act("itemgroups", key, "Delete", ok=["Delete"])
    assert not Item.objects.filter(book=desk.book, data__group=key).exists()


def test_a_group_with_too_few_options_or_a_name_twice_is_refused(desk):  # noqa: F811
    group(desk, Attribute="Colour")
    assert "semicolon" in desk.save("Save", 400)["detail"]
    k = group(desk)
    desk.got["s"]["g"][k][1][0] = desk.got["s"]["g"][k][0][0]
    assert "stands twice" in desk.save("Save", 400)["detail"]


# ------------------------------------------------ composite items

def part(b, name):
    return next(i for i in b.items.values() if i.name == name)


def test_a_set_is_an_item_of_the_stock(desk):  # noqa: F811
    b = Books(desk.book)
    table, chair = part(b, "Work Table"), part(b, "Work Chair")
    desk.form("composite", Name="Team place", **{"HSN Code": "9403", "Unit": "SET"})
    desk.got["s"]["g"]["Associated Items"] = [[table.key, "1", "12500", "6000"], [chair.key, "2", "6200", "3000"]]
    desk.got = desk.post("form/composite/tool", {"s": desk.got["s"], "do": "total_sell"})
    desk.got = desk.post("form/composite/tool", {"s": desk.got["s"], "do": "total_cost"})
    assert (desk.got["s"]["v"]["Selling Price"], desk.got["s"]["v"]["Cost Price"]) == ("24900", "12000")
    key = desk.save("Save")["key"]
    b = Books(desk.book)
    whole = next(i for i in b.items.values() if i.data.get("set") == key)
    assert (whole.rate, whole.cost, whole.gst, whole.track) == (D(24900), D(12000), D(18), True)
    had = stock.on_hand(b)
    desk.act("composite", key, "Make sets", {"q": "2", "d": str(b.today)})
    b = Books(desk.book)
    have = stock.on_hand(b)
    assert have[whole.pk][0] == 2 and have[chair.pk][0] == had[chair.pk][0] - 4
    assert have[whole.pk][1] == had[table.pk][1] - have[table.pk][1] + had[chair.pk][1] - have[chair.pk][1]
    checks(b)
    assert "1 Work Table, 2 Work Chair" in str(rows(desk, "composite")[key])
    assert "used in entries" in desk.act("composite", key, "Delete", ok=["Delete"])["say"]["text"]


def test_a_set_cannot_contain_itself(desk):  # noqa: F811
    b = Books(desk.book)
    desk.form("composite", Name="Inner", **{"HSN Code": "9403", "Selling Price": "10", "Cost Price": "5"})
    desk.got["s"]["g"]["Associated Items"] = [[part(b, "Work Chair").key, "1", "", ""]]
    key = desk.save("Save")["key"]
    own = Simple.objects.get(book=desk.book, page="composite", key=key).data["item"]
    desk.form("composite", f"key={key}")
    desk.got["s"]["g"]["Associated Items"].append([own, "1", "", ""])
    assert "contain itself" in desk.save("Save", 400)["detail"]


def test_the_set_of_the_demo_client_can_be_changed(desk):  # noqa: F811
    desk.form("composite", "key=co1")
    assert len(desk.got["s"]["g"]["Associated Items"]) == 3


# ------------------------------------------------ transfer orders

def transfer(desk, item, q, frm="Main store", to="Whitefield showroom", key=""):
    desk.form("transfers", f"key={key}" if key else "", **{"From Godown": frm, "To Godown": to})
    desk.got["s"]["g"]["Items"] = [[item, "", q]]
    return desk


def test_goods_leave_and_arrive(desk):  # noqa: F811
    b = Books(desk.book)
    chair = part(b, "Work Chair")
    at = lambda: godowns.stock_at(Books(desk.book))[chair.pk]  # noqa: E731
    all_, before = stock.on_hand(b)[chair.pk][0], ledger.balances(b, b.today)
    key = transfer(desk, chair.key, "5").save("Save")["key"]
    assert (at()["Main store"], at()[godowns.WAY], at()["Whitefield showroom"]) == (all_ - 5, 5, 0)
    r = desk.get(f"record/transfers/{key}")
    assert r["state"] == "In Transit" and "Mark as Received" in r["buttons"]
    desk.act("transfers", key, "Mark as Received")
    assert (at()["Main store"], at()[godowns.WAY], at()["Whitefield showroom"]) == (all_ - 5, 0, 5)
    r = desk.get(f"record/transfers/{key}")
    assert r["state"] == "Transferred" and r["buttons"] == []
    assert desk.act("transfers", key, "Mark as Received", status=400)
    assert ledger.balances(Books(desk.book), b.today) == before
    assert "Whitefield showroom" in str(desk.get(f"record/items/{chair.key}"))
    assert "5 to transfer" not in str(transfer(desk, chair.key, "5", "Whitefield showroom", "Main store").save("Save"))
    assert "in Whitefield showroom" in transfer(desk, chair.key, "1", "Whitefield showroom", "Main store").save("Save", 400)["detail"]


def test_a_transfer_that_cannot_be(desk):  # noqa: F811
    b = Books(desk.book)
    chair = part(b, "Work Chair")
    assert "same place" in transfer(desk, chair.key, "1", to="Main store").save("Save", 400)["detail"]
    assert "to transfer" in transfer(desk, chair.key, "100000").save("Save", 400)["detail"]
    key = transfer(desk, chair.key, "100000").save("Save as Draft")["key"]
    assert Simple.objects.get(book=desk.book, page="transfers", key=key).status == "Draft"
    desk.book.settings = {**desk.book.settings, "branches": [{"name": "Chennai", "gstin": "33" + b.book.org["gstin"][2:], "state": "33"}], "godown_branches": {"Whitefield showroom": "Chennai"}}
    desk.book.save()
    assert "make a tax invoice" in transfer(desk, chair.key, "1").save("Save", 400)["detail"]


def test_the_branch_of_a_godown(desk):  # noqa: F811
    desk.book.settings = {**desk.book.settings, "branches": [{"name": "Hubli", "gstin": "", "state": "29"}]}
    desk.book.save()
    grid_ = desk.get("settings?page=Godowns")["blocks"][0]
    assert grid_["cols"][1][0] == "Branch"
    lines = [{"key": r["key"], "v": [r["v"][0], "Hubli" if n else r["v"][1], r["v"][2]]} for n, r in enumerate(grid_["rows"])]
    desk.post("settings", {"page": "Godowns", "do": "Save", "key": "", "v": {"rows": lines}})
    desk.book.refresh_from_db()
    assert desk.book.settings["godown_branches"] == {"Whitefield showroom": "Hubli"}


# ------------------------------------------------ time

@pytest.mark.parametrize("text,n", [("1:30", 90), ("2.5", 150), ("09:00-11:30", 150), ("9 am to 1 pm", 240), ("11-1 pm", 120), ("9-11:30 am", 150), ("22:00-01:00", 180), ("", 0), ("soon", 0), ("25:00-26:00", 0), ("10:00-10:00", 0)])
def test_time_spent(text, n):
    assert projects.minutes(text) == n


def log(desk, project, task, time, user="Asha Menon", do="Save", **v):
    desk.form("timesheet", **{"Project Name": project, "Task Name": task, "User": user, **v})
    desk.got["s"]["v"]["Time Spent"] = time
    return desk.save(do)


def test_the_timer(desk, people):  # noqa: F811
    key = log(desk, "Coastal Offices, floor 3", "Design", "", do="Start Timer")["key"]
    x = Simple.objects.get(book=desk.book, page="timesheet", key=key)
    assert x.data["timer"]["user"] == people["partner"].pk and "running since" in str(rows(desk, "timesheet")[key])
    assert "Stop Timer" in desk.get(f"record/timesheet/{key}")["buttons"]
    desk.form("timesheet", **{"Project Name": "Coastal Offices, floor 3", "Task Name": "Drawing", "User": "Asha Menon"})
    assert "running already" in desk.save("Start Timer", 400)["detail"]
    x.data["timer"]["at"] = (timezone.now() - dt.timedelta(minutes=74, seconds=30)).isoformat()
    x.save()
    assert "01:15" in desk.act("timesheet", key, "Stop Timer")["toast"]
    x.refresh_from_db()
    assert x.data["Time"] == "01:15" and "timer" not in x.data
    desk.act("timesheet", key, "Start Timer")
    x.refresh_from_db()
    x.data["timer"]["at"] = (timezone.now() - dt.timedelta(minutes=9, seconds=30)).isoformat()
    x.save()
    assert "01:25 in all" in desk.act("timesheet", key, "Stop Timer")["toast"]


# ------------------------------------------------ projects

def project(desk, how, cost="", rate="", users=(), tasks=(), **v):
    b = Books(desk.book)
    who = next(p.key for p in b.parties.values() if p.name == "Hills and Valley Hotels")
    desk.form("projects", **{"Project Name": "Annexe", "Customer Name": who, "Billing Method": how, **v})
    s = desk.got["s"]
    s["v"].update({k: x for k, x in (("Total Project Cost", cost), ("Rate Per Hour", rate)) if x})
    s["g"][grid(desk, "User")["key"]], s["g"][grid(desk, "Task")["key"]] = [list(u) for u in users], [list(t) for t in tasks]
    return desk.save("Save")["key"]


def invoice(desk, key, sort, to="2026-12-31"):
    return desk.form("invoices", f"project={key}&to={to}&exp=0&sort={sort}")


TASKS = [["Design", "", "1000", "4", True], ["Site visit", "", "600", "", True], ["Meeting", "", "", "", False]]


def test_the_rate_of_a_task_and_how_the_lines_are_sorted(desk):  # noqa: F811
    key = project(desk, "Based on Task Hours", tasks=TASKS)
    log(desk, "Annexe", "Design", "2:20", Date="2026-12-01")
    log(desk, "Annexe", "Design", "9:00-10:00", "Vikram Shetty", Date="2026-12-02")
    log(desk, "Annexe", "Site visit", "3", Date="2026-12-03")
    desk.form("timesheet", **{"Project Name": "Annexe", "Task Name": "Meeting"})
    assert desk.got["s"]["v"]["Billable"] is False
    assert "5,133.33" in str(rows(desk, "projects")[key])
    sums = lambda: (len([l for l in desk.got["s"]["lines"] if l.get("rate")]), desk.got["form"]["totals"])  # noqa: E731
    for sort, n in (("Single line for the project", 1), ("Show all timesheet entries individually", 3), ("Group By tasks", 2), ("Group By tasks and users", 3)):
        invoice(desk, key, sort)
        assert sums()[0] == n, sort
        assert "5,133.3" in str(sums()[1]), sort
    assert len(invoice(desk, key, "Group By tasks", "2026-12-02").got["s"]["lines"]) == 2  # one line and the empty one
    invoice(desk, key, "Single line for the project")
    got = desk.save("Save and Send", ok=OK)
    assert "key" in got, got
    states = lambda: {t.status for t in Simple.objects.filter(book=desk.book, page="timesheet", data__Project="Annexe")}  # noqa: E731
    assert states() == {"Invoiced"}
    assert "0.00" in str(rows(desk, "projects")[key]) and "06:20" in str(rows(desk, "projects")[key])
    desk.act("invoices", got["key"], "Void", {"r": "Wrong customer"})
    assert Document.objects.get(book=desk.book, key=got["key"]).status == "Void" and states() == {"Unbilled"}


def test_the_rate_of_a_person(desk):  # noqa: F811
    key = project(desk, "Based on Staff Hours", users=[["Asha Menon", "", "1500", "10"], ["Vikram Shetty", "", "900", ""]])
    log(desk, "Annexe", "Design", "1:00")
    log(desk, "Annexe", "Design", "2:00", "Vikram Shetty")
    assert projects.project_hours(Books(desk.book))["Annexe"]["Unbilled Amount"] == "3300.00"
    lines = invoice(desk, key, "Group By tasks").got["s"]["lines"]
    assert (lines[0]["qty"], lines[0]["rate"]) == ("1", "3300")  # two rates in one line: one amount


def test_a_fixed_price_is_billed_once(desk):  # noqa: F811
    key = project(desk, "Fixed Cost for Project", cost="50000")
    log(desk, "Annexe", "Design", "4:00")
    lines = invoice(desk, key, "Single line for the project").got["s"]["lines"]
    assert lines[0]["rate"] == "50000"
    desk.line(0, rate="20000")
    got = desk.save("Save and Send", ok=OK)
    assert "key" in got, got
    assert projects.project_hours(Books(desk.book))["Annexe"]["Unbilled Amount"] == "30000.00"
    assert invoice(desk, key, "").got["s"]["lines"][0]["rate"] == "30000"


def test_budget_tasks_of_another_project_and_a_new_name(desk):  # noqa: F811
    project(desk, "Based on Task Hours", tasks=TASKS)
    log(desk, "Annexe", "Design", "5:00")
    desk.form("projects", "", **{"Project Name": "Second", "Billing Method": "Based on Task Hours"})
    assert "win" in desk.post("form/projects/tool", {"s": desk.got["s"], "do": "import_tasks"})
    desk.got = desk.post("form/projects/tool", {"s": desk.got["s"], "do": "import_tasks", "v": {"p": "Annexe"}})
    assert [r[0] for r in grid(desk, "Task")["rows"]] == ["Design", "Site visit", "Meeting"]
    key = Simple.objects.get(book=desk.book, page="projects", name="Annexe").key
    desk.form("projects", f"key={key}", **{"Project Name": "Annexe II", "Add budget for this project": True, "Budget Type": "Total Project Hours (HH)", "Total Budget Hours or Cost": "4"})
    desk.save("Save")
    assert Simple.objects.get(book=desk.book, page="timesheet", data__Project="Annexe II").data["Time"] == "05:00"
    seen = str(desk.get(f"record/projects/{key}"))
    assert "125%, over the budget" in seen and "(over)" in seen


def test_the_watchlist_of_the_dashboard(desk):  # noqa: F811
    assert len(desk.get("home")["blocks"]["projects"]) == 2
    project(desk, "Based on Project Hours", rate="700", **{"Add to the watchlist on my dashboard": True})
    assert [p["v"][0] for p in desk.get("home")["blocks"]["projects"]] == ["Annexe"]


# ------------------------------------------------ price lists

def test_price_lists_on_an_invoice(desk):  # noqa: F811
    b = Books(desk.book)
    chair, who = part(b, "Work Chair"), next(p.key for p in b.parties.values() if p.name == "Hills and Valley Hotels")
    desk.form("pricelists", Name="Hotels", **{"Item Rate": "Markup or Markdown the item rates by a percentage", "Percentage": "-7", "Round Off To": "0.99"}).save("Save")
    desk.form("pricelists", Name="One chair", **{"Item Rate": "Enter the rate individually for each item"})
    k = grid(desk, "Table of items")["key"]
    desk.got["s"]["g"][k] = [[chair.key, "", "5555"]]
    one = desk.save("Save")["key"]
    rate = lambda name: desk.form("invoices", **{"Customer Name": who, "Price List": name}).line(0, item=chair.key).got["s"]["lines"][0]["rate"]  # noqa: E731
    assert D(rate("")) == 6200
    assert D(rate("Hotels")) == D("5766.99") or D(rate("Hotels")) == D("5765.99")
    assert D(rate("One chair")) == 5555
    desk.act("pricelists", one, "Mark as Inactive")
    assert "One chair" not in str(desk.get("pick/list?of=pricelist&page=invoices"))


# ------------------------------------------------ lines from Excel

def test_expenses_pasted_from_excel(desk):  # noqa: F811
    b = Books(desk.book)
    desk.form("expenses", "bulk=1")
    cols = [c["c"] for c in desk.got["form"]["table"]["cols"]]
    rent = next(x for x in b.accounts.values() if x.type == "Expense" and x.active)
    line = {"Date": "05-12-2026", "Expense Account": rent.name, "Amount": "1,250.50", "Paid Through": "No such bank"}
    desk.got = desk.post("form/expenses/tool", {"s": desk.got["s"], "do": "paste", "v": {"g": "Bulk", "r": 1, "c": 0, "rows": [[line.get(c, "") for c in cols]] * 2}})
    got = desk.got["s"]["g"]["Bulk"]
    assert len(got) >= 3
    row = dict(zip(cols, got[2]))
    assert (row["Date"], row["Expense Account"], row["Amount"], row["Paid Through"]) == ("2026-12-05", rent.key, "1250.50", "")
    assert "No such bank" in str(desk.got)
