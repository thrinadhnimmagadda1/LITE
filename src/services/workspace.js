import { API_BASE_URL } from '../config';

let opening;
let revision = '';
const storageKey = 'lite-active-workspace-v1';

async function json(path, options = {}) {
  const response = await fetch(`${API_BASE_URL}/workspaces/${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers },
    cache: 'no-store',
  });
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || `Request failed (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return data;
}

async function workspace() {
  if (opening) return opening;
  opening = (async () => {
    let active;
    try { active = JSON.parse(sessionStorage.getItem(storageKey)); } catch { /* Storage can be unavailable. */ }
    if (!active || active.expires_at * 1000 <= Date.now()) {
      active = await json('', { method: 'POST', body: '{}' });
      try { sessionStorage.setItem(storageKey, JSON.stringify(active)); } catch { /* Retain in memory for this tab. */ }
    }
    return active;
  })();
  try { return await opening; } catch (error) { opening = undefined; throw error; }
}

export async function workspaceRequest(action = '', payload, signal) {
  const active = await workspace();
  try {
    const result = await json(`${active.id}/${action ? `${action}/` : ''}`, {
      method: payload === undefined ? 'GET' : 'POST',
      headers: { Authorization: `Bearer ${active.token}` },
      ...(payload === undefined ? {} : { body: JSON.stringify({ ...payload, revision }) }),
      signal,
    });
    if (result.revision) revision = result.revision;
    if (result.operation_id) {
      for (let attempt = 0; attempt < 150; attempt++) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        if (signal?.aborted) throw new DOMException('Cancelled', 'AbortError');
        const operation = await json(`${active.id}/result/?operation_id=${encodeURIComponent(result.operation_id)}`, {
          headers: { Authorization: `Bearer ${active.token}` }, signal,
        });
        if (operation.status === 'failed') throw new Error(operation.error || 'Research processing failed.');
        if (operation.status === 'completed') return operation.result;
      }
      throw new Error('Research processing timed out. Please retry.');
    }
    return result;
  } catch (error) {
    if (error.status === 410 || error.status === 403) {
      opening = undefined;
      revision = '';
      try { sessionStorage.removeItem(storageKey); } catch { /* No persistence. */ }
    }
    throw error;
  }
}

export const prepareWorkspacePaper = (paperId) => workspaceRequest('prepare', { paper_id: paperId });
export const askWorkspacePaper = (paperId, question, provider) =>
  workspaceRequest('ask', { paper_ids: [paperId], question, provider });
