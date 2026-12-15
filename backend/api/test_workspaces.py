import json
from unittest.mock import patch, Mock

import fakeredis
import numpy as np
from django.test import SimpleTestCase
from rest_framework.test import APIClient

from . import workspace_store as store
from .search_query import expanded_query, matches_expanded
from .workspace_pipeline import fetch_papers, run_search
from .workspace_rag import refine, selected_papers, answer


class WorkspaceTests(SimpleTestCase):
    def setUp(self):
        self.redis = fakeredis.FakeRedis(decode_responses=True)
        self.patch = patch('api.workspace_store.redis_client', return_value=self.redis)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.pipeline_patch = patch('api.workspace_pipeline.redis_client', return_value=self.redis)
        self.pipeline_patch.start()
        self.addCleanup(self.pipeline_patch.stop)
        self.workspace = store.create()
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.workspace['token'])
        self.url = f"/api/workspaces/{self.workspace['id']}/"

    def complete(self):
        return store.update(self.workspace['id'], lambda d: d.update(status='completed', revision='r1', papers=[
            {'id': '2605.00001', 'title': 'Cancer ML', 'abstract': 'Oncology tumor diagnosis', 'topic_label': 'Medicine'},
            {'id': '2605.00002', 'title': 'Robot control', 'abstract': 'Robot trajectory planning', 'topic_label': 'Robotics'},
        ], vectors=[[1., 0.], [0., 1.]]))

    def test_token_required_and_other_user_forbidden(self):
        self.client.credentials()
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer invalid')
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_collection_get_and_action_get_are_not_500(self):
        self.assertEqual(self.client.get('/api/workspaces/').status_code, 405)
        self.assertEqual(self.client.get(self.url + 'search/').status_code, 405)

    def test_private_state_not_returned(self):
        self.complete()
        response = self.client.get(self.url)
        self.assertIn('no-store', response['Cache-Control'])
        data = response.data
        for field in ['token_hash', 'vectors', 'documents']:
            self.assertNotIn(field, data)

    def test_expired_workspace_does_not_resurrect(self):
        self.redis.delete(store.key(self.workspace['id']))
        self.assertEqual(self.client.get(self.url).status_code, 410)
        with self.assertRaises(store.WorkspaceError):
            store.update(self.workspace['id'], lambda d: d.update(status='completed'))

    def test_writes_do_not_extend_ttl(self):
        self.redis.expire(store.key(self.workspace['id']), 60)
        self.complete()
        self.assertLessEqual(self.redis.ttl(store.key(self.workspace['id'])), 60)

    def test_old_worker_cannot_replace_new_revision(self):
        self.complete()
        with self.assertRaises(store.WorkspaceError):
            store.update(self.workspace['id'], lambda d: d.update(papers=[]), 'old')
        self.assertEqual(len(store.load(self.workspace['id'])['papers']), 2)

    def test_aliases_are_equivalent_not_broader_topics(self):
        query, groups = expanded_query(['ML', 'llm'])
        self.assertIn('machine learning', query)
        self.assertIn('large language models', query)
        self.assertNotIn('artificial intelligence', query)
        self.assertTrue(matches_expanded('Machine learning', 'Large language models', ['ml', 'llm']))
        self.assertFalse(matches_expanded('Artificial intelligence', '', ['ml']))

    def test_bad_payload_is_400(self):
        self.assertEqual(self.client.post(self.url + 'search/', {'search_terms': 'ml'}, format='json').status_code, 400)
        self.assertEqual(self.client.post(self.url + 'search/', {'search_terms': ['ml'], 'limit': 1000}, format='json').status_code, 400)

    @patch('api.workspace_tasks.search_workspace.apply_async')
    def test_search_goes_to_queue_and_does_not_write_database(self, dispatch):
        result = self.client.post(self.url + 'search/', {'search_terms': ['ml']}, format='json')
        self.assertEqual(result.status_code, 202)
        dispatch.assert_called_once()
        self.assertIn(['ml', 'machine learning'], result.data['interpretation'])
        self.assertEqual(store.load(self.workspace['id'])['status'], 'queued')
        self.assertEqual(self.client.post(self.url + 'search/', {'search_terms': ['llm']}, format='json').status_code, 409)

    @patch('api.workspace_tasks.search_workspace.apply_async', side_effect=RuntimeError('offline'))
    def test_queue_failure_visible(self, dispatch):
        response = self.client.post(self.url + 'search/', {'search_terms': ['ml']}, format='json')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(store.load(self.workspace['id'])['status'], 'failed')

    def test_old_collection_actions_rejected(self):
        self.complete()
        response = self.client.post(self.url + 'refine/', {'question': 'cancer', 'revision': 'old'}, format='json')
        self.assertEqual(response.status_code, 409)

    def test_selection_cannot_reference_external_paper(self):
        with self.assertRaises(store.WorkspaceError):
            selected_papers(self.complete(), ['2605.99999'])

    @patch('api.workspace_rag.get_embedding_model')
    @patch('api.workspace_pipeline.arxiv_request')
    def test_followup_refines_without_external_search(self, network, embedding):
        embedding.return_value.encode.return_value = np.array([[1., 0.]])
        state = self.complete()
        result = refine(state, 'show me cancer papers')
        self.assertEqual(result['paper_ids'], ['2605.00001'])
        self.assertFalse(result['external_search_performed'])
        network.assert_not_called()
        self.assertEqual(len(state['papers']), 2)

    @patch('api.workspace_rag.get_embedding_model')
    def test_no_matches_does_not_make_up_papers(self, embedding):
        embedding.return_value.encode.return_value = np.array([[-1., -1.]])
        result = refine(self.complete(), 'quantum entanglement')
        self.assertEqual(result['paper_ids'], [])
        self.assertIn('No matching papers', result['answer'])

    @patch('api.workspace_rag.get_embedding_model')
    def test_compound_filter_does_not_match_only_broad_word(self, embedding):
        embedding.return_value.encode.return_value = np.array([[1., 0.]])
        state = self.complete()
        self.assertEqual(refine(state, 'show pancreatic cancer papers')['paper_ids'], [])
        state['papers'][0]['abstract'] = 'Pancreatic carcinoma diagnosis'
        self.assertEqual(refine(state, 'show pancreatic cancer papers')['paper_ids'], ['2605.00001'])

    @patch('api.workspace_rag.generate_paper_answer', return_value=('Finding [1].', 'test'))
    @patch('api.workspace_rag.hybrid_rank', return_value=[{'index': 0}])
    def test_answer_is_selection_scoped_and_cited(self, rank, generate):
        result = answer(self.complete(), 'Explain', ['2605.00001'], 'mlx_base')
        prompt = generate.call_args.args[0]
        self.assertNotIn('Robot trajectory', prompt)
        self.assertEqual(result['citations'][0]['paper_id'], '2605.00001')
        self.assertEqual(result['document_status'], 'abstract_only')

    @patch('api.workspace_rag.generate_paper_answer', return_value=('Unsupported uncited answer.', 'test'))
    @patch('api.workspace_rag.hybrid_rank', return_value=[{'index': 0}])
    def test_uncited_generation_is_withheld_but_evidence_remains(self, rank, generate):
        result = answer(self.complete(), 'Explain', ['2605.00001'], 'mlx_base')
        self.assertEqual(result['answer_status'], 'needs_review')
        self.assertNotIn('Unsupported uncited answer', result['answer'])
        self.assertEqual(len(result['citations']), 1)

    @patch('api.workspace_rag.generate_paper_answer', return_value=('1. Ensemble methods [1].\n2. Ensemble methods [1].\n3. Ensemble methods [1].', 'test'))
    @patch('api.workspace_rag.hybrid_rank', return_value=[{'index': 0}])
    def test_repetitive_cited_output_is_also_withheld(self, rank, generate):
        result = answer(self.complete(), 'Explain', ['2605.00001'], 'mlx_base')
        self.assertEqual(result['answer_status'], 'needs_review')

    @patch('api.workspace_pipeline.time.sleep')
    @patch('api.workspace_pipeline.arxiv_request', return_value=b'<html>bad gateway</html>')
    def test_malformed_feed_retries_and_fails(self, request, sleep):
        with self.assertRaises(store.WorkspaceError):
            fetch_papers(['ml'], 'all', 10)
        self.assertEqual(request.call_count, 3)

    @patch('api.workspace_pipeline.arxiv_request')
    def test_empty_valid_feed_is_success(self, request):
        request.return_value = b'<feed xmlns="http://www.w3.org/2005/Atom" />'
        self.assertEqual(fetch_papers(['ml'], 'all', 10)[0], [])

    @patch('api.workspace_pipeline.cluster_papers', return_value=([], {'clusters': 0}))
    @patch('api.workspace_pipeline.fetch_papers', return_value=([], [['ml', 'machine learning']], 'query'))
    def test_pipeline_zero_results_finishes(self, fetch, cluster):
        store.update(self.workspace['id'], lambda d: d.update(status='queued', revision='r1'))
        run_search(self.workspace['id'], 'r1', {'search_terms': ['ml'], 'match_mode': 'all', 'limit': 10})
        self.assertEqual(store.load(self.workspace['id'])['status'], 'completed')

    def test_ten_users_are_isolated(self):
        users = [store.create() for _ in range(10)]
        for index, user in enumerate(users):
            store.update(user['id'], lambda d, i=index: d.update(papers=[{'title': str(i)}]))
        for index, user in enumerate(users):
            self.assertEqual(store.load(user['id'], user['token'])['papers'], [{'title': str(index)}])
            with self.assertRaises(store.WorkspaceError):
                store.load(user['id'], users[(index + 1) % 10]['token'])

    def test_resource_limit_and_release(self):
        with store.resource_slot('test', 1):
            with self.assertRaises(store.WorkspaceError):
                with store.resource_slot('test', 1):
                    pass
        with store.resource_slot('test', 1):
            pass

    def test_workspace_request_limits_are_separate(self):
        store.check_rate_limit('user-a', 1)
        store.check_rate_limit('user-b', 1)
        with self.assertRaises(store.WorkspaceError):
            store.check_rate_limit('user-a', 1)

    @patch('api.workspace_tasks.operate_workspace.apply_async')
    def test_refinement_is_queued_not_run_in_web_process(self, dispatch):
        self.complete()
        response = self.client.post(self.url + 'refine/', {'question': 'cancer', 'revision': 'r1'}, format='json')
        self.assertEqual(response.status_code, 202)
        dispatch.assert_called_once()
        operation_id = response.data['operation_id']
        status = self.client.get(self.url + 'result/', {'operation_id': operation_id})
        self.assertEqual(status.data['status'], 'queued')
        self.assertEqual(self.client.post(self.url + 'refine/', {'question': 'robot', 'revision': 'r1'}, format='json').status_code, 409)

    @patch('api.workspace_rag.refine', return_value={'paper_ids': ['2605.00001'], 'answer': 'One match'})
    def test_background_operation_completes_without_global_state(self, refining):
        from .workspace_tasks import operate_workspace
        self.complete()
        store.update(self.workspace['id'], lambda d: d.update(operation={'id': 'op1', 'status': 'queued', 'created_at': 0}))
        operate_workspace.run(self.workspace['id'], 'r1', 'op1', 'refine', {'question': 'cancer'})
        operation = store.load(self.workspace['id'])['operation']
        self.assertEqual(operation['status'], 'completed')
        self.assertEqual(operation['result']['paper_ids'], ['2605.00001'])

    def test_superseded_operation_does_not_overwrite_new_search(self):
        from .workspace_tasks import operate_workspace
        self.complete()
        store.update(self.workspace['id'], lambda d: d.update(operation={'id': 'new', 'status': 'queued', 'created_at': 0}))
        operate_workspace.run(self.workspace['id'], 'old-revision', 'old', 'refine', {'question': 'cancer'})
        self.assertEqual(store.load(self.workspace['id'])['operation']['id'], 'new')
