import { describe, expect, test } from 'bun:test';
import { boundaryTileUrl, multiBoundaryTileUrl } from './api';

describe('boundary tile URLs', () => {
	test('ask for polygons only when told to', () => {
		expect(boundaryTileUrl('gB_USA_ADM1')).toBe('/api/features/tiles/gB_USA_ADM1/{z}/{x}/{y}.mvt');
		expect(boundaryTileUrl('gB_USA_ADM1', { shapes: true })).toBe(
			'/api/features/tiles/gB_USA_ADM1/{z}/{x}/{y}.mvt?shapes=1'
		);
	});

	test('the multi URL keeps its sorted ids and adds shapes after them', () => {
		expect(multiBoundaryTileUrl([3, 1, 3])).toBe('/api/features/multitiles/{z}/{x}/{y}.mvt?fc=1,3');
		expect(multiBoundaryTileUrl([3, 1], { shapes: true })).toBe(
			'/api/features/multitiles/{z}/{x}/{y}.mvt?fc=1,3&shapes=1'
		);
	});
});
