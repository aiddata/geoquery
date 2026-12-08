<script lang="ts">
	import { onMount } from 'svelte';
	import { PERU_POPULATION, signedPct } from './examples.js';

	// The map in the example assistant conversation: a still choropleth of
	// PERU_POPULATION, coloured with the diverging `div` ramp (layout.css) in
	// five classes split at `breaks`. No basemap and no zoom; hovering a
	// province names it. MapLibre and the GeoJSON load after the page does.
	const { breaks, bounds, dataUrl, mapLabel } = PERU_POPULATION;

	let container: HTMLDivElement;

	onMount(() => {
		let map: import('maplibre-gl').Map | undefined;
		let cancelled = false;

		(async () => {
			const [maplibregl, data] = await Promise.all([
				import('maplibre-gl'),
				fetch(dataUrl).then((r) => r.json()),
				import('#lib/map/maplibreWorker.js'),
				import('maplibre-gl/dist/maplibre-gl.css')
			]);
			if (cancelled) return;

			const css = getComputedStyle(container);
			const token = (name: string) => css.getPropertyValue(name).trim();
			const ramp = [1, 2, 3, 4, 5].map((i) => token(`--div-${i}`));
			const [b1, b2, b3, b4] = breaks;

			map = new maplibregl.Map({
				container,
				style: { version: 8, sources: {}, layers: [] },
				bounds,
				fitBoundsOptions: { padding: 8 },
				attributionControl: false,
				scrollZoom: false,
				dragRotate: false,
				touchZoomRotate: false,
				doubleClickZoom: false,
				keyboard: false
			});
			const m = map;

			m.on('load', () => {
				m.addSource('areas', { type: 'geojson', data });
				m.addLayer({
					id: 'fill',
					type: 'fill',
					source: 'areas',
					paint: {
						'fill-color': ['step', ['get', 'pct'], ramp[0], b1, ramp[1], b2, ramp[2], b3, ramp[3], b4, ramp[4]]
					}
				});
				m.addLayer({
					id: 'edges',
					type: 'line',
					source: 'areas',
					paint: { 'line-color': token('--chart-axis'), 'line-width': 0.4 }
				});
				m.addLayer({
					id: 'hover',
					type: 'line',
					source: 'areas',
					filter: ['==', ['get', 'name'], ''],
					paint: { 'line-color': token('--foreground'), 'line-width': 1.5 }
				});
			});

			const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 8 });
			m.on('mousemove', 'fill', (e) => {
				const f = e.features?.[0];
				if (!f) return;
				m.setFilter('hover', ['==', ['get', 'name'], f.properties.name]);
				popup
					.setLngLat(e.lngLat)
					.setHTML(`<strong>${f.properties.name}</strong><br>${signedPct(f.properties.pct)} since 2000`)
					.addTo(m);
			});
			m.on('mouseleave', 'fill', () => {
				m.setFilter('hover', ['==', ['get', 'name'], '']);
				popup.remove();
			});
		})();

		return () => {
			cancelled = true;
			map?.remove();
		};
	});
</script>

<div bind:this={container} class="h-72 w-full" role="img" aria-label={mapLabel}></div>
<div
	class="flex items-start gap-2 border-t bg-card px-3 pt-2 pb-1 font-ui text-xs font-bold text-muted-foreground tabular-nums"
>
	<span class="leading-[0.625rem]">{signedPct(PERU_POPULATION.min)}</span>
	<span class="relative flex-1 pb-4">
		<span class="flex">
			{#each [1, 2, 3, 4, 5] as i (i)}
				<span class="h-2.5 flex-1" style:background="var(--div-{i})"></span>
			{/each}
		</span>
		{#each breaks as b, i (b)}
			<span class="absolute top-3 -translate-x-1/2" style:left="{(i + 1) * 20}%">
				{b > 0 ? '+' : b < 0 ? '−' : ''}{Math.abs(b)}
			</span>
		{/each}
	</span>
	<span class="leading-[0.625rem]">{signedPct(PERU_POPULATION.max)}</span>
</div>
