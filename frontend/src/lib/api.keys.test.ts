import { afterEach, beforeEach, describe, expect, test } from 'bun:test';
import { createApiKey, revokeApiKey } from './api.js';

const originalFetch = globalThis.fetch;
const originalDocument = globalThis.document;
let calls: { path: string; init: RequestInit }[] = [];

function answer(status: number, body: unknown = null): void {
	globalThis.fetch = (async (path: string, init: RequestInit) => {
		calls.push({ path, init });
		return new Response(body === null ? null : JSON.stringify(body), { status });
	}) as unknown as typeof fetch;
}

beforeEach(() => {
	calls = [];
	Object.defineProperty(globalThis, 'document', {
		configurable: true,
		value: { cookie: 'csrftoken=test-token' } as Document
	});
});

afterEach(() => {
	globalThis.fetch = originalFetch;
	Object.defineProperty(globalThis, 'document', { configurable: true, value: originalDocument });
});

describe('API keys', () => {
	const options = { name: 'Lab', can_submit: true, expires_in_days: null };

	test('creating one sends the options with the CSRF token', async () => {
		answer(201, { id: 1, key: 'gqk_x' });
		expect((await createApiKey(options)).key).toBe('gqk_x');
		const headers = new Headers(calls[0].init.headers);
		expect(headers.get('X-CSRFToken')).toBe('test-token');
		expect(JSON.parse(calls[0].init.body as string)).toEqual(options);
	});

	test("the server's reason for refusing one is shown", async () => {
		answer(400, { error: 'You can have up to 10 API keys.' });
		expect(createApiKey(options)).rejects.toThrow('You can have up to 10 API keys.');
	});

	test('revoking one that is already gone counts as done', async () => {
		answer(404);
		await revokeApiKey(1);
		answer(500);
		expect(revokeApiKey(1)).rejects.toThrow('500');
	});
});
