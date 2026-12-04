import os
from datetime import timedelta
from pathlib import Path

import dj_database_url
from corsheaders.defaults import default_headers

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def validate_production_security_settings(*, debug: bool, allowed_hosts: list[str], ssl_redirect: bool, hsts_seconds: int) -> None:
    """Fail closed when production is configured without baseline transport controls."""
    if debug:
        return
    if not allowed_hosts or "*" in allowed_hosts:
        raise RuntimeError("Production DJANGO_ALLOWED_HOSTS must contain explicit hostnames; wildcard/empty is unsafe.")
    if not ssl_redirect:
        raise RuntimeError("Production SECURE_SSL_REDIRECT must remain enabled.")
    if hsts_seconds <= 0:
        raise RuntimeError("Production SECURE_HSTS_SECONDS must be greater than zero.")


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "django-insecure-local-development-only-change-before-deploying")
DEBUG = env_bool("DJANGO_DEBUG", False)


def parse_allowed_hosts(raw_value: str | None, *, debug: bool) -> list[str]:
    """Use local defaults only in development; production must declare its hosts."""
    value = raw_value if raw_value is not None else ("localhost,127.0.0.1" if debug else "")
    return [host.strip() for host in value.split(",") if host.strip()]


# Production must declare its accepted hostnames explicitly. Do not infer a
# hostname from the hosting provider or silently trust a project-specific
# fallback: an absent value must fail the validation below.
ALLOWED_HOSTS = parse_allowed_hosts(os.getenv("DJANGO_ALLOWED_HOSTS"), debug=DEBUG)

if not DEBUG and SECRET_KEY == "django-insecure-local-development-only-change-before-deploying":
    raise RuntimeError("DJANGO_SECRET_KEY must be set to a strong secret in production.")

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "rest_framework", "rest_framework_simplejwt.token_blacklist", "corsheaders", "api", "commerce", "tenancy",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware", "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware", "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware", "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "config.security_middleware.SecurityHeadersMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [], "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request", "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if not DEBUG and not DATABASE_URL:
    raise RuntimeError("Production DATABASE_URL is required; SQLite fallback is disabled.")

try:
    DATABASES = {"default": dj_database_url.config(
        default=DATABASE_URL or f"sqlite:///{(BASE_DIR / 'db.sqlite3').as_posix()}",
        conn_max_age=600, conn_health_checks=True,
    )}
except Exception as exc:
    if not DEBUG:
        raise RuntimeError("Production DATABASE_URL must be a valid PostgreSQL connection URL.") from exc
    raise

if not DEBUG and DATABASES["default"].get("ENGINE") != "django.db.backends.postgresql":
    raise RuntimeError("Production DATABASE_URL must use PostgreSQL; SQLite and other database engines are forbidden.")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
PRIVATE_MEDIA_ROOT = Path(os.getenv("PRIVATE_MEDIA_ROOT", str(BASE_DIR / "private_media"))).resolve()
if PRIVATE_MEDIA_ROOT == STATIC_ROOT or PRIVATE_MEDIA_ROOT in STATIC_ROOT.parents or STATIC_ROOT in PRIVATE_MEDIA_ROOT.parents:
    raise RuntimeError("PRIVATE_MEDIA_ROOT must be isolated from STATIC_ROOT.")
CLAMDSCAN_BINARY = os.getenv("CLAMDSCAN_BINARY", "clamdscan")
CLAMAV_SCAN_TIMEOUT_SECONDS = int(os.getenv("CLAMAV_SCAN_TIMEOUT_SECONDS", "60"))
# Production can start without object storage; private digital-asset operations remain
# explicitly unavailable until a durable S3-compatible bucket is configured.
PRIVATE_ASSET_STORAGE_BACKEND = os.getenv(
    "PRIVATE_ASSET_STORAGE_BACKEND", "filesystem" if DEBUG else "disabled"
).strip().lower()
PRIVATE_ASSET_STORAGE_BUCKET = os.getenv("PRIVATE_ASSET_STORAGE_BUCKET", "").strip()
PRIVATE_ASSET_STORAGE_REGION = os.getenv("PRIVATE_ASSET_STORAGE_REGION", "").strip()
PRIVATE_ASSET_STORAGE_ENDPOINT_URL = os.getenv("PRIVATE_ASSET_STORAGE_ENDPOINT_URL", "").strip()
PRIVATE_ASSET_STORAGE_PATH_STYLE = env_bool("PRIVATE_ASSET_STORAGE_PATH_STYLE", False)
PRIVATE_ASSET_STORAGE_SERVER_SIDE_ENCRYPTION = env_bool("PRIVATE_ASSET_STORAGE_SERVER_SIDE_ENCRYPTION", True)
if PRIVATE_ASSET_STORAGE_BACKEND not in {"filesystem", "s3", "disabled"}:
    raise RuntimeError("PRIVATE_ASSET_STORAGE_BACKEND must be filesystem, s3, or disabled.")
if not DEBUG and PRIVATE_ASSET_STORAGE_BACKEND == "filesystem":
    raise RuntimeError(
        "Production cannot use ephemeral filesystem storage for private digital assets; "
        "use s3 or disabled."
    )
PRIVATE_ASSET_STORAGE_ENABLED = PRIVATE_ASSET_STORAGE_BACKEND != "disabled"
if PRIVATE_ASSET_STORAGE_BACKEND == "s3" and not PRIVATE_ASSET_STORAGE_BUCKET:
    raise RuntimeError("PRIVATE_ASSET_STORAGE_BUCKET is required for S3 asset storage.")
if not DEBUG and PRIVATE_ASSET_STORAGE_BACKEND == "s3":
    if not PRIVATE_ASSET_STORAGE_REGION and not PRIVATE_ASSET_STORAGE_ENDPOINT_URL:
        raise RuntimeError("PRIVATE_ASSET_STORAGE_REGION is required for AWS S3.")
    if PRIVATE_ASSET_STORAGE_ENDPOINT_URL and not PRIVATE_ASSET_STORAGE_ENDPOINT_URL.startswith("https://"):
        raise RuntimeError("Production S3-compatible storage endpoints must use HTTPS.")

HESABPAY_ENVIRONMENT = os.getenv("HESABPAY_ENVIRONMENT", "sandbox").strip().lower()
HESABPAY_LIVE_PAYMENTS_ENABLED = env_bool("HESABPAY_LIVE_PAYMENTS_ENABLED", False)
if HESABPAY_ENVIRONMENT not in {"sandbox", "production"}:
    raise RuntimeError("HESABPAY_ENVIRONMENT must be sandbox or production.")
HESABPAY_API_URL = "https://api-sandbox.hesab.com" if HESABPAY_ENVIRONMENT == "sandbox" else "https://api.hesab.com"
HESABPAY_API_KEY = os.getenv("HESABPAY_API_KEY", "")
HESABPAY_REFUNDS_ENABLED = env_bool("HESABPAY_REFUNDS_ENABLED", False)
HESABPAY_SUCCESS_TRANSACTION_STATUS = os.getenv("HESABPAY_SUCCESS_TRANSACTION_STATUS", "").strip()
HESABPAY_RECEIVED_AMOUNT_MATCH_MODE = os.getenv("HESABPAY_RECEIVED_AMOUNT_MATCH_MODE", "").strip()
HESABPAY_MERCHANT_ACCOUNT_NUMBER = os.getenv("HESABPAY_MERCHANT_ACCOUNT_NUMBER", "").strip()
HESABPAY_VERIFIED_DOMAIN = os.getenv("HESABPAY_VERIFIED_DOMAIN", "").strip().lower()
HESABPAY_TIMEOUT_SECONDS = 10
TREVYQO_PLATFORM_FEE_BPS = int(os.getenv("TREVYQO_PLATFORM_FEE_BPS", "0"))
if not 0 <= TREVYQO_PLATFORM_FEE_BPS <= 10000:
    raise RuntimeError("TREVYQO_PLATFORM_FEE_BPS must be between 0 and 10000.")
HESABPAY_SUCCESS_URL = os.getenv("HESABPAY_SUCCESS_URL", "")
HESABPAY_FAILURE_URL = os.getenv("HESABPAY_FAILURE_URL", "")
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
# Keep django-cors-headers' secure defaults and explicitly permit the
# application-level idempotency key used by order, payment, and refund writes.
CORS_ALLOW_HEADERS = (*default_headers, "idempotency-key")
CORS_ALLOWED_ORIGINS = [
    origin.strip() for origin in os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:5173").split(",") if origin.strip()
]
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticatedOrReadOnly"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 12,
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.AnonRateThrottle", "rest_framework.throttling.UserRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"anon": "120/hour", "user": "1200/hour", "payment_checkout": "10/hour", "payment_webhook": "300/hour"},
}
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=10), "REFRESH_TOKEN_LIFETIME": timedelta(days=1),
    "ROTATE_REFRESH_TOKENS": True, "BLACKLIST_AFTER_ROTATION": True, "AUTH_HEADER_TYPES": ("Bearer",),
}
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = env_bool("SECURE_HSTS_PRELOAD", False)
    validate_production_security_settings(debug=DEBUG, allowed_hosts=ALLOWED_HOSTS, ssl_redirect=SECURE_SSL_REDIRECT, hsts_seconds=SECURE_HSTS_SECONDS)
