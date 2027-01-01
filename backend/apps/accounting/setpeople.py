"""
Settings, Users and Rights (brief, J4 and J5): logins, roles and approvals.

A new login gets no password from us. The Partner gives the person a link that works once and for three days; there he chooses his own.
Logins from outside the firm (client, auditor, timesheet staff) have the role "outside" in CA Mitra: core/permissions.py lets them
reach nothing but the books they were added to.
"""
from __future__ import annotations

import re

from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from rest_framework.authtoken.models import Token

from apps.core.exceptions import BusinessRuleError
from apps.core.models import User

from . import rules, store
from .access import OUTSIDE, Access, own_role, roles_of
from .actions import field, win
from .books import Books
from .forms import Ask, stop
from .models import AcMember, AcRole, Book, Document
from .spec import options, spec
from .sums import D
from .text import num

LOGIN = {"Partner": "partner", "Manager": "reviewer"}  # what a new login may do in the rest of CA Mitra; everybody else prepares
SCOPE = ["Only assigned clients", "All clients"]
LETTER = {"View": "v", "Create": "c", "Edit": "e", "Delete": "d", "Approve": "a", "Assign Owner": "o"}
KIND = {"Sales": "Sales transactions", "Purchases": "Purchase transactions", "Accountant": "Journals"}


def _only_partner(a: Access):
    if a.own != "Partner" or a.role != "Partner":
        raise BusinessRuleError("Only a Partner changes logins, roles and approvals.", code="no_right", status_code=403)


# ------------------------------------------------ users

def _user(a: Access, key: str) -> User:
    u = User.objects.filter(firm_id=a.user.firm_id, pk=int(key) if str(key).isdigit() else 0).first()
    if u is None:
        stop("This user is not there any more")
    return u


def _clients(u: User) -> tuple[str, list[AcMember]]:
    rows = list(AcMember.objects.filter(user=u).select_related("book__client"))
    single = [m for m in rows if m.book_id]
    return (SCOPE[0] if single or u.role == "outside" else SCOPE[1]), single


def _users(b: Books, a: Access, name: str, q) -> list[dict]:
    rows = []
    for u in User.objects.filter(firm_id=a.user.firm_id).order_by("-is_active", "first_name", "username"):
        scope, single = _clients(u)
        here = next((m.role for m in single if m.book_id == b.book.pk), None) or (own_role(u, b.book) if scope == SCOPE[1] else single[0].role if single else "-")
        state = "Inactive" if not u.is_active else "Invited" if not u.has_usable_password() else "Active"
        menu = ["Edit user", *(["Link for the first login"] if state == "Invited" else ["Link for a new password"] if state == "Active" and u.pk != a.user.pk else []), *(["Mark as Inactive"] if u.is_active and u.pk != a.user.pk else ["Mark as Active"] if not u.is_active else []), *(["Delete user"] if u.pk != a.user.pk else [])]
        rows.append({"key": str(u.pk), "v": [{"t": u.get_full_name() or u.username, "sub": u.email or u.username}, here, scope if scope == SCOPE[1] else ", ".join(m.book.client.name for m in single[:3]) + (f" and {len(single) - 3} more" if len(single) > 3 else ""), {"t": state, "k": "s"}], "menu": menu if a.own == "Partner" else []})
    out = [{"b": "table", "cols": ["User", "Role", "Clients", "Status"], "rows": rows}]
    if b.book.demo:
        people = [p if isinstance(p, list) else [p.get("name"), p.get("mail"), p.get("role"), p.get("status"), p.get("clients")] for p in b.setting("people") or []]
        out.append({"b": "table", "t": "People of the demo client, without a login", "cols": ["User", "Role", "Clients", "Status"], "rows": [{"v": [{"t": p[0], "sub": p[1]}, p[2], p[4] if len(p) > 4 else "", {"t": p[3] if len(p) > 3 else "", "k": "s"}]} for p in people]})
    return out + [{"b": "note", "t": "A user with entries is never deleted, only inactive: the name has to stay in the audit trail. A client, an auditor or timesheet staff sees nothing of CA Mitra but the books they were added to."}]


def _form(b: Books, a: Access, do: str, u: User | None) -> dict:
    scope, single = _clients(u) if u else (SCOPE[0], [])
    mine = {m.book_id for m in single} or ({b.book.pk} if not u else set())
    role = (single[0].role if single else own_role(u, None)) if u else "Article"
    names = list(roles_of(a.user.firm))
    F = [field("n", "Name", v=(u.get_full_name() or u.username) if u else "", must=True), field("e", "Email Address", v=(u.email or "") if u else "", must=not u), {**field("r", "Role", "list", role, text=role, must=True), "opts": names}, {**field("c", "Clients", "seg", scope), "opts": SCOPE}]
    books = Book.objects.filter(firm_id=a.user.firm_id).select_related("client").order_by("client__name")
    return win(do, "Edit user" if u else "Invite User", F, "Save" if u else "Send", wide=600, search=1, table={"cols": [["Assigned client", 0]], "rows": [{"key": str(x.pk), "v": [x.client.name], "tick": x.pk in mine} for x in books]},
               note="" if u else "The person gets a link and chooses their own password. The mail opens in your own mail program.")


def _member(a: Access, u: User, role: str, scope: str, keys: list[int]):
    for m in AcMember.objects.filter(user=u):
        m.delete()
    if scope == SCOPE[1]:
        AcMember(user=u, book=None, role=role).save()
    for x in Book.objects.filter(firm_id=a.user.firm_id, pk__in=keys) if scope == SCOPE[0] else []:
        AcMember(user=u, book=x, role=role).save()


def _checked(a: Access, v: dict, u: User | None) -> tuple[str, str, str, list[int]]:
    name, role, scope = re.sub(r"\s+", " ", v.get("n") or "").strip()[:150], v.get("r") or "", v.get("c") or SCOPE[0]
    had = {m.book_id for m in _clients(u)[1]} if u else set()
    keys = [int(k) for k in v.get("keys") or [] if str(k).isdigit()] or ([] if u is None else list(had))
    if not name:
        stop("Enter the name", "n")
    if role not in roles_of(a.user.firm):
        stop("Choose the role", "r")
    if role in OUTSIDE and scope != SCOPE[0]:
        stop(f"{role} is a login from outside the firm. It is always for single clients.", "c")
    if scope == SCOPE[0] and not keys:
        stop("Tick at least one client")
    if role == "Partner" and scope == SCOPE[0]:
        stop("A Partner sees all clients", "c")
    return name, role, scope, keys


def _invite(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    _only_partner(a)
    if v is None:
        return _form(b, a, "Invite User", None)
    if "keys" in v and not v["keys"] and v.get("c") == SCOPE[0]:
        v = {**v, "keys": [str(b.book.pk)]}  # the client that is open stands ticked
    who, role, scope, keys = _checked(a, v, None)
    mail = (v.get("e") or "").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", mail):
        stop("This is no mail address", "e")
    if User.objects.filter(username__iexact=mail).exists():
        stop("There is a login with this mail address already", "e")
    first, _, last = who.partition(" ")
    u = User(username=mail, email=mail, first_name=first[:150], last_name=last[:150], firm_id=a.user.firm_id, role="outside" if role in OUTSIDE else LOGIN.get(role, "preparer"))
    u.set_unusable_password()
    u.save()
    _member(a, u, role, scope, keys)
    store.log(b, "user", f"Invited {who} as {role}, {scope.lower()}", "settings", new={"user": mail, "role": role, "clients": keys if scope == SCOPE[0] else "all"})
    return _link(b, a, u)


def _link(b: Books, a: Access, u: User) -> dict:
    token = f"{u.pk}-{default_token_generator.make_token(u)}"
    s, t = rules.template(b, "User Invite", "Your login for the books of %CompanyName%", "Hello %CustomerName%,\n\nyou can work in the books of %CompanyName% now. Open the link that I send you and choose your password. It works once, for three days.\n\n%UserName%")
    fill = {"CustomerName": u.first_name or u.username, "UserName": a.user.get_full_name() or a.user.username}
    rules.ready(b, "User Invite", u.email, rules.put_in(b, s, **fill), rules.put_in(b, t, **fill), "settings", str(u.pk), once=False)
    store.log(b, "user", f"Login link made for {u.get_full_name() or u.username}", "settings")
    return {"link": {"title": f"Login link for {u.get_full_name() or u.username}", "path": f"/accounting/invite/{token}", "text": f"Give this link only to {u.get_full_name() or u.username}. It works once, for three days. The login name is {u.username}. A mail is ready under Mails; put the link into it."}}


def _new_link(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    _only_partner(a)
    u = _user(a, key)
    if not u.is_active:
        stop("This user is inactive")
    return _link(b, a, u)


def of_link(token: str) -> User:
    pk, _, t = token.partition("-")
    u = User.objects.filter(pk=int(pk), is_active=True).first() if pk.isdigit() else None
    if u is None or not default_token_generator.check_token(u, t):
        raise BusinessRuleError("This link does not work any more. Ask the Partner for a new one.", code="not_found", status_code=404)
    return u


def choose_password(token: str, password: str, again: str) -> dict:
    """The person behind the link chooses his password; the link is used up by it."""
    u = of_link(token)
    if password != again:
        stop("The two passwords are not the same", "again")
    try:
        validate_password(password, u)
    except ValidationError as e:
        stop(" ".join(e.messages), "password")
    if len(password) < 8:
        stop("At least 8 signs", "password")
    u.set_password(password)
    u.save()
    Token.objects.filter(user=u).delete()
    return {"username": u.username}


def _edit(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    _only_partner(a)
    u = _user(a, key)
    if v is None:
        return _form(b, a, "Edit user", u)
    scope_, single = _clients(u)
    picked = {str(m.book_id) for m in single}
    ticks = v.get("ticks") or {}  # only what was changed comes back
    keys = {k for k in picked if ticks.get(k, True)} | {k for k, on in ticks.items() if on} if ticks else set(v.get("keys") or []) | picked
    who, role, scope, keys = _checked(a, {**v, "keys": list(keys)}, u)
    if (role in OUTSIDE) != (u.role == "outside"):
        stop("A login of the firm does not become one from outside, or the other way round. Make this one inactive and invite the person again.", "r")
    was = own_role(u, None)
    if u.pk == a.user.pk and role != "Partner":
        stop("Nobody takes away their own rights. Another Partner has to do it.", "r")
    if was == "Partner" and role != "Partner" and not _other_partner(a, u):
        stop("This is the last Partner. Somebody has to be able to change the rights.", "r")
    first, _, last = who.partition(" ")
    u.first_name, u.last_name = first[:150], last[:150]
    mail = (v.get("e") or "").strip()
    if mail and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", mail):
        stop("This is no mail address", "e")
    u.email = mail or u.email
    u.save()
    _member(a, u, role, scope, keys)
    store.log(b, "user", f"{who}: {role}, {scope.lower()}", "settings", old={"role": was, "clients": [m.book_id for m in single] or "all"}, new={"role": role, "clients": keys if scope == SCOPE[0] else "all"})
    return {"toast": "Saved"}


def _other_partner(a: Access, u: User) -> bool:
    return any(own_role(x, None) == "Partner" for x in User.objects.filter(firm_id=a.user.firm_id, is_active=True).exclude(pk=u.pk))


def _active(b: Books, a: Access, name: str, key: str, v, ok, on=False) -> dict:
    _only_partner(a)
    u = _user(a, key)
    if u.pk == a.user.pk:
        stop("Nobody shuts himself out")
    if not on and own_role(u, None) == "Partner" and not _other_partner(a, u):
        stop("This is the last Partner")
    if not on and "off" not in ok:
        raise Ask(ask="sure", title="Mark as Inactive", text=f"{u.get_full_name() or u.username} cannot log in any more, and is logged out now. The entries stay.", yes="Mark as Inactive", code="off")
    u.is_active = on
    u.save()
    if not on:
        Token.objects.filter(user=u).delete()
    store.log(b, "user", f"{u.get_full_name() or u.username} is {'active' if on else 'inactive'}", "settings")
    return {"toast": f"{u.get_full_name() or u.username} is {'active' if on else 'inactive'}"}


def _never(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    return {"say": {"title": "Cannot be deleted", "text": "A user is never deleted, because his name stands in the audit trail. Mark him as inactive: then he cannot log in."}}


# ------------------------------------------------ roles

def _roles(b: Books, a: Access, name: str, q) -> list[dict]:
    all_ = roles_of(a.user.firm)
    sel = q.get("role") if q.get("role") in all_ else "Article"
    r = all_[sel]
    parts = []
    for part, lines, extra in spec("rights"):
        base = r["rights"].get(part, r["rights"].get("all", "-"))
        cols = [*spec("rightCols"), *extra]
        rows = []
        for l in lines:
            has = r["rights"].get(f"{part}/{l}", base)
            rows.append({"l": l, "on": [all(x in has for x in "vced") if c == "Full Access" else LETTER[c] in has or c == "Assign Owner" and "d" in has for c in cols]})
        parts.append({"part": part, "cols": cols, "rows": rows})
    return [{"b": "roles", "roles": list(all_), "sel": sel, "note": r["note"], "ready": r["ready"], "parts": parts, "more": [[x, x in r["more"]] for x in spec("morePerm")], "ticks": [[x, x in r["ticks"]] for x in spec("ticks")], "menu": [] if r["ready"] or a.own != "Partner" else ["Rename role", "Delete role"]}]


def _roles_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    _only_partner(a)
    r = AcRole.objects.filter(firm_id=a.user.firm_id, name=v.get("role") or "").first()
    if r is None:
        stop("A ready role stays as it is. Copy it with New Role, then change the copy.")
    rights, old = {"all": "-"}, {"rights": r.rights, "more": r.more, "ticks": r.ticks}
    given = {p["part"]: {x["l"]: x["on"] for x in p["rows"]} for p in v.get("parts") or []}
    for part, lines, extra in spec("rights"):
        cols, whole = [*spec("rightCols"), *extra], set()
        for l in lines:
            on = (given.get(part, {}).get(l) or [False] * len(cols))[:len(cols)]
            got = {LETTER[c] for c, x in zip(cols, on) if x and c != "Full Access"}
            if got and "v" not in got:
                got.add("v")  # who may change a thing has to see it
            rights[f"{part}/{l}"] = "".join(x for x in "vcedao" if x in got) or "-"
            whole |= got
        rights[part] = "".join(x for x in "vcedao" if x in whole) or "-"
    r.rights, r.more, r.ticks = rights, [x for x in spec("morePerm") if x in (v.get("more") or [])], [x for x in spec("ticks") if x in (v.get("ticks") or [])]
    r.save()
    store.log(b, "user", f"Rights of the role {r.name} changed", "settings", old=old, new={"rights": r.rights, "more": r.more, "ticks": r.ticks})
    return {"toast": "Saved"}


def _role_new(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    _only_partner(a)
    all_ = roles_of(a.user.firm)
    if v is None:
        names = [x for x in all_ if x != "Partner"]
        return win("New Role", "New Role", [field("n", "Role Name", must=True), field("d", "Description", "area", help="At most 500 letters"), {**field("c", "Copy the rights of", "list", "Article", text="Article"), "opts": names}])
    n = re.sub(r"\s+", " ", v.get("n") or "").strip()[:80]
    if not n or n.lower() in [x.lower() for x in all_]:
        stop("Enter a name that is not there yet", "n")
    if v.get("c") not in all_ or v["c"] == "Partner":
        stop("Choose the role to copy", "c")
    src = all_[v["c"]]
    AcRole(firm_id=a.user.firm_id, name=n, note=(v.get("d") or "")[:300], rights=dict(src["rights"]), more=list(src["more"]), ticks=list(src["ticks"])).save()
    store.log(b, "user", f"Role {n} made from {v['c']}", "settings")
    return {"go": f"settings/Roles?role={n}", "toast": "Role made. Now change its rights."}


def _role_change(b: Books, a: Access, name: str, key: str, v, ok, gone=False) -> dict:
    _only_partner(a)
    r = AcRole.objects.filter(firm_id=a.user.firm_id, name=key).first()
    if r is None:
        stop("A ready role stays as it is")
    used = list(AcMember.objects.filter(role=r.name, user__firm_id=a.user.firm_id))
    if gone:
        if used:
            stop(f"{len(used)} {'user has' if len(used) == 1 else 'users have'} this role. Give them another one first.")
        store.log(b, "user", f"Role {r.name} deleted", "settings", old={"rights": r.rights})
        r.delete()
        return {"go": "settings/Roles", "toast": "Deleted"}
    if v is None:
        return win("Rename role", "Rename role", [field("n", "Role Name", v=r.name, must=True), field("d", "Description", "area", r.note)])
    n = re.sub(r"\s+", " ", v.get("n") or "").strip()[:80]
    if not n or n != r.name and n.lower() in [x.lower() for x in roles_of(a.user.firm)]:
        stop("Enter a name that is not there yet", "n")
    for m in used:
        m.role = n
        m.save()
    store.log(b, "user", f"Role {r.name} is now {n}", "settings")
    r.name, r.note = n, (v.get("d") or "")[:300]
    r.save()
    return {"go": f"settings/Roles?role={n}", "toast": "Saved"}


# ------------------------------------------------ approvals

def _approvals(b: Books, a: Access, name: str, q) -> list[dict]:
    t, F = b.setting("approval") or {}, []
    for part, text in KIND.items():
        F.append({**field(part, f"Approval for {text}", "seg", (t.get(part) or options("approval")[1])), "opts": options("approval")})
    F += [field("limit", "Senior may approve up to Rs", "money", b.setting("approval_limit", 100000), must=True), field("mail1", "Mail to all approvers when something is submitted", "sw", bool(t.get("mail1", True))), field("mail2", "Mail to the person who entered it, when approved or rejected", "sw", bool(t.get("mail2", True))),
          field("after", "Payment, credit and refund only after approval", "show", text="Always")]
    rows = [{"key": str(n), "v": r} for n, r in enumerate(t.get("own") or [])]
    return [{"b": "fields", "rows": F, "wide": 1}, {"b": "grid", "key": "own", "t": "Conditions of Custom Approval", "add": 1, "rows": rows,
             "cols": [["For", "list", list(KIND.values())], ["Field", "list", ["Amount", "Party", "Account"]], ["Condition", "list", ["is more than", "is", "contains"]], ["Value", "text"], ["Approved by", "list", ["Senior", "Manager", "Partner"]]]},
            {"b": "note", "t": "Simple: what an article enters waits until somebody with the right approves it. Multi-Level: the entry goes from the article to the senior, then to the manager. Custom: only what meets one of the conditions waits. Nobody approves their own entry. The mails are made ready under Mails."}]


def _approvals_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    from .settings import keep
    _only_partner(a)
    out = {"mail1": bool(v.get("mail1")), "mail2": bool(v.get("mail2")), "own": []}
    for part, text in KIND.items():
        if v.get(part) not in options("approval"):
            stop(f"Choose the approval for {text}", part)
        out[part] = v[part]
    for r in v.get("own") or []:
        r = [str(x or "").strip() for x in r["v"]]
        if not any(r):
            continue
        if not all(r):
            stop("A condition needs all five fields")
        if r[1] == "Amount" and D(r[3]) <= 0:
            stop("Enter the amount of the condition")
        out["own"].append(r)
    for part, text in KIND.items():
        if out[part] == "Custom Approval" and not any(r[0] == text for r in out["own"]):
            stop(f"Custom Approval for {text} needs a condition")
    if D(v.get("limit")) < 0:
        stop("Enter the limit", "limit")
    waiting = Document.objects.filter(book=b.book, status="Pending Approval").count()
    keep(b, "Approvals changed", {**(b.setting("approval") or {}), "limit": b.setting("approval_limit", 100000)}, {**out, "limit": num(v["limit"])}, approval=out, approval_limit=num(v["limit"]))
    return {"toast": "Saved" + (f". {waiting} entries still wait for approval" if waiting else "")}


PAGES = {"Users": _users, "Roles": _roles, "Approvals": _approvals}
SAVES = {"Roles": _roles_save, "Approvals": _approvals_save}
TOP = {"Users": ["Invite User"], "Roles": ["New Role"]}
DOES = {"Invite User": _invite, "Edit user": _edit, "Link for the first login": _new_link, "Link for a new password": _new_link, "Mark as Inactive": _active, "Mark as Active": lambda *x: _active(*x, on=True), "Delete user": _never, "New Role": _role_new, "Rename role": _role_change, "Delete role": lambda *x: _role_change(*x, gone=True)}
__all__ = ["DOES", "PAGES", "SAVES", "TOP", "choose_password", "of_link"]
