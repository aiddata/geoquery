import { describe, expect, test } from 'bun:test';
import { buildTracks, columnForPeriod, equalBreaks, quantileBreaks } from './map';

describe('MCP map helpers', () => {
	test('computes classifications', () => {
		expect(equalBreaks([0, 10], 2)).toEqual([0, 5, 10]);
		expect(quantileBreaks([1, 2, 3, 4, 5], 2)).toEqual([1, 3, 5]);
	});

	test('groups columns into one track per measure, periods in time order', () => {
		const tracks = buildTracks([
			{ name: 'pop_2010.mean', label: 'Average', track: 'pop.mean', temporal: '2010' },
			{ name: 'pop_2010.sum', label: 'Total', track: 'pop.sum', temporal: '2010' },
			{ name: 'pop_2005.mean', label: 'Average', track: 'pop.mean', temporal: '2005' },
			{ name: 'pop_2005.sum', label: 'Total', track: 'pop.sum', temporal: '2005', partial: true }
		]);
		expect(tracks.map((track) => track.label)).toEqual(['Average', 'Total']);
		expect(tracks[0].columns.map((column) => column.temporal)).toEqual(['2005', '2010']);
		expect(tracks.map((track) => track.partial)).toEqual([false, true]);
	});

	test('orders periods numerically, not as text', () => {
		const [track] = buildTracks([
			{ name: 'a_2010.mean', label: 'Average', track: 'a.mean', temporal: '2010' },
			{ name: 'a_990.mean', label: 'Average', track: 'a.mean', temporal: '990' }
		]);
		expect(track.columns.map((column) => column.temporal)).toEqual(['990', '2010']);
	});

	test('names the dataset only when there is more than one', () => {
		const tracks = buildTracks([
			{ name: 'a_2000.mean', label: 'Average', track: 'a.mean', temporal: '2000', dataset_title: 'Lights' },
			{ name: 'b_2000.mean', label: 'Average', track: 'b.mean', temporal: '2000', dataset_title: 'Rain' }
		]);
		expect(tracks.map((track) => track.label)).toEqual(['Lights · Average', 'Rain · Average']);
	});

	test('a column without a track is its own measure', () => {
		const tracks = buildTracks([{ name: '~[a] - [b]', label: '[a] - [b]' }]);
		expect(tracks).toHaveLength(1);
		expect(tracks[0].key).toBe('~[a] - [b]');
	});

	test('switching measure keeps the period when it can', () => {
		const [track] = buildTracks([
			{ name: 'a_2000.mean', label: 'Average', track: 'a.mean', temporal: '2000' },
			{ name: 'a_2010.mean', label: 'Average', track: 'a.mean', temporal: '2010' }
		]);
		expect(columnForPeriod(track, '2000').name).toBe('a_2000.mean');
		expect(columnForPeriod(track, '1990').name).toBe('a_2010.mean');
	});
});
