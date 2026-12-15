"""Capability-token API. Tokens never go in URLs, logs or queue payloads."""
import secrets
import time
import requests

from redis.exceptions import RedisError
from rest_framework.response import Response
from rest_framework.views import APIView
from django.utils.cache import patch_vary_headers

from . import workspace_store as store
from .paper_generation import GenerationUnavailable
from .search_query import normalize_terms, expanded_query
from .workspace_rag import selected_papers


class WorkspaceAPI(APIView):
    authentication_classes = []
    throttle_classes = []

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response['Cache-Control'] = 'private, no-store'
        patch_vary_headers(response, ['Authorization'])
        return response

    def handle_exception(self, exc):
        if isinstance(exc, ValueError):
            return Response({'error': str(exc)}, status=400)
        if isinstance(exc, store.WorkspaceError):
            return Response({'error': str(exc)}, status=exc.status)
        if isinstance(exc, (RedisError, GenerationUnavailable)):
            return Response({'error': str(exc) if isinstance(exc, GenerationUnavailable) else
                             'Workspace service is unavailable. Please retry shortly.'}, status=503)
        if isinstance(exc, requests.RequestException):
            return Response({'error': 'The paper could not be downloaded. Please retry; the abstract remains available.'}, status=502)
        return super().handle_exception(exc)

    def state(self, request, workspace_id):
        header = request.headers.get('Authorization', '')
        if not header.startswith('Bearer ') or not header[7:]:
            raise store.WorkspaceError('Workspace access token required.', 401)
        state = store.load(workspace_id, header[7:])
        store.check_rate_limit('workspace:' + workspace_id, 120)
        return state

    def post(self, request, workspace_id=None, action=None):
        if not isinstance(request.data, dict):
            raise store.WorkspaceError('Request body must be a JSON object.')
        if workspace_id is None:
            store.check_rate_limit('create:' + request.META.get('REMOTE_ADDR', ''), 30)
            return Response(store.create(), status=201)
        state = self.state(request, workspace_id)
        if action == 'search':
            return self.search(request, state)
        if state['status'] != 'completed':
            raise store.WorkspaceError('Wait for the current search to finish.', 409)
        if request.data.get('revision') != state['revision']:
            raise store.WorkspaceError('The collection changed. Please retry against the current search.', 409)
        if action == 'prepare':
            selected_papers(state, [request.data.get('paper_id')])
            return self.enqueue_operation(state, action, {'paper_id': request.data['paper_id']})
        question = request.data.get('question', '')
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 2000:
            raise store.WorkspaceError('Enter a question of 1 to 2000 characters.')
        if action == 'refine':
            return self.enqueue_operation(state, action, {'question': question})
        if action == 'ask':
            provider = request.data.get('provider', 'mlx_base')
            if provider not in {'mlx_base', 'mlx_lora', 'ollama', 'bedrock'}:
                raise store.WorkspaceError('Unsupported answer provider.')
            selected_papers(state, request.data.get('paper_ids'))
            return self.enqueue_operation(state, action, {'question': question, 'provider': provider,
                                          'paper_ids': request.data.get('paper_ids'),
                                          'comparison': request.data.get('comparison') is True})
        raise store.WorkspaceError('Unknown workspace action.', 404)

    def enqueue_operation(self, state, action, payload):
        client, operation_id = store.redis_client(), secrets.token_hex(16)
        now = time.time()
        with client.lock('lite:operation-admission', timeout=10, blocking_timeout=3):
            client.zremrangebyscore('lite:pending-operations', '-inf', now - 600)
            if client.zcard('lite:pending-operations') >= 20:
                raise store.WorkspaceError('Research queue is full. Retry shortly.', 429)
            def begin(data):
                previous = data.get('operation', {})
                if previous.get('status') in {'queued', 'processing'} and now - previous['created_at'] < 300:
                    raise store.WorkspaceError('A research operation is already running in this workspace.', 409)
                data['operation'] = {'id': operation_id, 'status': 'queued', 'created_at': now}
            store.update(state['id'], begin, state['revision'])
            client.zadd('lite:pending-operations', {operation_id: now})
        try:
            from .workspace_tasks import operate_workspace
            operate_workspace.apply_async(args=[state['id'], state['revision'], operation_id, action, payload], expires=240, retry=False)
        except Exception as exc:
            client.zrem('lite:pending-operations', operation_id)
            store.update(state['id'], lambda d: d['operation'].update(status='failed', error='Research queue unavailable.'), state['revision'])
            raise store.WorkspaceError('Research queue is unavailable.', 503) from exc
        return Response({'operation_id': operation_id}, status=202)

    def search(self, request, state):
        terms = normalize_terms(request.data.get('search_terms', []))
        if not terms:
            raise store.WorkspaceError('Enter at least one keyword.')
        options = {k: request.data.get(k, default) for k, default in {
            'match_mode': 'all', 'clustering_mode': 'hdbscan', 'cluster_count': 8,
            'reduction': 'none', 'limit': 100}.items()}
        try:
            _, groups = expanded_query(terms, options['match_mode'])
        except ValueError as exc:
            raise store.WorkspaceError(str(exc)) from exc
        if options['clustering_mode'] not in {'hdbscan', 'agglomerative'} or options['reduction'] not in {'none', 'pca', 'umap'}:
            raise store.WorkspaceError('Unsupported clustering settings.')
        for field, low, high in [('limit', 1, 100), ('cluster_count', 2, 20)]:
            if type(options[field]) is not int or not low <= options[field] <= high:
                raise store.WorkspaceError(f'{field} must be an integer between {low} and {high}.')
        options['search_terms'] = terms
        client, revision = store.redis_client(), secrets.token_hex(16)
        with client.lock('lite:queue-admission', timeout=10, blocking_timeout=3):
            now = time.time()
            client.zremrangebyscore('lite:pending-searches', '-inf', now - 900)
            if client.zcard('lite:pending-searches') >= 20:
                raise store.WorkspaceError('Search queue is full. Please retry shortly.', 429)
            def begin(data):
                if data['status'] in {'queued', 'processing'}:
                    raise store.WorkspaceError('A search is already running in this workspace.', 409)
                data.update(status='queued', phase='queued', revision=revision, papers=[], vectors=[],
                            documents={}, operation={}, error='', interpretation=groups, options=options, metrics={})
            store.update(state['id'], begin)
            client.zadd('lite:pending-searches', {revision: now})
        try:
            from .workspace_tasks import search_workspace
            search_workspace.apply_async(args=[state['id'], revision, options], expires=600, retry=False)
        except Exception as exc:
            client.zrem('lite:pending-searches', revision)
            store.update(state['id'], lambda d: d.update(status='failed', error='Search queue is unavailable.'), revision)
            raise store.WorkspaceError('Search queue is unavailable. Please retry.', 503) from exc
        return Response({'revision': revision, 'status': 'queued', 'interpretation': groups}, status=202)

    def get(self, request, workspace_id=None, action=None):
        if workspace_id is None or action not in {None, 'result'}:
            return Response({'error': 'Method not allowed.'}, status=405)
        state = self.state(request, workspace_id)
        if action == 'result':
            operation = state.get('operation', {})
            if operation.get('id') != request.query_params.get('operation_id'):
                raise store.WorkspaceError('Operation expired or superseded.', 409)
            if operation['status'] in {'queued', 'processing'} and time.time() - operation['created_at'] > 300:
                return Response({'status': 'failed', 'error': 'Research operation timed out. Please retry.'})
            return Response(operation)
        if state['status'] in {'queued', 'processing'}:
            queued = store.redis_client().zscore('lite:pending-searches', state['revision'])
            if queued is None or time.time() - queued > 600:
                state = store.update(workspace_id, lambda d: d.update(status='failed', phase='failed',
                                     error='Search timed out. Please retry.'), state['revision'])
        return Response({k: v for k, v in state.items() if k not in {'token_hash', 'vectors', 'documents', 'options', 'operation'}})
