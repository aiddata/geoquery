<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { replaceState } from '$app/navigation';
	import { goToStep, rememberedStep, rememberStep, stepOf } from '#lib/steps.js';
	import { requestSize } from '#lib/stores/requestLimit.js';
	import SelectStep from '#lib/components/steps/SelectStep.svelte';
	import CustomizeStep from '#lib/components/steps/CustomizeStep.svelte';
	import ReviewStep from '#lib/components/steps/ReviewStep.svelte';
	import VisualizeStep from '#lib/components/steps/VisualizeStep.svelte';
	import ShareLink from '#lib/components/steps/ShareLink.svelte';

	// The whole request flow is this one page (lib/steps.ts). A history entry
	// without a step -- arriving at /app from a link, a refresh, another page --
	// opens the step this tab was last on, and is stamped with it once mounted
	// so Back returns to that step rather than to whatever was last remembered.
	const arrivedOn = rememberedStep();
	const requested = $derived(page.state.step ? stepOf(page.state) : arrivedOn);
	// Over the request size limit, only the boundary page opens (GEO-222): the
	// selection has to change before anything else can use it. However the
	// user got here (Back, a remembered step, a share link), they're sent back.
	const overLimit = $derived(requested !== 'map' && $requestSize.over);
	const step = $derived(overLimit ? 'map' : requested);
	$effect(() => {
		if (overLimit && !page.params.slug) goToStep('map', { replace: true });
	});

	onMount(() => {
		if (!page.params.slug && !page.state.step) replaceState('', { ...page.state, step: arrivedOn });
	});
	$effect(() => {
		if (!page.params.slug) rememberStep(step);
	});
</script>

{#if page.params.slug}
	<ShareLink id={page.params.slug} />
{:else if step === 'search'}
	<CustomizeStep />
{:else if step === 'explore' || step === 'review'}
	<ReviewStep view={step} />
{:else if step === 'visualize'}
	<VisualizeStep />
{:else}
	<SelectStep />
{/if}
