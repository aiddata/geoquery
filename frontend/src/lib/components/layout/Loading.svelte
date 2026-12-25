<script lang="ts">
	// A loading indicator built from GeoQuery's icon: its three bands brighten
	// in turn, gold up to sage, like the logo filling in. `size="lg"` stacks the
	// icon over the label, for a page or panel waiting on its data; `size="sm"`
	// sets a small icon beside the label, inline in a sidebar. With reduced
	// motion the icon stays still and the label carries it.
	interface Props {
		label?: string;
		size?: 'sm' | 'lg';
		class?: string;
	}

	let { label = 'Loading…', size = 'lg', class: className = '' }: Props = $props();
</script>

<div
	role="status"
	class="flex items-center text-muted-foreground {size === 'lg'
		? 'flex-col gap-3 text-sm'
		: 'gap-2 text-xs'} {className}"
>
	<svg viewBox="0 0 120 100" class="gq-loading {size === 'lg' ? 'h-10' : 'h-4'} w-auto shrink-0" aria-hidden="true">
		<path class="fill-[#F0B323]" d="M27 56.5 51.5 94H2.6L27 56.5Z" />
		<path class="fill-[#17493A] dark:fill-[#3A7C67]" d="M41 35.1 79.5 94H56.5L29.5 52.7L41 35.1Z" />
		<path class="fill-[#70A095]" d="M60 6 117.4 94H84.5L43.5 31.2Z" />
	</svg>
	<span>{label}</span>
</div>

<style>
	.gq-loading path {
		animation: gq-band 1.2s ease-in-out infinite;
	}
	.gq-loading path:nth-child(2) {
		animation-delay: 0.15s;
	}
	.gq-loading path:nth-child(3) {
		animation-delay: 0.3s;
	}
	@keyframes gq-band {
		0%,
		100% {
			opacity: 0.25;
		}
		40% {
			opacity: 1;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.gq-loading path {
			animation: none;
		}
	}
</style>
