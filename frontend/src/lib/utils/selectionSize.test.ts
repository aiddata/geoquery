import { describe, expect, test } from 'bun:test';
import type { FCRef } from '#lib/stores/selection.js';
import { coverageKey, coverageQuery, selectionCoverageQuery, selectionFeatureCount } from './selectionSize';

const fc = (id: number, feature_count?: number | null): FCRef => ({
	id,
	name: `fc${id}`,
	title: null,
	short_name: null,
	feature_count
});

describe('selectionFeatureCount', () => {
	test('nothing selected holds no features', () => {
		expect(selectionFeatureCount(null)).toBe(0);
	});

	test('adds up the boundary sets', () => {
		const sel = { mode: 'multi' as const, fcs: [fc(1, 1200), fc(2, 340)], resolvedFeatureIds: [] };
		expect(selectionFeatureCount(sel)).toBe(1540);
	});

	test('a whole single set is its count; clicked features are just those', () => {
		expect(selectionFeatureCount({ mode: 'single', fc: fc(1, 500), featureIds: [], resolvedFeatureIds: [] })).toBe(500);
		expect(selectionFeatureCount({ mode: 'single', fc: fc(1, 500), featureIds: [7, 8], resolvedFeatureIds: [] })).toBe(2);
	});

	test('unknown when any set has no count', () => {
		const sel = { mode: 'multi' as const, fcs: [fc(1, 1200), fc(2)], resolvedFeatureIds: [] };
		expect(selectionFeatureCount(sel)).toBeNull();
		expect(selectionFeatureCount({ mode: 'single', fc: fc(1, null), featureIds: [], resolvedFeatureIds: [] })).toBeNull();
	});
});

describe('coverageQuery', () => {
	test('whole sets are asked about by id alone', () => {
		expect(coverageQuery([1, 2])).toEqual({ fcIds: [1, 2] });
		expect(coverageQuery([1])).toEqual({ fcIds: [1] });
		expect(selectionCoverageQuery({ mode: 'multi', fcs: [fc(1), fc(2)], resolvedFeatureIds: [9] })).toEqual({ fcIds: [1, 2] });
	});

	test('features clicked in one set are sent', () => {
		expect(coverageQuery([1], [7, 8])).toEqual({ fcIds: [1], featureIds: [7, 8] });
		expect(selectionCoverageQuery({ mode: 'single', fc: fc(1), featureIds: [7], resolvedFeatureIds: [] })).toEqual({ fcIds: [1], featureIds: [7] });
	});

	test('nothing selected, nothing to ask', () => {
		expect(coverageQuery([])).toBeNull();
		expect(selectionCoverageQuery(null)).toBeNull();
	});

	test('keys tell a whole set from part of it', () => {
		expect(coverageKey(coverageQuery([1]))).not.toBe(coverageKey(coverageQuery([1], [7])));
		expect(coverageKey(coverageQuery([1, 2]))).toBe(coverageKey({ fcIds: [1, 2] }));
		expect(coverageKey(null)).toBe('');
	});
});
