"""The address of the database, as it is pasted from the page of a hosting company. Used by settings.py and start.py."""
import re
from urllib.parse import urlsplit


def database_url(pasted: str) -> str:
    """The postgresql:// address in what was pasted ("" when there is none): without quotes, or the command psql before it.

    Neon shows the address of its pooler (…-pooler.….neon.tech), which gives every transaction another session. Loading the tables and
    the lock at the start need one session, so the direct address is used: the same name without -pooler.
    """
    found = re.search(r"postgres(?:ql)?://[^\s'\"]+", pasted or "")
    if not found:
        return ""
    url = urlsplit(found[0])
    login, at, host = url.netloc.rpartition("@")
    if (url.hostname or "").endswith(".neon.tech"):
        host = host.replace("-pooler.", ".", 1)
    return url._replace(netloc=login + at + host).geturl()
