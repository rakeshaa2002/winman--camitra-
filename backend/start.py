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
        except psycopg.OperationalError:
            if not tries_left:
                raise
            say("the database does not answer yet")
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
    """A service that was made by hand has no database and no settings. Its log should say so, and what to do."""
    missing = [k for k in ("DATABASE_URL", "DJANGO_SECRET_KEY") if not env.get(k)]
    return missing and (f"cannot start: {' and '.join(missing)} not set. On Render, do not make this service by hand (New > Web Service): delete it and open "
                        "https://render.com/deploy?repo=https://github.com/rakeshaa2002/winman--camitra- , which makes the site, its database and its settings together.")


if __name__ == "__main__":
    if missing_settings(os.environ):
        say(missing_settings(os.environ))
        sys.exit(1)
    prepare(os.environ["DATABASE_URL"], (HERE / "VERSION").read_text().strip())
    say("ready")
    os.execvp("gunicorn", ["gunicorn", "config.wsgi", "--bind", f"0.0.0.0:{os.environ.get('PORT', '10000')}", "--threads", "8",
                           "--timeout", "120", "--worker-tmp-dir", "/dev/shm", "--no-control-socket"])
