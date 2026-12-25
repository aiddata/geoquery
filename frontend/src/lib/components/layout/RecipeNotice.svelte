<script lang="ts">
	import * as Tooltip from '#lib/components/ui/tooltip/index.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { recipeNotice } from '#lib/loadRecipe.js';
	import { History, TriangleAlert, X } from '@lucide/svelte';

	// After a request is loaded from a template or link (GEO-126): one line in
	// the request panel's footer saying where it came from, and how many things
	// were left out because they no longer apply. The details are in the line's
	// tooltip (hover or focus). Stays until dismissed.
</script>

{#if $recipeNotice}
	{@const notice = $recipeNotice}
	{@const warn = notice.dropped.length > 0}
		<div
			role="status"
			class="ml-auto flex h-8 min-w-0 items-center gap-1 self-center rounded-md border pl-2.5 pr-0.5 text-sm {warn
				? 'bg-warning-bg text-warning-text'
				: 'bg-card'}"
		>
			<Tooltip.Root>
				<Tooltip.Trigger>
					{#snippet child({ props })}
						<!-- svelte-ignore a11y_no_noninteractive_tabindex: focus shows the details -->
						<span
							{...props}
							tabindex="0"
							class="flex min-w-0 cursor-default items-center gap-2 rounded-sm py-1 focus-visible:outline-2 focus-visible:outline-ring"
						>
							{#if warn}
								<TriangleAlert class="size-4 shrink-0" aria-hidden="true" />
							{:else}
								<History class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
							{/if}
							<span class="truncate font-medium">{notice.title}</span>
						</span>
					{/snippet}
				</Tooltip.Trigger>
				<Tooltip.Content class="max-w-xs">
					{#if warn}
						<p>Some of it couldn’t be loaded:</p>
						<ul class="mt-1 list-disc space-y-0.5 pl-4">
							{#each notice.dropped as line}
								<li>{line}</li>
							{/each}
						</ul>
					{:else}
						Its boundaries and datasets are loaded. Change anything before you submit.
					{/if}
				</Tooltip.Content>
			</Tooltip.Root>
			<!-- The details for screen readers, which don't open tooltips on focus reliably -->
			<span class="sr-only">
				{warn
					? `Some of it couldn’t be loaded: ${notice.dropped.join(' ')}`
					: 'Its boundaries and datasets are loaded.'}
			</span>
			<Button
				variant="ghost"
				size="icon-sm"
				class="size-7 shrink-0 text-muted-foreground"
				aria-label="Dismiss"
				onclick={() => recipeNotice.set(null)}
			>
				<X />
			</Button>
		</div>
{/if}
