"""Apply document retention policies. Run daily (Windows Task Scheduler, cron, or a Celery beat job):

    python -m scripts.retention
"""
from app.db import SessionLocal
from app.services.data_controls import purge_expired

if __name__ == "__main__":
    db = SessionLocal()
    try:
        print(purge_expired(db))
    finally:
        db.close()
