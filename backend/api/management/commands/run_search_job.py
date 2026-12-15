"""Supervise extraction so native-process failures cannot leave the UI polling."""
import os
import subprocess
import sys
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand
from api.models import SearchJob


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument('job_id', type=int)

    def handle(self, *args, **options):
        job = SearchJob.objects.get(pk=options['job_id'])
        job.status = 'processing'
        job.save(update_fields=['status', 'updated_at'])
        directory = Path(settings.BASE_DIR) / '.cache' / 'search-jobs'
        directory.mkdir(parents=True, exist_ok=True)
        log_path = directory / f'{job.pk}.log'
        env = os.environ.copy()
        env['LITE_WORKER_JOB_ID'] = str(job.pk)
        try:
            with log_path.open('w') as log:
                result = subprocess.run([sys.executable, str(Path(settings.BASE_DIR) / 'scripts' / 'arxiv_kmeans_sbert_umap.py')], env=env, cwd=Path(settings.BASE_DIR) / 'scripts', stdout=log, stderr=log, timeout=180)
            if result.returncode:
                raise RuntimeError(f'Paper processing stopped (exit {result.returncode}). See search job {job.pk} logs.')
            output = SearchJob.objects.filter(metadata__worker_job_id=str(job.pk), status='completed').first()
            job.status = 'completed'
            job.papers_matched = output.papers_matched if output else 0
            job.metadata = {**job.metadata, 'result_job_id': output.pk if output else None}
        except Exception as exc:
            job.status = 'failed'
            job.error_message = str(exc)
        job.save()
