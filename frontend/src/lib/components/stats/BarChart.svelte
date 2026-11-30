<script lang="ts">
	import type { StatsPoint } from '#lib/api.js';
	import { aidBase, aidTip, barInset, niceScale, tickFormatFor, type DrawFn } from '#lib/charts/plot.js';
	import PlotFigure from '#lib/components/charts/PlotFigure.svelte';

	interface Props {
		data: StatsPoint[];
		/** Which chart series color (1–4) the columns use */
		series?: 1 | 2 | 3 | 4;
		/** What a count counts, e.g. "requests" */
		label?: string;
		/** Accessible name; the card around the chart shows its visible title */
		title: string;
		/** A second series stacked under `data`, e.g. requests from earlier versions */
		earlier?: StatsPoint[];
		/** Legend name for `earlier`, and for `data` when both are shown */
		earlierLabel?: string;
		currentLabel?: string;
		/** A period (in the chart's own date format) to mark with a dashed line */
		cutover?: string | null;
		cutoverLabel?: string;
		/** Draw a daily series (dates as YYYY-MM-DD) as an area, so years of days fit */
		area?: boolean;
		/** With `area`: also draw a line for the trailing average over this many days */
		average?: number;
	}

	let {
		data: current,
		series = 1,
		label = 'items',
		title,
		earlier = [],
		earlierLabel = 'Earlier',
		currentLabel = 'Current',
		cutover = null,
		cutoverLabel = '',
		area = false,
		average = 1
	}: Props = $props();

	const stacked = $derived(earlier.length > 0);

	// One point per period with both parts, so totals, the tip and the table
	// line up whether or not the earlier series is shown.
	type Point = StatsPoint & { current: number; earlier: number };
	const data = $derived.by<Point[]>(() => {
		const byDate = new Map<string, Point>();
		const at = (date: string) => {
			let p = byDate.get(date);
			if (!p) byDate.set(date, (p = { date, count: 0, current: 0, earlier: 0 }));
			return p;
		};
		for (const d of current) { const p = at(d.date); p.current += d.count; p.count += d.count; }
		for (const d of earlier) { const p = at(d.date); p.earlier += d.count; p.count += d.count; }
		return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
	});

	const MARGIN_LEFT = 52;
	const MARGIN_RIGHT = 12;

	const utcDay = (date: string) => new Date(`${date}T00:00:00Z`);

	// For the area: every day from the first to the last, with zeros for days
	// that have none, so the area drops to the axis instead of bridging gaps.
	type DayPoint = Point & { at: Date; avg: number };
	const days = $derived.by<DayPoint[]>(() => {
		if (!area || data.length < 2) return [];
		const byDate = new Map(data.map((d) => [d.date, d]));
		const out: DayPoint[] = [];
		const end = utcDay(data[data.length - 1].date);
		for (const at = utcDay(data[0].date); at <= end; at.setUTCDate(at.getUTCDate() + 1)) {
			const date = at.toISOString().slice(0, 10);
			const p = byDate.get(date) ?? { date, count: 0, current: 0, earlier: 0 };
			out.push({ ...p, at: new Date(at), avg: p.count });
		}
		// Trailing average: each day with the days before it, fewer at the start
		if (average > 1) {
			let sum = 0;
			out.forEach((d, i) => {
				sum += d.count;
				if (i >= average) sum -= out[i - average].count;
				d.avg = sum / Math.min(i + 1, average);
			});
		}
		return out;
	});

	const tipTitle = (d: Point) =>
		stacked && d.earlier && d.current
			? `${d.date}\n${d.count.toLocaleString()} ${label}\n${d.current.toLocaleString()} ${currentLabel.toLowerCase()}, ${d.earlier.toLocaleString()} ${earlierLabel.toLowerCase()}`
			: `${d.date}\n${d.count.toLocaleString()} ${label}`;

	const describe = () => {
		const peak = data.reduce((a, d) => (d.count > a.count ? d : a));
		const total = data.reduce((a, d) => a + d.count, 0);
		return `${total.toLocaleString()} ${label} across ${data.length} periods, peaking at ${peak.count.toLocaleString()} on ${peak.date}.`;
	};

	const averaged = $derived(average > 1);
	const avgTitle = (d: DayPoint) =>
		`${tipTitle(d)}\n${d.avg.toLocaleString(undefined, { maximumFractionDigits: 1 })} a day, ${average}-day average`;

	const drawArea: DrawFn = ({ Plot, t, width }) => {
		// Over years of days, a few very busy ones would flatten everything else, so when the busiest
		// is more than twice the 95th percentile, the axis stops there (or at the
		// highest average, if that's higher) and those days are cut off.
		const counts = days.map((d) => d.count).sort((a, b) => a - b);
		const highest = counts[counts.length - 1];
		const p95 = counts[Math.min(counts.length - 1, Math.floor(counts.length * 0.95))];
		const cap = Math.max(p95, averaged ? Math.max(...days.map((d) => d.avg)) : 0);
		const capped = averaged && highest > cap * 2;
		const y = niceScale(0, Math.max(1, capped ? cap : highest), 4);
		const top = y.domain[1];
		const yLabel = [
			averaged ? `Line: ${average}-day average` : '',
			capped ? `days over ${top.toLocaleString()} cut off` : ''
		]
			.filter(Boolean)
			.join(' · ');
		const parts = stacked
			? days.flatMap((d) => [
					{ at: d.at, count: d.earlier, source: earlierLabel },
					{ at: d.at, count: d.current, source: currentLabel }
				])
			: days.map((d) => ({ at: d.at, count: d.count, source: currentLabel }));
		const cut = cutover ? utcDay(cutover) : null;
		const showCutover = cut != null && cut >= days[0].at && cut <= days[days.length - 1].at;
		const labelLeft = showCutover && cut!.getTime() - +days[0].at > (+days[days.length - 1].at - +days[0].at) / 2;

		return Plot.plot({
			...aidBase(t, width, 300),
			marginTop: yLabel ? 28 : 16,
			marginLeft: MARGIN_LEFT,
			marginRight: MARGIN_RIGHT,
			marginBottom: 32,
			ariaLabel: title,
			ariaDescription: describe() + (averaged ? ` A line shows the ${average}-day average.` : ''),
			x: { type: 'utc', tickSize: 0, label: null },
			y: {
				domain: y.domain,
				ticks: y.ticks,
				tickFormat: tickFormatFor(y.ticks),
				tickSize: 0,
				label: yLabel || null,
				labelAnchor: 'top',
				labelArrow: 'none'
			},
			color: {
				domain: [earlierLabel, currentLabel],
				range: [t.series[series % 4], t.series[series - 1]],
				legend: stacked
			},
			marks: [
				Plot.gridY(y.ticks.slice(1), { stroke: t.grid, strokeOpacity: 1 }),
				Plot.areaY(parts, { x: 'at', y: 'count', fill: 'source', order: [earlierLabel, currentLabel], clip: true }),
				...(averaged ? [Plot.lineY(days, { x: 'at', y: 'avg', stroke: t.axis, strokeWidth: 1.5 })] : []),
				Plot.ruleY([0], { stroke: t.axis }),
				...(showCutover
					? [
							Plot.ruleX([cut], { stroke: t.axis, strokeDasharray: '4,3', strokeWidth: 1.5 }),
							Plot.text([cut], {
								x: (d: Date) => d,
								frameAnchor: 'top',
								textAnchor: labelLeft ? 'end' : 'start',
								dx: labelLeft ? -6 : 6,
								dy: 2,
								text: () => cutoverLabel,
								fill: t.mutedForeground
							})
						]
					: []),
				Plot.tip(days, Plot.pointerX({ x: 'at', y: (d: DayPoint) => Math.min(d.count, top), title: averaged ? avgTitle : tipTitle, ...aidTip(t) }))
			]
		});
	};

	const drawBars: DrawFn = ({ Plot, t, width }) => {
		const counts = data.map((d) => d.count);
		const y = niceScale(0, Math.max(1, ...counts), 4);
		const band = (width - MARGIN_LEFT - MARGIN_RIGHT) / data.length;
		const inset = barInset(band);
		// Very narrow columns (a year of days) drop the edge and rounding, which would otherwise swamp the fill
		const narrow = band - inset * 2 < 6;
		const labelEvery = Math.max(1, Math.ceil(data.length / 12));
		const crowded = band * labelEvery < 72;
		// Stacked bars: earlier first (at the bottom), then current
		const parts = stacked
			? data.flatMap((d) => [
					{ date: d.date, count: d.earlier, source: earlierLabel },
					{ date: d.date, count: d.current, source: currentLabel }
				])
			: data.map((d) => ({ date: d.date, count: d.count, source: currentLabel }));
		const cutoverAt = cutover == null ? -1 : data.findIndex((d) => d.date === cutover);
		const showCutover = cutoverAt >= 0;
		// Label on whichever side of the line has room
		const labelLeft = cutoverAt > data.length / 2;

		return Plot.plot({
			...aidBase(t, width, 300),
			marginTop: 16,
			marginLeft: MARGIN_LEFT,
			marginRight: MARGIN_RIGHT,
			marginBottom: crowded ? 64 : 32,
			ariaLabel: title,
			ariaDescription: describe(),
			x: {
				domain: data.map((d) => d.date),
				padding: 0,
				ticks: data.filter((_, i) => i % labelEvery === 0).map((d) => d.date),
				tickSize: 0,
				tickRotate: crowded ? -35 : 0,
				label: null
			},
			y: { domain: y.domain, ticks: y.ticks, tickFormat: tickFormatFor(y.ticks), tickSize: 0, label: null },
			color: {
				domain: [earlierLabel, currentLabel],
				range: [t.series[series % 4], t.series[series - 1]],
				legend: stacked
			},
			marks: [
				Plot.gridY(y.ticks.slice(1), { stroke: t.grid, strokeOpacity: 1 }),
				Plot.barY(parts, {
					x: 'date',
					y: 'count',
					fill: 'source',
					order: [earlierLabel, currentLabel],
					insetLeft: Math.max(inset, narrow ? 0.25 : 0.5),
					insetRight: Math.max(inset, narrow ? 0.25 : 0.5),
					...(narrow ? {} : { stroke: t.edge, strokeWidth: 1, ry2: 4 })
				}),
				Plot.ruleY([0], { stroke: t.axis }),
				...(showCutover
					? [
							Plot.ruleX([cutover], { stroke: t.axis, strokeDasharray: '4,3', strokeWidth: 1.5 }),
							Plot.text([cutover], {
								x: (d: string) => d,
								frameAnchor: 'top',
								textAnchor: labelLeft ? 'end' : 'start',
								dx: labelLeft ? -6 : 6,
								dy: 2,
								text: () => cutoverLabel,
								fill: t.mutedForeground
							})
						]
					: []),
				Plot.tip(
					data,
					Plot.pointerX({
						x: 'date',
						y: 'count',
						title: tipTitle,
						...aidTip(t)
					})
				)
			]
		});
	};

	let table = $derived({
		columns: [
			{ key: 'date', label: 'Date' },
			...(stacked
				? [
						{ key: 'current', label: currentLabel, numeric: true },
						{ key: 'earlier', label: earlierLabel, numeric: true }
					]
				: []),
			{ key: 'count', label: label.charAt(0).toUpperCase() + label.slice(1), numeric: true }
		],
		rows: data.map((d) => ({ ...d }))
	});
</script>

{#if data.length === 0}
	<div class="flex h-72 items-center justify-center text-sm text-muted-foreground">
		No data for this selection.
	</div>
{:else}
	<PlotFigure {title} titleHidden draw={days.length > 0 ? drawArea : drawBars} {table} />
{/if}
