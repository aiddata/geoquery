<script lang="ts">
	import type { Snippet } from 'svelte';
	import { ArrowRight } from '@lucide/svelte';

	// The home page's "Do this →" links. `external` opens a new tab; `docs`
	// marks pages served by the docs site (/about/, /docs/), which load the
	// page rather than go through the client router, as in Header.svelte.
	interface Props {
		href: string;
		external?: boolean;
		docs?: boolean;
		/** Arrow size: size-3.5 beside small print, size-4 otherwise */
		small?: boolean;
		class?: string;
		children: Snippet;
	}

	let { href, external = false, docs = false, small = false, class: className = '', children }: Props = $props();
</script>

<a
	{href}
	class="inline-flex items-center gap-1 font-bold text-link underline-offset-4 hover:text-link-hover hover:underline {className}"
	target={external ? '_blank' : undefined}
	rel={external ? 'noopener noreferrer' : undefined}
	data-sveltekit-reload={docs ? '' : undefined}
>
	{@render children()}
	<ArrowRight class={small ? 'size-3.5' : 'size-4'} aria-hidden="true" />
	{#if external}<span class="sr-only">(opens in a new tab)</span>{/if}
</a>
