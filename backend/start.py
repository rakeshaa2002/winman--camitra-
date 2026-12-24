"""
What the server does at every start (the last line of the Dockerfile).

An empty database gets the finished tables that were made while the image was built (first.sql.gz), and then the first login. When
the code is a new version, tables and rules are brought up to date. The version is noted in the database, so every other start only
reads that note, and a site that fell asleep is back quickly.
"""
import gzip
import os
import subprocess
import sys
import time
from pathlib import Path

import psycopg

from config.dburl import database_url

HERE = Path(__file__).resolve().parent
FIRST = HERE / "first.sql.gz"


def say(what):
    print(f"start: {what}", flush=True)


def manage(*command):
    say(" ".join(command))
    subprocess.run([sys.executable, "manage.py", *command], cwd=HERE, check=True)


def connect(url):
    """A database that is made together with this server may need a few minutes longer."""
    for tries_left in range(36, -1, -1):
        try:
            return psycopg.connect(url, autocommit=True, connect_timeout=10)
        except psycopg.OperationalError as e:
            if not tries_left:
                raise
            say(f"the database does not answer yet: {(str(e).strip().splitlines() or ['no reason given'])[-1][:300]}")
            time.sleep(5)


def prepare(url, version):
    note = f"COMMENT ON TABLE django_migrations IS '{version}'"
    with connect(url) as db:
        def one(sql):
            return db.execute(sql).fetchone()[0]
        db.execute("SELECT pg_advisory_lock(8230)")  # two servers that start together take turns
        if not one("SELECT to_regclass('public.django_migrations') IS NOT NULL"):
            say("an empty database: loading the tables and rules")
            with psycopg.connect(url) as new:  # its own connection, because the file changes the settings of the one it runs on
                new.execute(gzip.decompress(FIRST.read_bytes()).decode())
            db.execute(note)
        if one("SELECT obj_description('public.django_migrations'::regclass)") != version:
            manage("migrate", "--noinput")
            manage("seed")
            db.execute(note)
        if not one("SELECT EXISTS (SELECT 1 FROM core_user)"):
            manage("first_login")


def missing_settings(env) -> str:
    """What is missing, and what to do about it, for the log of the service. The address itself is never printed: it holds a password."""
    paste = "Copy the address from the page of the database (Neon: Connect) and paste it as DATABASE_URL on the Environment page of this service."
    if not env.get("DJANGO_SECRET_KEY"):  # made by hand
        missing = " and ".join(k for k in ("DATABASE_URL", "DJANGO_SECRET_KEY") if not env.get(k))
        return (f"cannot start: {missing} not set. On Render, do not make this service by hand (New > Web Service): delete it and open "
                "https://render.com/deploy?repo=https://github.com/rakeshaa2002/winman--camitra- , which makes the site with its settings and asks for the database.")
    if not env.get("DATABASE_URL"):
        return f"cannot start: DATABASE_URL not set. {paste}"
    if not database_url(env["DATABASE_URL"]):
        return f"cannot start: DATABASE_URL does not hold an address that begins with postgresql:// . {paste}"
    return ""


if __name__ == "__main__":
    if missing_settings(os.environ):
        say(missing_settings(os.environ))
        sys.exit(1)
    prepare(database_url(os.environ["DATABASE_URL"]), (HERE / "VERSION").read_text().strip())
    say("ready")
    os.execvp("gunicorn", ["gunicorn", "config.wsgi", "--bind", f"0.0.0.0:{os.environ.get('PORT', '10000')}", "--threads", "8",
                           "--timeout", "120", "--worker-tmp-dir", "/dev/shm", "--no-control-socket"])
