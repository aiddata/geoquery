<script lang="ts">
	import type { Snippet } from 'svelte';
	import { GEOBOUNDARIES } from './examples.js';

	// The small print under an example answer: what was measured, the data and
	// boundary sources, then a link to open it (children).
	interface Props {
		measure?: string;
		data: string;
		doi?: string;
		license?: string;
		children?: Snippet;
	}

	let { measure, data, doi, license, children }: Props = $props();
</script>

{#if measure}
	<p><span class="font-bold text-foreground">Measure:</span> {measure}</p>
{/if}
<p>
	<span class="font-bold text-foreground">Data:</span>
	{data}{#if doi}, <span class="font-ui">doi:{doi}</span>{/if}{#if license}, {license}{/if}
</p>
<p>
	<span class="font-bold text-foreground">Boundaries:</span>
	{GEOBOUNDARIES.text}, <span class="font-ui">doi:{GEOBOUNDARIES.doi}</span>
</p>
{#if children}
	<p class="pt-1">{@render children()}</p>
{/if}
