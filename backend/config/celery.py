"""Celery application (T010 foundation; cloud-first rev. 2026-12-12).

Workers run only on Linux cloud infrastructure (Celery does not support Windows). The broker
is the cloud Redis from FTEC_REDIS_URL. When it is not configured, publishing a task or
starting a worker fails explicitly: Celery's built-in default (AMQP on localhost) is never used.
Tests execute tasks eagerly and need no worker.
"""

from celery import Celery, Task, signals
from django.core.exceptions import ImproperlyConfigured

from config.env import load_dotenv

load_dotenv()  # DJANGO_SETTINGS_MODULE must be set explicitly (environment or .env)

BROKER_MISSING = (
    "No Celery broker is configured (FTEC_REDIS_URL). Background tasks are disabled until "
    "cloud Redis is provisioned (T010); there is no local fallback."
)


class GuardedTask(Task):
    def apply_async(self, *args, **kwargs):
        if not self.app.conf.task_always_eager and not self.app.conf.broker_url:
            raise ImproperlyConfigured(BROKER_MISSING)
        return super().apply_async(*args, **kwargs)


app = Celery("finetouch_ec", task_cls=GuardedTask)
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@signals.celeryd_init.connect
@signals.beat_init.connect
def _refuse_without_broker(**kwargs):
    if not app.conf.broker_url:
        raise ImproperlyConfigured(BROKER_MISSING)
