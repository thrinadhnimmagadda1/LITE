from django.core.management.base import BaseCommand

from api.models import Paper
from api.retrieval import build_abstract_index


class Command(BaseCommand):
    help = "Build persistent abstract embeddings for corpus-level hybrid retrieval."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=0)
        parser.add_argument("--batch-size", type=int, default=64)

    def handle(self, *args, **options):
        queryset = Paper.objects.all().order_by("pk")
        if options["limit"] > 0:
            paper_ids = list(queryset.values_list("pk", flat=True)[:options["limit"]])
            queryset = Paper.objects.filter(pk__in=paper_ids)
        indexed = build_abstract_index(queryset=queryset, batch_size=options["batch_size"])
        self.stdout.write(self.style.SUCCESS(f"Indexed {indexed} papers."))
