"""Django settings for the TPM equipment maintenance system."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, *, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ImproperlyConfigured(f"{name} must be a boolean value.")


DEBUG = env_bool("DEBUG")

SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "django-insecure-local-development-only-do-not-use-in-production"
    else:
        raise ImproperlyConfigured("Set SECRET_KEY in the environment outside local development.")

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        "ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]" if DEBUG else ""
    ).split(",")
    if host.strip()
]
if not DEBUG and not ALLOWED_HOSTS:
    raise ImproperlyConfigured("Set ALLOWED_HOSTS to the application host names.")

ASSET_PUBLIC_ORIGIN = os.environ.get("ASSET_PUBLIC_ORIGIN", "").strip().rstrip("/")
if ASSET_PUBLIC_ORIGIN:
    try:
        asset_public_origin_parts = urlsplit(ASSET_PUBLIC_ORIGIN)
        asset_public_origin_parts.port
    except ValueError as exc:
        raise ImproperlyConfigured("ASSET_PUBLIC_ORIGIN must be a valid HTTP(S) origin.") from exc
    if (
        asset_public_origin_parts.scheme not in {"http", "https"}
        or not asset_public_origin_parts.netloc
        or not asset_public_origin_parts.hostname
        or asset_public_origin_parts.username is not None
        or asset_public_origin_parts.password is not None
        or asset_public_origin_parts.path
        or asset_public_origin_parts.query
        or asset_public_origin_parts.fragment
    ):
        raise ImproperlyConfigured(
            "ASSET_PUBLIC_ORIGIN must contain only an HTTP(S) scheme and host, with an optional port."
        )
elif not DEBUG:
    raise ImproperlyConfigured("Set ASSET_PUBLIC_ORIGIN to the canonical factory web origin.")

TPM_ENVIRONMENT_ID = os.environ.get("TPM_ENVIRONMENT_ID", "").strip()

_database_defaults = {
    "DB_NAME": "tpm_dev",
    "DB_USER": "tpm_dev",
    "DB_PASSWORD": "",
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "5432",
}
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("DB_NAME", _database_defaults["DB_NAME"] if DEBUG else ""),
        "USER": os.environ.get("DB_USER", _database_defaults["DB_USER"] if DEBUG else ""),
        "PASSWORD": os.environ.get(
            "DB_PASSWORD", _database_defaults["DB_PASSWORD"] if DEBUG else ""
        ),
        "HOST": os.environ.get("DB_HOST", _database_defaults["DB_HOST"] if DEBUG else ""),
        "PORT": os.environ.get("DB_PORT", _database_defaults["DB_PORT"] if DEBUG else ""),
    }
}
if not DEBUG:
    missing_database_settings = [
        name
        for name in ("DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST", "DB_PORT")
        if not os.environ.get(name)
    ]
    if missing_database_settings:
        raise ImproperlyConfigured(
            "Set PostgreSQL environment variables: " + ", ".join(missing_database_settings)
        )

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.core.apps.CoreConfig",
    "apps.assets.apps.AssetsConfig",
    "apps.workorders.apps.WorkOrdersConfig",
    "apps.maintenance.apps.MaintenanceConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "Asia/Shanghai"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
