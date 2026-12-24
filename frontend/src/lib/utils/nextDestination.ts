/**
 * Handling for the `next` parameter that carries a user through sign-in.
 *
 * Most destinations are ordinary SvelteKit routes, but one is not: when a chat
 * client connects to the MCP server, Django's OIDC provider sends an
 * unauthenticated browser here with `?next=/api/idp/identity/o/authorize?…`.
 * That path is served by Django, not by SvelteKit, so it needs a real
 * navigation rather than a client-side route change.
 */

import { goto } from '$app/navigation';

export const DEFAULT_NEXT = '/account';

/**
 * Read `next` from a URL, rejecting anything that is not a same-origin path.
 *
 * The value must start with a slash and still be on this site once parsed the
 * way a browser parses it. Checking the text alone is not enough: browsers read
 * a backslash as a slash and drop tabs and newlines, so `/\evil.example` goes
 * to the same place as `//evil.example`. Anything else falls back to the
 * default rather than becoming an open redirect out of GeoQuery's sign-in.
 */
export function readNext(
	url: { readonly searchParams: Pick<URLSearchParams, 'get'> },
	fallback: string = DEFAULT_NEXT
): string {
	const value = url.searchParams.get('next');
	if (!value || !value.startsWith('/') || !isSameOrigin(value)) return fallback;
	return value;
}

function isSameOrigin(path: string): boolean {
	const base = 'https://same-origin.invalid';
	try {
		return new URL(path, base).origin === base;
	} catch {
		return false;
	}
}

/**
 * True for paths SvelteKit's router cannot resolve: those Django serves, and
 * the docs (/about, /docs, /updates), which the proxy fetches from their own
 * site and whose Account menu can start a sign-in.
 */
export function isServerRoute(destination: string): boolean {
	return /^\/(api|admin|stats|about|docs|updates)\//.test(destination);
}

/** Go to a post-sign-in destination, by whichever mechanism it needs. */
export async function navigateNext(destination: string): Promise<void> {
	if (isServerRoute(destination)) {
		// Leaves the SPA entirely; replace so Back does not bounce the user
		// into a spent authorization URL.
		window.location.replace(destination);
		return;
	}
	await goto(destination, { replace: true });
}
