<script lang="ts">
	import '@fontsource-variable/nunito-sans/wght.css';
	import type { Organization } from './organizations.js';

	// A row of organizations that scrolls on its own, for the home page
	// (Figures.svelte). Each is a tile with its logo, or until there's a logo it
	// may use, its name as a wordmark: Nunito Sans (the logo's typeface) at its
	// heaviest, over two lines where the name has a \n (organizations.ts). The
	// list is written twice and moved by half its width, so the loop has no
	// seam; screen readers get the first copy only.
	// It stops while the pointer is over it or a tile has focus, and doesn't
	// move at all for reduced motion, where the tiles wrap instead.
	interface Props {
		items: Organization[];
		/** Names the list for screen readers */
		label: string;
		/** Scroll to the right instead of the left */
		reverse?: boolean;
	}

	let { items, label, reverse = false }: Props = $props();

	// About 3s per tile keeps the speed the same whatever the list's length
	const duration = $derived(`${items.length * 3}s`);
</script>

{#snippet tiles(hidden: boolean)}
	<ul class="marquee-list flex shrink-0 gap-4 pr-4" aria-label={hidden ? undefined : label} aria-hidden={hidden || undefined}>
		{#each items as org (org.name)}
			<li
				class="card-surface flex h-16 shrink-0 items-center justify-center px-6 text-muted-foreground"
			>
				{#if org.logo}
					<img src={org.logo} alt={hidden ? '' : org.name.replaceAll('\n', ' ')} class="max-h-9 w-auto" />
				{:else}
					<span class="wordmark">{org.name}</span>
				{/if}
			</li>
		{/each}
	</ul>
{/snippet}

<div class="marquee group relative overflow-hidden py-1" style:--marquee-duration={duration}>
	<div class="marquee-track flex w-max" class:reverse>
		{@render tiles(false)}
		{@render tiles(true)}
	</div>
</div>

<style>
	.wordmark {
		font-family: 'Nunito Sans Variable', var(--font-body);
		font-size: 1.125rem;
		font-weight: 1000;
		line-height: 1.05;
		letter-spacing: -0.01em;
		text-align: center;
		white-space: pre-line;
	}
	/* Fade the tiles out at both ends rather than cut them off */
	.marquee {
		mask-image: linear-gradient(to right, transparent, #000 6%, #000 94%, transparent);
	}
	.marquee-track {
		animation: marquee var(--marquee-duration) linear infinite;
	}
	.marquee-track.reverse {
		animation-direction: reverse;
	}
	.marquee:hover .marquee-track,
	.marquee:focus-within .marquee-track {
		animation-play-state: paused;
	}
	@keyframes marquee {
		to {
			transform: translateX(-50%);
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.marquee {
			mask-image: none;
		}
		.marquee-track {
			animation: none;
			width: auto;
		}
		.marquee-list {
			flex-wrap: wrap;
			flex-shrink: 1;
			padding-right: 0;
		}
		.marquee-list[aria-hidden='true'] {
			display: none;
		}
	}
</style>
