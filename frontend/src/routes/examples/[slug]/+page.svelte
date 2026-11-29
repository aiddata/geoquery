<script lang="ts">
	import Seo from '#lib/components/layout/Seo.svelte';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { onMount } from 'svelte';
	import { get } from 'svelte/store';
	import { fetchExampleRecipe, fetchFeaturedExamples } from '#lib/api.js';
	import { loadExampleRecipe, requestInProgress } from '#lib/loadRecipe.js';
	import { customizeHref } from '#lib/stores/selection.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import * as Dialog from '#lib/components/ui/dialog/index.js';

	// A featured example (GEO-30), from its pin or line on the landing page, or
	// a link to it: loads the example into this tab, replacing the request being
	// built after a confirm, as a share link (/s/<id>) does. Loading happens
	// here rather than on the map page, whose selection would overwrite it.
	type Recipe = Awaited<ReturnType<typeof fetchExampleRecipe>>;

	// Raw: the loader copies it with structuredClone, which a $state proxy breaks
	let recipe = $state.raw<Recipe | null>(null);
	let title = $state('this example');
	let error = $state<string | null>(null);
	let confirmReplace = $state(false);

	// The dialog's answer, so closing it (Escape, outside click) counts as keeping
	let decided = false;
	function keepCurrent() {
		decided = true;
		confirmReplace = false;
		goto(get(customizeHref) ?? '/', { replace: true });
	}
	function openExample() {
		decided = true;
		confirmReplace = false;
		if (recipe) open(recipe);
	}

	function open(result: Recipe) {
		try {
			goto(loadExampleRecipe(result, title), { replace: true });
		} catch (e) {
			error = e instanceof Error ? e.message : "This example can't be opened.";
		}
	}

	onMount(async () => {
		const slug = page.params.slug as string;
		try {
			const [result, examples] = await Promise.all([fetchExampleRecipe(slug), fetchFeaturedExamples()]);
			recipe = result;
			title = examples.find((e) => e.slug === slug)?.title ?? title;
		} catch (e) {
			error = e instanceof Error ? e.message : "This example can't be opened.";
			return;
		}
		if (requestInProgress()) confirmReplace = true;
		else open(recipe);
	});
</script>

<Seo title="Example request" noindex />

<div class="container mx-auto max-w-2xl px-4 py-16">
	{#if error}
		<h1 class="mb-2 text-h3">This example can't be opened</h1>
		<p class="text-muted-foreground" role="alert">{error}</p>
		<Button class="mt-4" variant="outline" onclick={() => goto('/')}>Start a new request</Button>
	{:else if confirmReplace}
		<h1 class="mb-2 text-h3">Start from an example</h1>
		<p class="text-muted-foreground">You have a request in progress.</p>
	{:else}
		<p class="text-muted-foreground" role="status">Opening the example…</p>
	{/if}
</div>

<Dialog.Root
	bind:open={confirmReplace}
	onOpenChange={(isOpen) => {
		if (!isOpen && !decided) keepCurrent();
	}}
>
	<Dialog.Content class="sm:max-w-md">
		<Dialog.Header>
			<Dialog.Title>Replace your current request?</Dialog.Title>
			<Dialog.Description>
				Starting from “{title}” replaces the boundaries and datasets you've chosen so far.
			</Dialog.Description>
		</Dialog.Header>
		<Dialog.Footer>
			<Button variant="outline" onclick={keepCurrent}>Keep current request</Button>
			<Button onclick={openExample}>Start from the example</Button>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>
