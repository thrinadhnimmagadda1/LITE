from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from .retrieval import bm25_scores, minmax_normalize, tokenize
from .models import Paper, PaperDocument, PaperChunk
from .search_query import normalize_terms, keyword_query, matches_keywords


class MultiKeywordTests(TestCase):
    def test_normalizes_and_deduplicates_phrases(self):
        self.assertEqual(normalize_terms([' LLM ', 'llm', 'retrieval   augmented generation', '']), ['llm', 'retrieval augmented generation'])

    def test_all_keywords_can_match_different_fields(self):
        self.assertTrue(matches_keywords('LLMs for science', 'A study of hallucination reduction.', ['llm', 'hallucination']))
        self.assertFalse(matches_keywords('LLM inference', 'Faster decoding.', ['llm', 'hallucination']))

    def test_any_matches_one_keyword(self):
        self.assertTrue(matches_keywords('LLM inference', 'Faster decoding.', ['llm', 'hallucination'], match_mode='any'))

    def test_does_not_match_inside_an_unrelated_word(self):
        self.assertFalse(matches_keywords('Training models', '', ['rag']))

    def test_query_preserves_phrases_and_field_scope(self):
        self.assertEqual(keyword_query(['llm', 'reinforcement learning']), 'cat:cs.AI AND ((ti:"llm" OR abs:"llm") AND (ti:"reinforcement learning" OR abs:"reinforcement learning"))')
        self.assertIn(') OR (', keyword_query(['llm', 'rag'], match_mode='any'))

    def test_api_rejects_bad_modes_and_non_list_terms(self):
        client = APIClient()
        self.assertEqual(client.post('/api/search-terms/', {'search_terms': 'llm'}, format='json').status_code, 400)
        self.assertEqual(client.post('/api/search-terms/', {'search_terms': ['llm'], 'match_mode': 'invalid'}, format='json').status_code, 400)


class SearchWorkerTests(TestCase):
    @patch('api.management.commands.run_search_job.subprocess.run')
    def test_native_crash_is_reported_to_polling_client(self, run):
        import tempfile
        from django.core.management import call_command
        from django.test import override_settings
        from .models import SearchJob
        run.return_value.returncode = -11
        job = SearchJob.objects.create(query='test')
        with tempfile.TemporaryDirectory() as directory, override_settings(BASE_DIR=directory):
            call_command('run_search_job', job.pk)
        response = APIClient().get(f'/api/search-jobs/{job.pk}/')
        self.assertEqual(response.data['status'], 'failed')
        self.assertIn('exit -11', response.data['error'])

    @patch('api.management.commands.run_search_job.subprocess.run')
    def test_zero_results_finishes_instead_of_polling_forever(self, run):
        import tempfile
        from django.core.management import call_command
        from django.test import override_settings
        from .models import SearchJob
        run.return_value.returncode = 0
        job = SearchJob.objects.create(query='test')
        with tempfile.TemporaryDirectory() as directory, override_settings(BASE_DIR=directory):
            call_command('run_search_job', job.pk)
        response = APIClient().get(f'/api/search-jobs/{job.pk}/')
        self.assertEqual(response.data['status'], 'completed')
        self.assertEqual(response.data['papers_matched'], 0)


class PaperCitationTests(TestCase):
    def setUp(self):
        self.paper = Paper.objects.create(arxiv_id='2605.27610', title='Selected paper')
        self.document = PaperDocument.objects.create(paper=self.paper, status='ready', source_url='https://arxiv.org/pdf/2605.27610.pdf', metadata={'page_citations': True})
        PaperChunk.objects.create(paper=self.paper, document=self.document, chunk_index=0, text='Evidence from page seven.', embedding=[1., 0.], page_number=7)

    @patch('api.views.build_grounded_answer', return_value=('Supported finding [1].', 'test'))
    @patch('api.views.get_embedding_model')
    def test_citations_are_page_aware_and_paper_scoped(self, embedding, answer):
        import numpy as np
        embedding.return_value.encode.return_value = np.array([[1., 0.]])
        other = Paper.objects.create(arxiv_id='2605.00001', title='Unrelated')
        document = PaperDocument.objects.create(paper=other)
        PaperChunk.objects.create(paper=other, document=document, chunk_index=0, text='Must not leak', embedding=[1., 0.])
        response = APIClient().post('/api/papers/2605.27610/rag/ask/', {'question': 'What was found?'}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['citations']), 1)
        self.assertEqual(response.data['citations'][0]['page'], 7)
        self.assertTrue(response.data['citations'][0]['url'].endswith('#page=7'))
        self.assertNotIn('Must not leak', str(response.data))

    def test_pdf_extraction_preserves_pages(self):
        from .views import extract_pdf_chunks
        with patch('pypdf.PdfReader') as reader:
            reader.return_value.pages = [type('Page', (), {'extract_text': lambda self: 'first evidence ' * 30})(), type('Page', (), {'extract_text': lambda self: 'second evidence ' * 30})()]
            chunks = extract_pdf_chunks(b'placeholder')
        self.assertEqual([page for _, page in chunks], [1, 2])

    @patch('api.views.get_embedding_model')
    @patch('api.views.build_grounded_answer')
    def test_lora_unavailable_is_not_silently_replaced(self, answer, embedding):
        import numpy as np
        from .paper_generation import GenerationUnavailable
        embedding.return_value.encode.return_value = np.array([[1., 0.]])
        answer.side_effect = GenerationUnavailable('mlx_lora unavailable')
        response = APIClient().post('/api/papers/2605.27610/rag/ask/', {'question': 'Explain', 'generation_provider': 'mlx_lora'}, format='json')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data['requested_provider'], 'mlx_lora')

    def test_unknown_provider_rejected_before_retrieval(self):
        response = APIClient().post('/api/papers/2605.27610/rag/ask/', {'question': 'Explain', 'generation_provider': 'unknown'}, format='json')
        self.assertEqual(response.status_code, 400)


class PaperGenerationTests(TestCase):
    @patch('api.paper_generation.requests.post')
    def test_base_and_lora_get_identical_prompts_without_fabricated_citations(self, post):
        from .paper_generation import generate_paper_answer
        post.return_value.json.return_value = {'choices': [{'message': {'content': 'No marker'}}]}
        base = generate_paper_answer('same evidence', 'mlx_base')
        lora = generate_paper_answer('same evidence', 'mlx_lora')
        self.assertEqual(base, ('No marker', 'mlx_base'))
        self.assertEqual(lora, ('No marker', 'mlx_lora'))
        self.assertEqual(post.call_args_list[0].kwargs['json'], post.call_args_list[1].kwargs['json'])
        self.assertNotEqual(post.call_args_list[0].args[0], post.call_args_list[1].args[0])

    def test_dataset_splits_by_paper(self):
        import json
        import tempfile
        from pathlib import Path
        from io import StringIO
        from django.core.management import call_command
        for index in range(10):
            Paper.objects.create(arxiv_id=f'test-{index}', title='Example', abstract='Evidence sentence. Another sentence.')
        with tempfile.TemporaryDirectory() as directory:
            call_command('prepare_lora_dataset', output_dir=directory, stdout=StringIO())
            ids = [{json.loads(line)['metadata']['paper_id'] for line in (Path(directory) / f'{split}.jsonl').read_text().splitlines()} for split in ['train', 'valid', 'test']]
        self.assertFalse(ids[0] & ids[1] or ids[0] & ids[2] or ids[1] & ids[2])
        self.assertEqual(len(set.union(*ids)), 10)


class RetrievalScoringTests(TestCase):
    def test_tokenize_keeps_research_terms(self):
        self.assertEqual(
            tokenize("BM25 + RAGAS and GPT-4o"),
            ["bm25", "ragas", "and", "gpt-4o"],
        )

    def test_bm25_prioritizes_exact_technical_terms(self):
        texts = [
            "A general neural information retrieval survey.",
            "We reduce RAG hallucinations with grounded citation verification.",
            "Image segmentation with diffusion models.",
        ]
        scores = bm25_scores("RAG hallucination citation", texts)
        self.assertEqual(scores.index(max(scores)), 1)

    def test_normalization_handles_equal_scores(self):
        self.assertEqual(minmax_normalize([0.0, 0.0]), [0.0, 0.0])
        self.assertEqual(minmax_normalize([2.0, 2.0]), [1.0, 1.0])


class ResearchAskAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_question_is_required(self):
        response = self.client.post("/api/research/ask/", {}, format="json")
        self.assertEqual(response.status_code, 400)

    @patch("api.views.answer_research_question")
    def test_returns_citations_and_metrics(self, answer_mock):
        answer_mock.return_value = {
            "answer": "The approaches differ in their grounding strategy [1].",
            "model_source": "ollama",
            "citations": [{"id": 1, "paper_id": "paper-1"}],
            "metrics": {"retrieval_ms": 12.5},
        }
        response = self.client.post(
            "/api/research/ask/",
            {"question": "Where do the approaches differ?", "comparison": True},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["citations"][0]["paper_id"], "paper-1")
        self.assertTrue(response.data["comparison"])
