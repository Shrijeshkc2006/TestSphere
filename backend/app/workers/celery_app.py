"""Celery application factory."""
from celery import Celery
from app.config import settings

celery_app = Celery(
    "testsphere",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=["app.workers.tasks"],
)

_base_timeout = max(30, settings.TEST_TIMEOUT_SECONDS)
_max_suite_timeout = max(_base_timeout, 600)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,  # one task per worker — prevents resource exhaustion
    task_soft_time_limit=_max_suite_timeout + 60,
    task_time_limit=_max_suite_timeout + 120,
    result_expires=3600,
)
