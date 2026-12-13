"""Background job dispatch. With USE_CELERY=true jobs go to Redis/Celery workers;
otherwise they run on a small in-process thread pool (local dev and tests)."""
from concurrent.futures import ThreadPoolExecutor

from app.config import get_settings

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="vy-job")
celery_app = None

if get_settings().use_celery:
    from celery import Celery

    celery_app = Celery("vyaparai", broker=get_settings().redis_url, backend=None)
    celery_app.conf.update(task_acks_late=True, worker_prefetch_multiplier=1, task_serializer="json")

    @celery_app.task(name="process_invoice", autoretry_for=(ConnectionError,), retry_backoff=True, max_retries=3)
    def process_invoice_task(invoice_id: str):
        from app.services.pipeline import process_invoice

        process_invoice(invoice_id)


SYNC_FOR_TESTS = False


def enqueue_invoice(invoice_id: str) -> None:
    from app.services.pipeline import process_invoice

    if SYNC_FOR_TESTS:
        process_invoice(invoice_id)
    elif celery_app is not None:
        celery_app.send_task("process_invoice", args=[invoice_id])
    else:
        _pool.submit(process_invoice, invoice_id)
