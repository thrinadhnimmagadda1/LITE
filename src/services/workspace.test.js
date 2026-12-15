import { workspaceRequest } from './workspace';

beforeEach(() => {
  sessionStorage.clear();
});

test('uses a private token header and polls asynchronous research operations', async () => {
  const nativeTimeout = global.setTimeout;
  jest.spyOn(global, 'setTimeout').mockImplementation((callback) => nativeTimeout(callback, 0));
  const responses = [
    { id: 'private-workspace', token: 'private-token', expires_at: Date.now() / 1000 + 3600 },
    { status: 'completed', revision: 'r1', papers: [] },
    { operation_id: 'op1' },
    { status: 'processing' },
    { status: 'completed', result: { paper_ids: [], answer: 'No matching papers.' } },
  ];
  global.fetch = jest.fn().mockImplementation(async () => ({ ok: true, json: async () => responses.shift() }));
  try {
    await workspaceRequest();
    const result = await workspaceRequest('refine', { question: 'cancer' });
    expect(result.answer).toBe('No matching papers.');
    for (const [url, options] of global.fetch.mock.calls.slice(1)) {
      expect(url).not.toContain('private-token');
      expect(options.headers.Authorization).toBe('Bearer private-token');
    }
    expect(JSON.parse(global.fetch.mock.calls[2][1].body).revision).toBe('r1');
  } finally {
    global.setTimeout.mockRestore();
  }
});
