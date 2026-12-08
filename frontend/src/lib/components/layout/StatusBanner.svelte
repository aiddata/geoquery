<script lang="ts">
	import { onMount } from 'svelte';
	import { banner } from '#lib/config/status.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { X, Info, AlertTriangle, AlertCircle } from '@lucide/svelte';

	// Dismissing the banner lasts until its message changes: the message is
	// what's remembered, so a new notice shows again to people who closed the
	// last one.
	const STORAGE_KEY = 'geoquery-banner-dismissed';
	let dismissed = $state(false);

	onMount(() => {
		try {
			dismissed = localStorage.getItem(STORAGE_KEY) === banner.message;
		} catch {
			// Storage blocked: it shows until closed, each visit
		}
	});

	function dismiss() {
		dismissed = true;
		try {
			localStorage.setItem(STORAGE_KEY, banner.message);
		} catch {
			// Storage blocked: closed for this visit only
		}
	}

	const icons = { info: Info, warning: AlertTriangle, error: AlertCircle };
	// design-system.md §11 site-wide banner
	const styles = {
		info: 'bg-forest text-cream',
		warning: 'bg-gold text-forest',
		error: 'bg-danger text-white',
	};

	// Published as --banner-height (0 once closed), so pages that fill the
	// screen below the header leave room for it too
	let bannerHeight = $state(0);
	const shown = $derived(banner.enabled && !dismissed);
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
		class="relative z-50 flex items-center justify-center gap-2 py-2 pr-12 pl-4 text-sm {style}"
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
		<Button
			variant="ghost"
			size="icon-sm"
			onclick={dismiss}
			class="absolute right-2 text-current hover:bg-current/10 hover:text-current focus-visible:outline-current"
			aria-label="Dismiss"
		>
			<X />
		</Button>
	</section>
{/if}
