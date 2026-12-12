"""Core Celery tasks (T010 foundation). Tasks stay thin and delegate to services."""

from celery import shared_task


@shared_task(name="core.ping")
def ping() -> str:
    return "pong"
