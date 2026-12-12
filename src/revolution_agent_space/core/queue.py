from celery import Celery
from .config import settings

celery = Celery("revolution_agent_space", broker=settings.redis_url, backend=settings.redis_url)
celery.conf.update(task_track_started=True, task_serializer="json", result_serializer="json",
                   accept_content=["json"], worker_prefetch_multiplier=1, task_acks_late=True)


@celery.task(name="agent.execute", bind=True)
def execute_agent(self, user_id: str, agent_id: str, run_id: str) -> None:
    # Imported inside task to avoid a circular import during worker startup.
    from revolution_agent_space.services.execution_service import execute
    execute(user_id, agent_id, run_id)
