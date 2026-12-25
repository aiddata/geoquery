import { describe, expect, mock, test } from 'bun:test';

mock.module('$app/navigation', () => ({ goto: async () => {} }));

const { DEFAULT_NEXT, readNext } = await import('./nextDestination');

const read = (next: string) => readNext({ searchParams: new URLSearchParams({ next }) });

describe('readNext', () => {
	test.each([
		'/account',
		'/requests/12?tab=files#top',
		'/api/idp/identity/o/authorize?redirect_uri=http%3A%2F%2Flocalhost%3A1234%2Fcb&state=a',
		'/docs/?next=https://example.com//x'
	])('keeps the same-origin path %p', (next) => {
		expect(read(next)).toBe(next);
	});

	test.each([
		'',
		'account',
		'https://evil.example',
		'javascript:alert(1)',
		'//evil.example',
		'/\\evil.example',
		'/\t/evil.example',
		'/\n\\evil.example',
		'//'
	])('falls back for %p', (next) => {
		expect(read(next)).toBe(DEFAULT_NEXT);
	});

	test('falls back when next is missing', () => {
		expect(readNext({ searchParams: new URLSearchParams() }, '/x')).toBe('/x');
	});
});
