"""
CA Mitra settings.

Environment comes from backend/.env (see .env.example). Money is Decimal everywhere; the database is PostgreSQL
(numeric columns). Nothing tax-related is configured here: rates and limits live in the taxrules tables.
"""
import os
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from dotenv import load_dotenv

from config.dburl import database_url

BASE_DIR = Path(__file__).resolve().parent.parent
# utf-8-sig: Windows editors often save .env with a byte-order mark.
load_dotenv(BASE_DIR / ".env", encoding="utf-8-sig")


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"Missing environment variable {name} (see backend/.env.example)")
    return value


SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = [h for h in env("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if h]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",  # sheet_node.status_visibility is an array column
    "rest_framework",
    "rest_framework.authtoken",
    "apps.core",
    "apps.taxrules",
    "apps.computation",
    "apps.salary",
    "apps.documents",
    "apps.imports",
    "apps.portal",
    "apps.filing",
    "apps.practice",
    "apps.gst",
    "apps.tds",
    "apps.sheet",
    "apps.accounting",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.middleware.CurrentUserMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "camitra"),
        "USER": env("POSTGRES_USER", "camitra"),
        "PASSWORD": env("POSTGRES_PASSWORD", ""),
        "HOST": env("POSTGRES_HOST", "127.0.0.1"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 0,
        "TEST": {"NAME": env("POSTGRES_TEST_DB", "") or None},  # lets parts of the suite run side by side
        "ATOMIC_REQUESTS": True,
    }
}
if env("DATABASE_URL", ""):  # postgresql://user:password@host/name, the one line a hosting company gives
    _url = urlsplit(database_url(env("DATABASE_URL")))
    if not _url.netloc:
        raise RuntimeError("DATABASE_URL is not the address of a PostgreSQL database: it begins with postgresql://")
    DATABASES["default"] |= {"NAME": unquote(_url.path[1:]), "USER": unquote(_url.username or ""), "PASSWORD": unquote(_url.password or ""),
                             "HOST": _url.hostname or "", "PORT": str(_url.port or 5432), "OPTIONS": dict(parse_qsl(_url.query))}

AUTH_USER_MODEL = "core.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
MEDIA_URL = "media/"
MEDIA_ROOT = Path(env("CAMITRA_MEDIA_ROOT", str(BASE_DIR / "media")))
DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024

# Portal logins of clients: the key that locks them (manage.py credential_key), and the class that talks to the portal
CAMITRA_CREDENTIAL_KEY = env("CAMITRA_CREDENTIAL_KEY", "")
CAMITRA_PORTAL_CONNECTOR = env("CAMITRA_PORTAL_CONNECTOR", "")
# The number the department gives a software maker (SW and 8 digits). Every e-return carries it; without it none is made
CAMITRA_SOFTWARE_ID = env("CAMITRA_SOFTWARE_ID", "")

# GST: the GST Suvidha Provider (apps/gst/adapters/gsp.py). Without these four nothing is sent to or fetched from the GST portal
CAMITRA_GSP_URL = env("CAMITRA_GSP_URL", "")
CAMITRA_GSP_CLIENT_ID = env("CAMITRA_GSP_CLIENT_ID", "")
CAMITRA_GSP_CLIENT_SECRET = env("CAMITRA_GSP_CLIENT_SECRET", "")
CAMITRA_GSP_PUBLIC_KEY = env("CAMITRA_GSP_PUBLIC_KEY", "")
CAMITRA_GSP_ADAPTER = env("CAMITRA_GSP_ADAPTER", "apps.gst.adapters.gsp.Gsp")
CAMITRA_GSP_TEST = False  # the tests talk to a stand-in on this computer without https
CAMITRA_GST_DIRECT_CLIENT = env("CAMITRA_GST_DIRECT_CLIENT", "")

# TDS: a licensed PAN verification service (apps/tds/pan_check.py). Without the first two no PAN is ever sent anywhere
CAMITRA_PAN_CHECK_URL = env("CAMITRA_PAN_CHECK_URL", "")
CAMITRA_PAN_CHECK_KEY = env("CAMITRA_PAN_CHECK_KEY", "")
CAMITRA_PAN_CHECK_NAME = env("CAMITRA_PAN_CHECK_NAME", "")
# TDS: the department's checking utility for return files (apps/tds/making/fvu.py). A folder with one folder for each version (v1.2, v9.5) as Protean
# hands them out, and the java program. Without them a file is made here and checked by the user on their own computer
CAMITRA_FVU_DIR = env("CAMITRA_FVU_DIR", "")
CAMITRA_JAVA = env("CAMITRA_JAVA", "java")
CAMITRA_FVU_SECONDS = int(env("CAMITRA_FVU_SECONDS", "150"))

# Alerts by e-mail: nothing is sent until the sender and the mail server are set
CAMITRA_ALERT_FROM = env("CAMITRA_ALERT_FROM", "")
MAILERS = {"default": {"BACKEND": "django.core.mail.backends.smtp.EmailBackend", "OPTIONS": {
    "host": env("CAMITRA_MAIL_HOST", "localhost"), "port": int(env("CAMITRA_MAIL_PORT", "587")), "username": env("CAMITRA_MAIL_USER", ""), "password": env("CAMITRA_MAIL_PASSWORD", ""),
    "use_tls": env("CAMITRA_MAIL_TLS", "1") == "1", "timeout": 20}}}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.core.auth.AuditedTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["apps.core.permissions.OfTheFirm"],
    "COERCE_DECIMAL_TO_STRING": True,
    "EXCEPTION_HANDLER": "apps.core.exceptions.exception_handler",
}

# On a public address (the Dockerfile sets CAMITRA_PUBLIC): https only, this server also hands out the built page, a name can be
# tried only so often at the login, and uploads go into the database, because the disk of such a server is emptied at every restart.
CAMITRA_PUBLIC = env("CAMITRA_PUBLIC", "0") == "1"
CAMITRA_PAGE = Path(env("CAMITRA_PAGE", str(BASE_DIR.parent / "frontend" / "dist"))) if CAMITRA_PUBLIC else None
if CAMITRA_PUBLIC:
    ALLOWED_HOSTS += [h for h in [env("RENDER_EXTERNAL_HOSTNAME", "")] if h]
    AUTHENTICATION_BACKENDS = ["apps.core.auth.GuessLimit", "django.contrib.auth.backends.ModelBackend"]
    DATABASES["default"] |= {"CONN_MAX_AGE": 300, "CONN_HEALTH_CHECKS": True}
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
    STATIC_ROOT = BASE_DIR / "static_files"
    WHITENOISE_ROOT = CAMITRA_PAGE
    WHITENOISE_IMMUTABLE_FILE_TEST = r"^/assets/"  # Vite puts a fingerprint into these names
    STORAGES = {"default": {"BACKEND": "apps.core.storage.DatabaseStorage"},
                "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"}}
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")  # the hosting company ends https in front of this server
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 30 * 24 * 3600

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}
