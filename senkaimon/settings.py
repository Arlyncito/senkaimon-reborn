import os
import secrets
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse


def _load_dotenv(env_path: Path):
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


BASE_DIR = Path(__file__).resolve().parent.parent
_load_dotenv(BASE_DIR / ".env")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or (
    secrets.token_urlsafe(50) if DEBUG else ""
)
if not SECRET_KEY:
    raise RuntimeError("Define DJANGO_SECRET_KEY antes de ejecutar con DEBUG desactivado.")
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "store",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "senkaimon.middleware.SecurityPerimeterMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "senkaimon.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "store.context_processors.customer_context",
            ],
        },
    },
]
WSGI_APPLICATION = "senkaimon.wsgi.application"

def build_database_config(base_dir: Path, env=None):
    source = os.environ if env is None else env
    database_url = (source.get("DATABASE_URL") or "").strip()
    engine = (source.get("DB_ENGINE") or "").strip().lower()
    conn_max_age = int(source.get("DB_CONN_MAX_AGE", "60") or 60)
    connect_timeout = int(source.get("DB_CONNECT_TIMEOUT", "5") or 5)

    if database_url:
        parsed = urlparse(database_url)
        if parsed.scheme in ("postgres", "postgresql"):
            db_name = parsed.path.lstrip("/")
            if not db_name:
                raise RuntimeError("DATABASE_URL debe incluir el nombre de la base de datos.")
            options = {"connect_timeout": connect_timeout}
            query_params = parse_qs(parsed.query)
            sslmode = (query_params.get("sslmode") or [source.get("DB_SSLMODE", "")])[0].strip()
            if sslmode:
                options["sslmode"] = sslmode
            return {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": unquote(db_name),
                "USER": unquote(parsed.username or ""),
                "PASSWORD": unquote(parsed.password or ""),
                "HOST": parsed.hostname or "127.0.0.1",
                "PORT": str(parsed.port or 5432),
                "CONN_MAX_AGE": conn_max_age,
                "CONN_HEALTH_CHECKS": True,
                "OPTIONS": options,
            }
        if parsed.scheme == "sqlite":
            raw_path = unquote(parsed.path or "")
            if os.name == "nt" and len(raw_path) > 2 and raw_path[0] == "/" and raw_path[2] == ":":
                raw_path = raw_path[1:]
            sqlite_path = raw_path or str(base_dir / "db.sqlite3")
            return {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": sqlite_path,
                "OPTIONS": {"timeout": 20},
            }
        raise RuntimeError(f"Esquema de DATABASE_URL no soportado: {parsed.scheme}")

    if engine in ("postgresql", "postgres", "django.db.backends.postgresql"):
        db_name = (source.get("DB_NAME") or "").strip()
        db_user = (source.get("DB_USER") or "").strip()
        if not db_name or not db_user:
            raise RuntimeError(
                "Define DB_NAME y DB_USER cuando DB_ENGINE=postgresql."
            )
        options = {"connect_timeout": connect_timeout}
        sslmode = (source.get("DB_SSLMODE") or "").strip()
        if sslmode:
            options["sslmode"] = sslmode
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": db_name,
            "USER": db_user,
            "PASSWORD": source.get("DB_PASSWORD") or "",
            "HOST": (source.get("DB_HOST") or "127.0.0.1").strip(),
            "PORT": (source.get("DB_PORT") or "5432").strip(),
            "CONN_MAX_AGE": conn_max_age,
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": options,
        }

    if engine and engine not in ("sqlite", "sqlite3", "django.db.backends.sqlite3"):
        raise RuntimeError(f"Motor de base de datos no soportado: {engine}")

    return {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": base_dir / "db.sqlite3",
        "OPTIONS": {"timeout": 20},
    }


DATABASES = {
    "default": build_database_config(BASE_DIR),
}


def build_cache_config(default_db, env=None):
    source = os.environ if env is None else env
    redis_url = (source.get("REDIS_URL") or "").strip()
    backend = (source.get("CACHE_BACKEND") or "auto").strip().lower()

    if redis_url or backend == "redis":
        if not redis_url:
            raise RuntimeError("Define REDIS_URL cuando CACHE_BACKEND=redis.")
        return {
            "default": {
                "BACKEND": "django.core.cache.backends.redis.RedisCache",
                "LOCATION": redis_url,
                "TIMEOUT": 300,
            }
        }

    if backend == "locmem":
        return {
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": "senkaimon-local",
            }
        }

    if backend == "database" or (
        backend == "auto"
        and default_db.get("ENGINE") == "django.db.backends.postgresql"
    ):
        return {
            "default": {
                "BACKEND": "django.core.cache.backends.db.DatabaseCache",
                "LOCATION": "senkaimon_cache",
                "TIMEOUT": 300,
                "OPTIONS": {"MAX_ENTRIES": 10000, "CULL_FREQUENCY": 4},
            }
        }

    if backend not in ("auto", "database", "locmem", "redis"):
        raise RuntimeError(f"CACHE_BACKEND no soportado: {backend}")

    return {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "senkaimon-local",
        }
    }


CACHES = build_cache_config(DATABASES["default"])

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "es"
TIME_ZONE = "America/Caracas"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
if os.environ.get("DJANGO_BEHIND_PROXY") == "1":
    USE_X_FORWARDED_HOST = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
LOGIN_URL = "admin:login"
LOGIN_REDIRECT_URL = "store_admin:dashboard"
LOGOUT_REDIRECT_URL = "store:home"
SESSION_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = not DEBUG
# JS SPA/storefront helpers read csrftoken cookie cleanly to set X-CSRFToken
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_SSL_REDIRECT = os.environ.get("DJANGO_SECURE_SSL_REDIRECT", "0" if DEBUG else "1") == "1"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
if not DEBUG:
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_SECURE_HSTS_SECONDS", "31536000") or 31536000)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = os.environ.get("DJANGO_HSTS_INCLUDE_SUBDOMAINS", "0") == "1"
    SECURE_HSTS_PRELOAD = os.environ.get("DJANGO_HSTS_PRELOAD", "0") == "1"
X_FRAME_OPTIONS = "DENY"
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
        },
    },
    "loggers": {
        "django.security": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
