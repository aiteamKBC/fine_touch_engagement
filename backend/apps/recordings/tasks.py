"""Recording worker tasks (T026). Run only by a Linux worker with the cloud Redis broker."""

from celery import shared_task

from apps.recordings import services


@shared_task(name="recordings.fetch_recording", ignore_result=True)
def fetch_recording(recording_id: str) -> None:
    services.fetch_and_store(recording_id)


@shared_task(name="recordings.run_processing_job", ignore_result=True)
def run_processing_job(job_id: str) -> None:
    services.run_job(job_id)
