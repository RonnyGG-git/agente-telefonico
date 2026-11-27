import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _cargar_env(ruta):
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            clave, valor = linea.split("=", 1)
            os.environ.setdefault(clave.strip(), valor.strip())


_cargar_env(BASE_DIR / ".env")

DEBUG = os.environ.get("DEBUG", "True") == "True"
SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_urlsafe(50)
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

RENDER_HOST = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
if RENDER_HOST:
    ALLOWED_HOSTS.append(RENDER_HOST)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_HOST}")
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "cuentas",
    "restaurantes",
    "catalogo",
    "inventario",
    "recetas",
    "operativo",
    "domicilio",
    "agente_telefonico",
    "panel",
]

AUTH_USER_MODEL = "cuentas.Usuario"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "agente.sqlite3"}}

LANGUAGE_CODE = "es"
TIME_ZONE = "America/Bogota"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "panel:inicio"
LOGOUT_REDIRECT_URL = "login"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "{levelname} {asctime} {name} {message}", "style": "{"}},
    "handlers": {"consola": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "root": {"handlers": ["consola"], "level": "WARNING"},
    "loggers": {"agente_telefonico": {"handlers": ["consola"], "level": "INFO", "propagate": False}},
}

AGENTE_MAX_SILENCIOS = int(os.environ.get("AGENTE_MAX_SILENCIOS", "3"))
AGENTE_MAX_TURNOS = int(os.environ.get("AGENTE_MAX_TURNOS", "60"))
AGENTE_VALIDAR_STOCK = os.environ.get("AGENTE_VALIDAR_STOCK", "true").lower() == "true"
AGENTE_RETENCION_DIAS = int(os.environ.get("AGENTE_RETENCION_DIAS", "30"))
AGENTE_SESION_WHATSAPP_MIN = int(os.environ.get("AGENTE_SESION_WHATSAPP_MIN", "30"))
AGENTE_VOZ = os.environ.get("AGENTE_VOZ", "Polly.Mia")
AGENTE_IDIOMA_VOZ = os.environ.get("AGENTE_IDIOMA_VOZ", "es-MX")

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
AGENTE_IA_MODELO = os.environ.get("AGENTE_IA_MODELO", "claude-haiku-5-5")
AGENTE_IA_ESFUERZO = os.environ.get("AGENTE_IA_ESFUERZO", "low")
AGENTE_IA_TIMEOUT = float(os.environ.get("AGENTE_IA_TIMEOUT", "20"))

TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
TWILIO_WEBHOOK_BASE = os.environ.get("TWILIO_WEBHOOK_BASE", "").rstrip("/")
TWILIO_NUMERO = os.environ.get("TWILIO_NUMERO", "")
TWILIO_WHATSAPP = os.environ.get("TWILIO_WHATSAPP", "")
