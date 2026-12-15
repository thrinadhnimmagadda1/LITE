"""Private, fixed-lifetime workspaces shared by API and workers."""
import hashlib
import json
import os
import secrets
import time
from contextlib import contextmanager
from functools import lru_cache

TTL = int(os.getenv('LITE_WORKSPACE_TTL', '3600'))
MAX_BYTES = 20 * 1024 * 1024


class WorkspaceError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@lru_cache(maxsize=1)
def redis_client():
    from redis import Redis
    return Redis.from_url(os.getenv('LITE_REDIS_URL', 'redis://127.0.0.1:6379/2'),
                          socket_connect_timeout=3, socket_timeout=5, decode_responses=True)


def key(workspace_id):
    return 'lite:workspace:' + workspace_id


def check_rate_limit(bucket, limit):
    name = 'lite:rate:' + hashlib.sha256(bucket.encode()).hexdigest()
    count = redis_client().eval("local n=redis.call('incr',KEYS[1]); if n==1 then redis.call('expire',KEYS[1],60) end; return n", 1, name)
    if count > limit:
        raise WorkspaceError('Too many requests. Please retry in a minute.', 429)


def create():
    client = redis_client()
    with client.lock('lite:workspace-admission', timeout=10, blocking_timeout=3):
        now = time.time()
        client.zremrangebyscore('lite:workspace-expiry', '-inf', now)
        if client.zcard('lite:workspace-expiry') >= int(os.getenv('LITE_MAX_WORKSPACES', '100')):
            raise WorkspaceError('Workspace capacity reached. Please retry later.', 429)
        workspace_id, token = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
        data = {'id': workspace_id, 'token_hash': hashlib.sha256(token.encode()).hexdigest(),
                'expires_at': now + TTL, 'status': 'idle', 'revision': '', 'papers': [],
                'vectors': [], 'documents': {}, 'error': '', 'phase': 'idle'}
        client.set(key(workspace_id), json.dumps(data), ex=TTL)
        client.zadd('lite:workspace-expiry', {workspace_id: data['expires_at']})
    return {'id': workspace_id, 'token': token, 'expires_at': data['expires_at']}


def load(workspace_id, token=None):
    raw = redis_client().get(key(workspace_id))
    if not raw:
        raise WorkspaceError('Workspace expired or not found. Start a new search.', 410)
    data = json.loads(raw)
    if token is not None and not secrets.compare_digest(
            data['token_hash'], hashlib.sha256(token.encode()).hexdigest()):
        raise WorkspaceError('Invalid workspace access token.', 403)
    return data


def update(workspace_id, change, revision=None):
    client = redis_client()
    with client.lock(key(workspace_id) + ':lock', timeout=15, blocking_timeout=5):
        data = load(workspace_id)
        if revision is not None and revision != data['revision']:
            raise WorkspaceError('Search superseded by a newer search.', 409)
        change(data)
        encoded = json.dumps(data, allow_nan=False)
        if len(encoded.encode()) > MAX_BYTES:
            raise WorkspaceError('Workspace size limit reached.', 413)
        if not client.set(key(workspace_id), encoded, xx=True, keepttl=True):
            raise WorkspaceError('Workspace expired.', 410)
        return data


@contextmanager
def resource_slot(name, capacity=1, seconds=180):
    client = redis_client()
    slot, owner = None, secrets.token_hex(16)
    for index in range(capacity):
        candidate = f'lite:slot:{name}:{index}'
        if client.set(candidate, owner, nx=True, ex=seconds):
            slot = candidate
            break
    if slot is None:
        raise WorkspaceError('Service is busy. Please retry shortly.', 429)
    try:
        yield
    finally:
        client.eval("if redis.call('get',KEYS[1]) == ARGV[1] then return redis.call('del',KEYS[1]) end return 0", 1, slot, owner)
