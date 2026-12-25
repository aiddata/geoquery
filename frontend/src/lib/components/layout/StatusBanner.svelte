<script lang="ts">
	import { banner } from '#lib/config/status.js';
	import { Info, AlertTriangle, AlertCircle } from '@lucide/svelte';

	// Shown on every page while enabled, with no way to close it: a remembered
	// dismissal could only be read after the page loads, so a closed notice
	// flashed on each full page load (e.g. coming from the docs site).

	const icons = { info: Info, warning: AlertTriangle, error: AlertCircle };
	// design-system.md §11 site-wide banner
	const styles = {
		info: 'bg-forest text-cream',
		warning: 'bg-gold text-forest',
		error: 'bg-danger text-white',
	};

	// Published as --banner-height, so pages that fill the screen below the
	// header leave room for it too
	let bannerHeight = $state(0);
	const shown = banner.enabled;
	$effect(() => {
		document.documentElement.style.setProperty('--banner-height', `${shown ? bannerHeight : 0}px`);
	});

	const Icon = $derived(icons[banner.type]);
	const style = $derived(styles[banner.type]);
</script>

{#if shown}
	<section
		bind:offsetHeight={bannerHeight}
		aria-label="Service notice"
		class="relative z-50 flex items-center justify-center gap-2 px-4 py-2 text-sm {style}"
	>
		<Icon class="h-4 w-4 shrink-0" aria-hidden="true" />
		<span>
			{banner.message}
			{#if banner.link}
				<a href={banner.link.href} class="ml-1 font-bold whitespace-nowrap underline underline-offset-4 hover:no-underline"
					>{banner.link.label}</a
				>
			{/if}
		</span>
	</section>
{/if}
