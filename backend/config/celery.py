import os
from pathlib import Path
from dotenv import load_dotenv
from celery import Celery

load_dotenv(Path(__file__).resolve().parent.parent / '.env', override=False)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
app = Celery('lite', broker=os.getenv('CELERY_BROKER_URL', 'redis://127.0.0.1:6379/3'),
             include=['api.workspace_tasks'])
app.conf.update(
    task_serializer='json', accept_content=['json'], result_serializer='json',
    task_ignore_result=True, worker_prefetch_multiplier=1, task_acks_late=True,
    task_reject_on_worker_lost=True, task_soft_time_limit=540, task_time_limit=570,
    task_default_queue=os.getenv('LITE_TASK_QUEUE', 'lite-search'),
    broker_connection_retry_on_startup=True,
    broker_transport_options={'visibility_timeout': 900, 'region': os.getenv('AWS_REGION', 'us-east-1')},
)
