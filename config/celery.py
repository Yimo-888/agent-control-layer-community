"""Celery app. Its settings are the Django settings that start with CELERY_."""

import os

import z4j_celery  # noqa: F401  (importing it makes each worker start the z4j agent)
from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("config")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
