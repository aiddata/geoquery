import { describe, expect, test } from 'bun:test';
import type { ChartCard } from '#lib/components/viz/chartTypes.js';
import { centeredBreaks, DIVERGING_DEFAULT, isDiverging } from '../viz';
import { withoutColumns } from './selectionColumns';

describe('centered breaks', () => {
	test('equal steps either side of zero, as wide as the largest change', () => {
		expect(centeredBreaks([-2, 1], 5).map((b) => +b.toFixed(6))).toEqual([-2, -1.2, -0.4, 0.4, 1.2, 2]);
		expect(centeredBreaks([0, 0], 5)[0]).toBe(-1);
	});

	test('diverging palettes', () => {
		expect(isDiverging('RdBu')).toBe(true);
		expect(isDiverging('PuOr')).toBe(true);
		expect(isDiverging('BrBG')).toBe(true);
		expect(isDiverging('YlGn')).toBe(false);
		expect(DIVERGING_DEFAULT).toBe('RdBu');
	});
});

describe('withoutColumns', () => {
	const cards: ChartCard[] = [
		{ id: '1', type: 'histogram', column: 'x' },
		{ id: '2', type: 'scatter', xCol: 'a', yCol: 'x' },
		{ id: '3', type: 'time_series', datasetKey: 'd', columns: ['x', 'y'], aggregateMode: 'all' },
		{ id: '4', type: 'correlation', columns: ['x'] },
		{ id: '5', type: 'histogram', column: 'y' }
	];
	test('drops cards and series that use a dropped column', () => {
		expect(withoutColumns(cards, (c) => c === 'x')).toEqual([
			{ id: '3', type: 'time_series', datasetKey: 'd', columns: ['y'], aggregateMode: 'all' },
			{ id: '5', type: 'histogram', column: 'y' }
		]);
	});
});
