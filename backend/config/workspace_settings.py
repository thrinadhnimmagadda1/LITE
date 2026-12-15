"""Deployment settings for the private workspace API; no legacy global data API."""
import os
from .settings import *

DEBUG = False
SECRET_KEY = os.environ['SECRET_KEY']
ALLOWED_HOSTS = [host.strip() for host in os.environ['ALLOWED_HOSTS'].split(',') if host.strip()]
os.environ['LITE_ENABLE_LEGACY_API'] = '0'
MIDDLEWARE = [item for item in MIDDLEWARE if item != 'api.middleware.DisableCSRF']
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOWED_ORIGINS = [origin.strip() for origin in os.getenv('CORS_ALLOWED_ORIGINS', '').split(',') if origin.strip()]
CSRF_TRUSTED_ORIGINS = CORS_ALLOWED_ORIGINS
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SECURE_SSL_REDIRECT = os.getenv('LITE_HTTPS', '1') == '1'
SECURE_HSTS_SECONDS = 31536000 if SECURE_SSL_REDIRECT else 0
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.redis.RedisCache',
                       'LOCATION': os.getenv('LITE_REDIS_URL', 'redis://redis:6379/2'),
                       'KEY_PREFIX': 'lite-api'}}
REST_FRAMEWORK = {**REST_FRAMEWORK,
                  'DEFAULT_AUTHENTICATION_CLASSES': [],
                  'DEFAULT_THROTTLE_RATES': {'anon': '120/min', 'user': '120/min'}}
LOGGING = {'version': 1, 'disable_existing_loggers': False,
           'handlers': {'console': {'class': 'logging.StreamHandler'}},
           'root': {'handlers': ['console'], 'level': 'INFO'}}
