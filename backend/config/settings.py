"""Réglages NYSAS. Tout ce qui varie d'un environnement à l'autre vient des variables
d'environnement (voir .env.example) ; APP_ENV vaut local, test, staging ou production."""

from datetime import timedelta
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

APP_ENV = env("APP_ENV", default="local")
DEBUG = env.bool("DEBUG", default=APP_ENV == "local")

if APP_ENV in ("local", "test"):
    SECRET_KEY = env("DJANGO_SECRET_KEY", default="dev-only-not-a-secret-0123456789abcdefghijklmnopqrstuvwxyz")
else:
    SECRET_KEY = env("DJANGO_SECRET_KEY")

ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
WEB_ORIGIN = env("WEB_ORIGIN", default="http://localhost:3000")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "common",
    "apps.accounts",
    "apps.organizations",
    "apps.agenda",
    "apps.missions",
    "apps.notifications",
    "apps.audit",
    "apps.assistant",
]

MIDDLEWARE = [
    "common.middleware.CorrelationIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = []

DATABASES = {"default": env.db("DATABASE_URL", default="postgres://nysas:nysas@localhost:5432/nysas")}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
if APP_ENV == "test":
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}

AUTH_USER_MODEL = "accounts.User"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LANGUAGE_CODE = "fr-be"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["common.authentication.JWTCookieAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["common.permissions.IsAuthenticatedWithMfa"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PAGINATION_CLASS": "common.pagination.CursorPagination",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "common.errors.exception_handler",
    "DATETIME_FORMAT": "iso-8601",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": False,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "NYSAS API",
    "DESCRIPTION": "Nyota Smart Assistance System, MVP (phase P1).",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": "/api/v1",
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {
        "RoleEnum": "apps.organizations.models.Role",
        "MissionStateEnum": "apps.missions.models.State",
        "AssignmentResponseEnum": "apps.missions.models.MissionAssignment.Response",
        "AssignmentAnswerEnum": "apps.missions.models.ASSIGNMENT_ANSWERS",
        "ParticipantResponseEnum": "apps.agenda.models.EventParticipant.Response",
        "ParticipantAnswerEnum": "apps.agenda.models.PARTICIPANT_ANSWERS",
    },
}

CORS_ALLOWED_ORIGINS = [WEB_ORIGIN]
CORS_ALLOW_CREDENTIALS = True
CORS_EXPOSE_HEADERS = ["X-Correlation-Id", "Retry-After"]
from corsheaders.defaults import default_headers  # noqa: E402

CORS_ALLOW_HEADERS = [*default_headers, "idempotency-key", "x-correlation-id", "x-csrf-token"]

if APP_ENV in ("staging", "production"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

# E-mail : l'adaptateur est le backend Django choisi par EMAIL_PROVIDER.
EMAIL_PROVIDER = env("EMAIL_PROVIDER", default="console")
EMAIL_BACKEND = {
    "console": "django.core.mail.backends.console.EmailBackend",
    "memory": "django.core.mail.backends.locmem.EmailBackend",
    "smtp": "django.core.mail.backends.smtp.EmailBackend",
}[EMAIL_PROVIDER if APP_ENV != "test" else "memory"]
DEFAULT_FROM_EMAIL = env("EMAIL_FROM", default="NYSAS <no-reply@nysas.local>")
if EMAIL_PROVIDER == "smtp":
    EMAIL_HOST = env("EMAIL_HOST")
    EMAIL_PORT = env.int("EMAIL_PORT", default=587)
    EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="apikey")
    EMAIL_HOST_PASSWORD = env("EMAIL_API_KEY")
    EMAIL_USE_TLS = True

# Celery
CELERY_BROKER_URL = REDIS_URL
CELERY_TASK_ALWAYS_EAGER = APP_ENV == "test"
CELERY_TIMEZONE = "UTC"
CELERY_TASK_ACKS_LATE = True
CELERY_BEAT_SCHEDULE = {
    "dispatch_outbox": {"task": "notifications.dispatch_outbox", "schedule": 5.0},
    "send_due_reminders": {"task": "agenda.send_due_reminders", "schedule": 60.0},
    "process_response_deadlines": {"task": "missions.process_response_deadlines", "schedule": 60.0},
    "flag_due_missions": {"task": "missions.flag_due_missions", "schedule": 900.0},
    "expire_actions": {"task": "assistant.expire_actions", "schedule": 60.0},
}

# Valeurs par défaut du chapitre 15, configurables.
NYSAS = {
    "INVITATION_VALIDITY_DAYS": env.int("INVITATION_VALIDITY_DAYS", default=7),
    "PASSWORD_RESET_VALIDITY_MINUTES": env.int("PASSWORD_RESET_VALIDITY_MINUTES", default=60),
    "DEFAULT_RESPONSE_DELAY_HOURS": env.int("DEFAULT_RESPONSE_DELAY_HOURS", default=72),
    "LOGIN_MAX_FAILURES": 5,
    "LOGIN_FAILURE_WINDOW_SECONDS": 15 * 60,
    "IDEMPOTENCY_RETENTION_HOURS": 24,
    "REMINDER_MAX_LATENESS_MINUTES": 120,
    "OUTBOX_BACKOFF_MINUTES": [1, 5, 15, 60, 240],
    "MFA_ENFORCED": env.bool("MFA_ENFORCED", default=True),
    "MFA_ISSUER": "NYSAS",
    # Assistant (chapitre 8 et défauts du chapitre 15)
    "ASSISTANT_ROLES": env.list("ASSISTANT_ROLES", default=["owner", "org_admin"]),
    "ASSISTANT_MESSAGES_PER_MINUTE": 20,
    "ASSISTANT_MAX_READ_CALLS": 5,
    "ASSISTANT_ACTION_VALIDITY_MINUTES": 15,
    "ASSISTANT_MONTHLY_REQUESTS_PER_TENANT": env.int("ASSISTANT_MONTHLY_REQUESTS_PER_TENANT", default=5000),
    "ASSISTANT_QUOTA_ALERT_RATIO": 0.8,
    "REMINDER_DAY_BEFORE_TIME": env("REMINDER_DAY_BEFORE_TIME", default="18:00"),
}

# Fournisseur LLM : chemin d'import d'une classe LLMProvider, ou vide (assistant indisponible, formulaires).
LLM_PROVIDER = env("LLM_PROVIDER", default="")
LLM_MODEL = env("LLM_MODEL", default="")
LLM_API_KEY = env("LLM_API_KEY", default="")
# Prix par million de jetons, pour le coût estimé (8.8).
LLM_INPUT_PRICE = env.float("LLM_INPUT_PRICE", default=0.0)
LLM_OUTPUT_PRICE = env.float("LLM_OUTPUT_PRICE", default=0.0)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "common.logging.JsonFormatter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
