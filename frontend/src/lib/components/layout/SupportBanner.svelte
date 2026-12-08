<script lang="ts">
	import { page } from '$app/state';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Heart, X } from '@lucide/svelte';

	let visible = $state(false);

	$effect(() => {
		visible = localStorage.getItem('geoquery-support-dismissed') !== 'true';
	});

	// Not in the request builder (/app), where it would sit over the map and
	// options controls
	const inBuilder = $derived(page.url.pathname === '/app' || page.url.pathname.startsWith('/app/'));

	function dismiss() {
		visible = false;
		localStorage.setItem('geoquery-support-dismissed', 'true');
	}
</script>

{#if visible && !inBuilder}
	<!-- Not below md: on a narrow screen it would sit over the panel's own
	     controls (Find Data, Continue to Review) -->
	<aside aria-label="Support GeoQuery" class="fixed bottom-4 right-4 z-40 w-72 max-md:hidden rounded-xl bg-card text-card-foreground shadow-card contrast-more:border" data-slot="floating-panel">
		<div class="p-4">
			<Button
				variant="ghost"
				size="icon-sm"
				onclick={dismiss}
				class="absolute right-1.5 top-1.5 text-muted-foreground"
				aria-label="Dismiss"
			>
				<X />
			</Button>

			<div class="flex items-start gap-2 pr-6">
				<Heart class="mt-0.5 size-4 shrink-0 text-foreground" aria-hidden="true" />
				<p class="text-sm font-bold">Free to use, run by a public university.</p>
			</div>
			<p class="mt-1 text-sm text-muted-foreground">
				GeoQuery runs on William &amp; Mary's own computers, with no cloud bill or sponsor it depends on.
			</p>
			<!-- A docs page: loaded, not routed (see Header.svelte) -->
			<Button size="sm" class="mt-3" href="/about/support/" data-sveltekit-reload>
				How GeoQuery is supported
			</Button>
		</div>
	</aside>
{/if}
