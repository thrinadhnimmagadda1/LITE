from config.celery import app
from .workspace_pipeline import run_search
from celery.signals import worker_ready


@worker_ready.connect
def warm_models(**kwargs):
    preload_models.apply_async(expires=300, retry=False)


@app.task(name='lite.workspace.preload')
def preload_models():
    from .retrieval import get_embedding_model, get_reranker
    get_embedding_model()
    get_reranker()


@app.task(name='lite.workspace.search')
def search_workspace(workspace_id, revision, options):
    run_search(workspace_id, revision, options)


@app.task(name='lite.workspace.operate')
def operate_workspace(workspace_id, revision, operation_id, action, payload):
    from . import workspace_store as store
    from .workspace_rag import refine, prepare_document, answer
    client = store.redis_client()
    def save_operation(**values):
        def save(data):
            if data.get('operation', {}).get('id') != operation_id:
                raise store.WorkspaceError('Operation superseded.', 409)
            data['operation'].update(**values)
        store.update(workspace_id, save, revision)
    try:
        with client.lock('lite:operation:' + operation_id, timeout=570, blocking_timeout=1):
            state = store.load(workspace_id)
            if state['revision'] != revision or state.get('operation', {}).get('id') != operation_id or state.get('operation', {}).get('status') == 'completed':
                return
            save_operation(status='processing')
            if action == 'refine':
                result = refine(state, payload['question'])
            elif action == 'prepare':
                with store.resource_slot('pdf', 2):
                    document = prepare_document(workspace_id, state, payload['paper_id'])
                result = {k: v for k, v in document.items() if k not in {'vectors', 'chunks'}}
                result['chunks'] = len(document['chunks'])
            elif action == 'ask':
                with store.resource_slot('generation', 2):
                    ids = payload['paper_ids']
                    if isinstance(ids, list) and len(ids) == 1 and ids[0] not in state['documents']:
                        with store.resource_slot('pdf', 2):
                            prepare_document(workspace_id, state, ids[0])
                        state = store.load(workspace_id)
                    if state['revision'] != revision:
                        raise store.WorkspaceError('Collection changed.', 409)
                    result = answer(state, payload['question'], ids, payload['provider'], payload['comparison'])
            else:
                raise store.WorkspaceError('Unknown operation.')
            save_operation(status='completed', result=result)
    except Exception as exc:
        import logging
        from .paper_generation import GenerationUnavailable
        logging.getLogger(__name__).exception('Research operation failed: %s', operation_id)
        try:
            save_operation(status='failed', error=str(exc) if isinstance(exc, (store.WorkspaceError, GenerationUnavailable))
                           else 'Research processing failed. Please retry; source abstracts remain available.')
        except store.WorkspaceError:
            pass
    finally:
        client.zrem('lite:pending-operations', operation_id)
