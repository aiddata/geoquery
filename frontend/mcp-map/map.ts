export function quantileBreaks(values: number[], n: number): number[] {
	const sorted = [...values].sort((a, b) => a - b);
	if (!sorted.length) return [];
	if (sorted[0] === sorted[sorted.length - 1]) return Array.from({ length: n + 1 }, () => sorted[0]);
	const breaks = [sorted[0]];
	for (let i = 1; i <= n; i++) breaks.push(sorted[Math.round((i / n) * (sorted.length - 1))]);
	return breaks;
}

export function equalBreaks(values: number[], n: number): number[] {
	if (!values.length) return [];
	const min = Math.min(...values);
	const max = Math.max(...values);
	const step = (max - min) / n;
	return Array.from({ length: n + 1 }, (_, i) => min + i * step);
}

export type TrackColumn = {
	name: string;
	label: string;
	track?: string | null;
	temporal?: string | null;
	dataset_title?: string | null;
	partial?: boolean;
};

/** One measure over time: what the measure picker lists and the year slider moves along. */
export type Track = { key: string; label: string; partial: boolean; columns: TrackColumn[] };

const byPeriod = (a: TrackColumn, b: TrackColumn) =>
	(a.temporal ?? '').localeCompare(b.temporal ?? '', undefined, { numeric: true });

/**
 * Columns grouped by measure, in the order the measures first appear, each
 * measure's periods in time order. Labels name the dataset too only when the
 * selection has more than one.
 */
export function buildTracks(columns: TrackColumn[]): Track[] {
	const tracks = new Map<string, TrackColumn[]>();
	for (const column of columns) {
		const key = column.track || column.name;
		tracks.set(key, [...(tracks.get(key) ?? []), column]);
	}
	const datasets = new Set(columns.map((column) => column.dataset_title ?? ''));
	return [...tracks].map(([key, members]) => {
		const first = members[0];
		const label = datasets.size > 1 && first.dataset_title ? `${first.dataset_title} · ${first.label}` : first.label;
		return { key, label, partial: members.some((column) => column.partial), columns: [...members].sort(byPeriod) };
	});
}

/** In ``track``, the column for ``period`` if it has one, else its latest. */
export function columnForPeriod(track: Track, period: string | null | undefined): TrackColumn {
	return track.columns.find((column) => period && column.temporal === period) ?? track.columns[track.columns.length - 1];
}
