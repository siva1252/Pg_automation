from celery import shared_task

from .services import ensure_records_for_month


@shared_task
def ensure_monthly_rent_records():
    return ensure_records_for_month()
