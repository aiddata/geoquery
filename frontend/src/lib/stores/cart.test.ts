import { beforeEach, describe, expect, test } from 'bun:test';
import { get } from 'svelte/store';
import { cart, type CartItem } from './cart';

const G = (dims: Record<string, string>) => ({ name: 'wp', title: 'WorldPop', size: 4, dimensions: dims });
const item = (datasetName: string, extra: Partial<CartItem> = {}): CartItem => ({
	customName: datasetName, datasetName, datasetTitle: datasetName, datasetType: 'raster',
	processingClass: 'zonal_stats', extractTypes: ['sum'], ...extra
});

beforeEach(() => cart.clear());

describe('setGroupItems', () => {
	test('replaces the group in place', () => {
		cart.setItems([item('a'), item('wp_f0', { group: G({ Sex: 'Female' }) }), item('b'), item('wp_m0', { group: G({ Sex: 'Male' }) })]);
		cart.setGroupItems('wp', [item('wp_m0', { group: G({ Sex: 'Male' }) }), item('wp_m1', { group: G({ Sex: 'Male' }) })]);
		expect(get(cart).map((i) => i.datasetName)).toEqual(['a', 'wp_m0', 'wp_m1', 'b']);
	});
	test('replaces an untagged copy of a member too', () => {
		cart.setItems([item('wp_f0')]);
		cart.setGroupItems('wp', [item('wp_f0', { group: G({ Sex: 'Female' }) })]);
		expect(get(cart)).toHaveLength(1);
		expect(get(cart)[0].group?.name).toBe('wp');
	});
	test('appends a new group and removes an emptied one', () => {
		cart.setItems([item('a')]);
		cart.setGroupItems('wp', [item('wp_f0', { group: G({ Sex: 'Female' }) })]);
		expect(get(cart).map((i) => i.datasetName)).toEqual(['a', 'wp_f0']);
		cart.setGroupItems('wp', []);
		expect(get(cart).map((i) => i.datasetName)).toEqual(['a']);
	});
});

const emissions = () => {
	let n = 0;
	const unsub = cart.subscribe(() => n++);
	n = 0; // ignore the initial call
	return { count: () => n, unsub };
};

describe('setGroupItems edge cases', () => {
	test('leaves a member feature item, other groups and unrelated untagged members in place', () => {
		const feature = item('wp_f0', { kwargs: { outcome: 'count' } });
		const other = item('x1', { group: { name: 'other', title: 'O', size: 2, dimensions: {} } });
		const untagged = item('wp_f1');
		cart.setItems([feature, other, untagged]);
		cart.setGroupItems('wp', [item('wp_f0', { group: G({ Sex: 'Female' }) })]);
		expect(get(cart).map((i) => i.datasetName)).toEqual(['wp_f0', 'x1', 'wp_f1', 'wp_f0']);
		expect(get(cart)[0].kwargs).toEqual({ outcome: 'count' });
		expect(get(cart)[3].group?.name).toBe('wp');
	});
	test('no-op calls do not emit', () => {
		cart.setItems([item('a')]);
		const e = emissions();
		cart.setGroupItems('wp', []);
		expect(e.count()).toBe(0);
		e.unsub();
	});
});

describe('tagGroups', () => {
	test('refreshes stale tags', () => {
		cart.setItems([item('wp_f0', { group: { ...G({ Sex: 'Female' }), size: 2, title: 'Old' } })]);
		cart.tagGroups(new Map([['wp_f0', G({ Sex: 'Female' })]]));
		expect(get(cart)[0].group).toEqual(G({ Sex: 'Female' }));
	});
	test('nothing to change does not emit', () => {
		cart.setItems([item('wp_f0', { group: G({ Sex: 'Female' }) }), item('a')]);
		const e = emissions();
		cart.tagGroups(new Map([['wp_f0', G({ Sex: 'Female' })]]));
		expect(e.count()).toBe(0);
		e.unsub();
	});
	test('tags untagged raster members only', () => {
		const featureItem = item('wp_f0', { kwargs: { outcome: 'count' } });
		cart.setItems([item('wp_f0'), featureItem, item('a')]);
		cart.tagGroups(new Map([['wp_f0', G({ Sex: 'Female' })]]));
		const [raster, feature, other] = get(cart);
		expect(raster.group?.name).toBe('wp');
		expect(feature.group).toBeUndefined();
		expect(other.group).toBeUndefined();
	});
});
