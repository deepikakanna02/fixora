from celery import Celery
import os

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CELERY_ENABLED = os.getenv("CELERY_ENABLED", "true").lower() == "true"

# No result backend: results are written to the database by the pipeline,
# never read from Celery. With a Redis result backend configured, a publish
# while Redis was down spent ~110 s reconnecting before failing, so the
# POST /analyze-failure request hung for nearly two minutes.
celery_app = Celery(
    "devops_assistant",
    broker=REDIS_URL,
    include=["app.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_timeout=2,
    broker_transport_options={"max_retries": 1, "interval_start": 0, "interval_step": 0.5},
    task_routes={
        "app.tasks.analyze_failure_task": {"queue": "analysis"}
    },
)
