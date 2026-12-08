import { describe, expect, test } from 'bun:test';
import { requestContents, sameContents, type RequestContentsInput } from './submittedRequest';
import type { RequestDataset } from '../api';

const ntl: RequestDataset = { datasetName: 'viirs_ntl', datasetType: 'raster', extractTypes: ['mean'], resources: ['2020'] };
const base: RequestContentsInput = { datasets: [ntl], fcIds: [12], featureIds: [5, 7] };
const same = (a: RequestContentsInput, b: RequestContentsInput) => sameContents(requestContents(a), requestContents(b));

describe('requestContents', () => {
	test('the same selection is the same request', () => {
		expect(same(base, { ...base, datasets: [{ ...ntl }] })).toBe(true);
	});

	test('the order things were picked in does not matter', () => {
		expect(same(base, { ...base, featureIds: [7, 5] })).toBe(true);
		expect(same({ ...base, fcIds: [11, 12], featureIds: [] }, { ...base, fcIds: [12, 11], featureIds: [] })).toBe(true);
	});

	test('changing the boundaries makes a new request', () => {
		expect(same(base, { ...base, featureIds: [5] })).toBe(false);
		expect(same(base, { ...base, featureIds: [] })).toBe(false);
		expect(same(base, { ...base, fcIds: [13] })).toBe(false);
	});

	test('changing the data makes a new request', () => {
		expect(same(base, { ...base, datasets: [{ ...ntl, resources: ['2021'] }] })).toBe(false);
		expect(same(base, { ...base, datasets: [{ ...ntl, extractTypes: ['sum'] }] })).toBe(false);
		expect(same(base, { ...base, datasets: [] })).toBe(false);
		expect(same(base, { ...base, datasets: [ntl, { datasetName: 'dmsp', datasetType: 'raster' }] })).toBe(false);
	});

	test('a custom boundary is the same while its features and operations are', () => {
		const features = { type: 'FeatureCollection', features: [] };
		const custom = { features, operations: [], fileName: 'districts.geojson', featureCount: 3 };
		const withCustom = { ...base, fcIds: [], featureIds: [], custom };
		expect(same(withCustom, { ...withCustom, custom: { ...custom } })).toBe(true);
		// A new upload or re-applied operations replace the features
		expect(same(withCustom, { ...withCustom, custom: { ...custom, features: { ...features } } })).toBe(false);
		expect(same(withCustom, { ...withCustom, custom: { ...custom, operations: [{ type: 'union', params: {} }] } })).toBe(false);
		expect(same(withCustom, base)).toBe(false);
	});
});
