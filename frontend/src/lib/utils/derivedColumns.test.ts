import { describe, expect, test } from 'bun:test';
import type { SelectionLayer, SelectionPayload } from '#lib/api.js';
import {
	FIXED_PERIOD,
	changeColumn,
	changeValue,
	countIndexValues,
	dependsOnIndex,
	indexColumn,
	indexLayer,
	indexLayerKey,
	indexPeriods,
	inputsOf,
	parseDerived,
	realInputs,
	usedLetters,
	withDerived,
	type IndexDef
} from './derivedColumns';

const lightning: SelectionLayer = {
	key: '0:wglc', dataset: 'wglc', version: null, title: 'Lightning',
	measures: [{ key: 'mean', description: '' }],
	periods: [{ key: 'wglc_2010', label: '2010' }, { key: 'wglc_2015', label: '2015' }, { key: 'wglc_2020', label: '2020' }],
	cells: { mean: { wglc_2010: 'wglc_2010.mean', wglc_2015: 'wglc_2015.mean', wglc_2020: 'wglc_2020.mean' } }
};
const ndvi: SelectionLayer = {
	key: '1:ndvi', dataset: 'ndvi', version: null, title: 'NDVI',
	measures: [{ key: 'max', description: '' }],
	periods: [{ key: 'ndvi_2015', label: '2015' }, { key: 'ndvi_2020', label: '2020' }],
	cells: { max: { ndvi_2015: 'ndvi_2015.max', ndvi_2020: 'ndvi_2020.max' } }
};
const pop: SelectionLayer = {
	key: '2:pop', dataset: 'pop', version: null, title: 'Population',
	measures: [{ key: 'sum', description: '' }],
	periods: [{ key: 'pop_2020', label: '2020' }],
	cells: { sum: { pop_2020: 'pop_2020.sum' } }
};
const layers = [lightning, ndvi, pop];

const perNdvi: IndexDef = {
	id: 'ix1', name: 'Lightning per NDVI', formula: 'A / B',
	terms: { A: { layer: '0:wglc', measure: 'mean', period: null }, B: { layer: '1:ndvi', measure: 'max', period: null } }
};
const perPerson: IndexDef = {
	id: 'ix2', name: 'Lightning per person', formula: 'A / C * 1000',
	terms: {
		A: { layer: '0:wglc', measure: 'mean', period: 'wglc_2020' },
		B: { layer: '1:ndvi', measure: 'max', period: 'ndvi_2020' },
		C: { layer: '2:pop', measure: 'sum', period: 'pop_2020' }
	}
};

const real = ['wglc_2010.mean', 'wglc_2015.mean', 'wglc_2020.mean', 'ndvi_2015.max', 'ndvi_2020.max', 'pop_2020.sum'];
function payload(features: SelectionPayload['features']): SelectionPayload {
	return {
		fc_names: ['adm2'], columns: [...real], col_groups: { Lightning: real.slice(0, 3) }, col_descriptions: {},
		col_dataset_titles: {}, col_temporal: {}, features, bbox: null, unavailable: [],
		progress: { total: 1, done: 1, failed: 0, pending: 0 },
		col_progress: Object.fromEntries(real.map((c, i) => [c, { total: 10, done: 10 - i, failed: 0 }])),
		computing: false, warnings: [], layers
	};
}

describe('derived column ids', () => {
	test('round-trip, whatever the parts contain', () => {
		const col = changeColumn('~idxlayer~x', 'a.b:c', 'p~1', 'p.2', 'pct');
		expect(parseDerived(col)).toEqual({ kind: 'chg', layer: '~idxlayer~x', measure: 'a.b:c', from: 'p~1', to: 'p.2', mode: 'pct' });
		expect(col.split('.').slice(1).join('.')).toBe('percent_change');
		expect(parseDerived(changeColumn('0:wglc', 'mean', 'wglc_2010', 'wglc_2020', 'diff'))?.kind).toBe('chg');
		expect(parseDerived(indexColumn('ix1', '2020'))).toEqual({ kind: 'idx', id: 'ix1', period: '2020' });
		expect(indexColumn('ix1', '2020').split('.').slice(1).join('.')).toBe('index');
		expect(parseDerived('wglc_2010.mean')).toBeNull();
		expect(parseDerived('~nonsense')).toBeNull();
	});

	test('columns built on an index', () => {
		expect(dependsOnIndex(indexColumn('ix1', '2020'), 'ix1')).toBe(true);
		expect(dependsOnIndex(changeColumn(indexLayerKey('ix1'), 'index', '2015', '2020', 'diff'), 'ix1')).toBe(true);
		expect(dependsOnIndex(indexColumn('ix2', '2020'), 'ix1')).toBe(false);
		expect(dependsOnIndex('wglc_2010.mean', 'ix1')).toBe(false);
	});
});

describe('indices', () => {
	test('periods are the years every Same-year term has, by label', () => {
		expect(indexPeriods(perNdvi, layers)).toEqual([{ key: '2015', label: '2015' }, { key: '2020', label: '2020' }]);
		expect(indexPeriods(perPerson, layers)).toEqual([{ key: FIXED_PERIOD, label: 'One value' }]);
	});

	test('used letters ignore unused terms', () => {
		expect(usedLetters(perPerson)).toEqual(['A', 'C']);
		expect(usedLetters({ ...perNdvi, formula: 'A +' })).toEqual([]);
	});

	test('an index is a layer', () => {
		const layer = indexLayer(perNdvi, layers);
		expect(layer.key).toBe(indexLayerKey('ix1'));
		expect(layer.title).toBe('Lightning per NDVI');
		expect(layer.measures).toEqual([{ key: 'index', description: 'Lightning per NDVI' }]);
		expect(layer.cells.index).toEqual({ '2015': indexColumn('ix1', '2015'), '2020': indexColumn('ix1', '2020') });
	});

	test('inputs', () => {
		expect(inputsOf(indexColumn('ix1', '2020'), layers, [perNdvi])).toEqual(['wglc_2020.mean', 'ndvi_2020.max']);
		expect(inputsOf(indexColumn('ix2', FIXED_PERIOD), layers, [perPerson])).toEqual(['wglc_2020.mean', 'pop_2020.sum']);
		expect(inputsOf(changeColumn('0:wglc', 'mean', 'wglc_2010', 'wglc_2020', 'diff'), layers, [])).toEqual([
			'wglc_2010.mean',
			'wglc_2020.mean'
		]);
		const indexChange = changeColumn(indexLayerKey('ix1'), 'index', '2015', '2020', 'pct');
		expect(inputsOf(indexChange, layers, [perNdvi])).toEqual([indexColumn('ix1', '2015'), indexColumn('ix1', '2020')]);
		expect(realInputs([indexChange, 'pop_2020.sum'], layers, [perNdvi]).sort()).toEqual(
			['ndvi_2015.max', 'ndvi_2020.max', 'pop_2020.sum', 'wglc_2015.mean', 'wglc_2020.mean'].sort()
		);
	});
});

describe('values', () => {
	test('countIndexValues counts what withDerived would compute', () => {
		const data = payload({
			'1': { name: 'a', fc: 'adm2', 'wglc_2020.mean': 15, 'ndvi_2020.max': 5 },
			'2': { name: 'b', fc: 'adm2', 'wglc_2020.mean': 2, 'ndvi_2020.max': 0 },
			'3': { name: 'c', fc: 'adm2', 'wglc_2020.mean': null, 'ndvi_2020.max': 3 }
		});
		const col = indexColumn('ix1', '2020');
		const computed = withDerived(data, [perNdvi], [col]).features;
		const expected = Object.values(computed).filter((f) => f[col] !== null && f[col] !== undefined).length;
		expect(countIndexValues(data, perNdvi, '2020')).toBe(1);
		expect(countIndexValues(data, perNdvi, '2020')).toBe(expected);
		expect(countIndexValues(data, { ...perNdvi, formula: 'A +' }, '2020')).toBe(0);
	});

	test('change', () => {
		expect(changeValue(10, 15, 'diff')).toBe(5);
		expect(changeValue(10, 15, 'pct')).toBe(50);
		expect(changeValue(-10, -5, 'pct')).toBe(50);
		expect(changeValue(0, 5, 'pct')).toBeNull();
		expect(changeValue(null, 5, 'diff')).toBeNull();
	});

	test('withDerived computes what is wanted, and lists every index column', () => {
		const data = payload({
			'1': { name: 'a', fc: 'adm2', 'wglc_2010.mean': 10, 'wglc_2015.mean': 12, 'wglc_2020.mean': 15, 'ndvi_2015.max': 4, 'ndvi_2020.max': 5, 'pop_2020.sum': 3000 },
			'2': { name: 'b', fc: 'adm2', 'wglc_2010.mean': 0, 'wglc_2015.mean': null, 'wglc_2020.mean': 2, 'ndvi_2015.max': 0, 'ndvi_2020.max': 0, 'pop_2020.sum': null }
		});
		const before = JSON.stringify(data);
		const diff = changeColumn('0:wglc', 'mean', 'wglc_2010', 'wglc_2020', 'diff');
		const pct = changeColumn('0:wglc', 'mean', 'wglc_2010', 'wglc_2020', 'pct');
		const idx = indexColumn('ix1', '2020');
		const idxChange = changeColumn(indexLayerKey('ix1'), 'index', '2015', '2020', 'diff');
		const out = withDerived(data, [perNdvi, perPerson], [diff, pct, idx, idxChange, indexColumn('ix2', FIXED_PERIOD)]);

		expect(JSON.stringify(data)).toBe(before);
		expect(out.features['1'][diff]).toBe(5);
		expect(out.features['1'][pct]).toBe(50);
		expect(out.features['1'][idx]).toBe(3);
		expect(out.features['1'][idxChange]).toBe(0);
		expect(out.features['1'][indexColumn('ix2', FIXED_PERIOD)]).toBe(5);
		expect(out.features['2'][pct]).toBeNull(); // from 0
		expect(out.features['2'][idx]).toBeNull(); // ÷ 0
		expect(out.features['2'][indexColumn('ix2', FIXED_PERIOD)]).toBeNull(); // missing input

		expect(out.layers.map((l) => l.key)).toEqual(['0:wglc', '1:ndvi', '2:pop', indexLayerKey('ix1'), indexLayerKey('ix2')]);
		expect(out.columns).toContain(indexColumn('ix1', '2015'));
		expect(out.col_temporal[idx]).toBe('2020');
		expect(out.col_temporal[indexColumn('ix2', FIXED_PERIOD)]).toBeUndefined();
		expect(out.col_dataset_titles[idx]).toBe('Lightning per NDVI');
		expect(out.col_groups['Lightning per NDVI · index']).toEqual([indexColumn('ix1', '2015'), idx]);
		expect(out.col_progress[idx]).toEqual({ total: 10, done: 6, failed: 0 });
		expect(out.columns).toContain(diff);
		expect(out.col_temporal[diff]).toBeUndefined();
		expect(out.col_dataset_titles[diff]).toBe('Lightning');
		expect(out.col_groups['Lightning · change']).toEqual([diff, pct]);
		expect(out.col_descriptions[pct]).toBe('% change 2010–2020');
		expect(data.col_groups.Lightning).toEqual(real.slice(0, 3));
	});

	test('nothing derived leaves data as it is', () => {
		const data = payload({});
		expect(withDerived(data, [], ['wglc_2010.mean'])).toBe(data);
	});

	test('nothing to compute reuses the features', () => {
		const data = payload({ '1': { name: 'a', fc: 'adm2', 'wglc_2020.mean': 1 } });
		const out = withDerived(data, [perNdvi], ['wglc_2010.mean']);
		expect(out.features).toBe(data.features);
		expect(out.columns).toContain(indexColumn('ix1', '2020'));
	});

	test('running it on its own output changes nothing', () => {
		const data = payload({ '1': { name: 'a', fc: 'adm2', 'wglc_2015.mean': 12, 'ndvi_2015.max': 4 } });
		const wanted = [indexColumn('ix1', '2015'), changeColumn(indexLayerKey('ix1'), 'index', '2015', '2020', 'diff')];
		const once = withDerived(data, [perNdvi], wanted);
		const twice = withDerived(once, [perNdvi], wanted);
		expect(twice.layers.map((l) => l.key)).toEqual(once.layers.map((l) => l.key));
		expect(twice.columns).toEqual(once.columns);
		expect(twice.col_groups).toEqual(once.col_groups);
		expect(twice.features).toEqual(once.features);
	});

	test('missing inputs are not progress', () => {
		const data = payload({});
		const noTerm: IndexDef = { ...perNdvi, id: 'ix3', formula: 'A / Z', terms: { A: perNdvi.terms.A } };
		const badMeasure: IndexDef = { ...perNdvi, id: 'ix4', terms: { ...perNdvi.terms, B: { layer: '1:ndvi', measure: 'nope', period: null } } };
		const gone: IndexDef = { ...perPerson, id: 'ix5', formula: 'A / C', terms: { ...perPerson.terms, C: { layer: '2:pop', measure: 'sum', period: 'pop_1999' } } };
		const noLayer: IndexDef = { ...perPerson, id: 'ix6', formula: 'A / C', terms: { ...perPerson.terms, C: { layer: '9:none', measure: 'sum', period: 'x' } } };
		const none = { total: 0, done: 0, failed: 0 };
		const out = withDerived(data, [noTerm, badMeasure, gone, noLayer], []);
		expect(out.col_progress[indexColumn('ix3', '2020')]).toEqual(none);
		expect(out.col_progress[indexColumn('ix4', '2020')]).toEqual(none);
		expect(out.col_progress[indexColumn('ix5', FIXED_PERIOD)]).toEqual(none);
		expect(out.col_progress[indexColumn('ix6', FIXED_PERIOD)]).toEqual(none);
		expect(inputsOf(indexColumn('ix4', '2020'), layers, [badMeasure])).toEqual(['wglc_2020.mean']);
		expect(realInputs([indexColumn('ix3', '2020')], layers, [noTerm])).toEqual(['wglc_2020.mean']);
		const badChange = changeColumn('0:wglc', 'mean', 'wglc_2010', 'wglc_1999', 'diff');
		const out2 = withDerived(data, [], [badChange]);
		expect(out2.col_progress[badChange]).toEqual(none);
		expect(inputsOf(badChange, layers, [])).toEqual(['wglc_2010.mean']);
	});
});

describe('periods of used terms only', () => {
	test('unused Same-year terms do not narrow the periods', () => {
		const def: IndexDef = {
			...perPerson,
			formula: 'A / C',
			terms: { ...perPerson.terms, B: { layer: '2:pop', measure: 'sum', period: null } }
		};
		expect(indexPeriods(def, layers)).toEqual([{ key: FIXED_PERIOD, label: 'One value' }]);
		const same: IndexDef = { ...perNdvi, terms: { ...perNdvi.terms, C: { layer: '2:pop', measure: 'sum', period: null } } };
		expect(indexPeriods(same, layers).map((p) => p.key)).toEqual(['2015', '2020']);
	});

	test('an unused term on a missing dataset does not empty the periods', () => {
		const def: IndexDef = { ...perNdvi, terms: { ...perNdvi.terms, C: { layer: '9:none', measure: 'x', period: null } } };
		expect(indexPeriods(def, layers).map((p) => p.key)).toEqual(['2015', '2020']);
	});

	test('periods are not repeated', () => {
		const dup: SelectionLayer = { ...lightning, periods: [...lightning.periods, { key: 'wglc_2020b', label: '2020' }] };
		expect(indexPeriods({ ...perNdvi, formula: 'A' }, [dup, ndvi]).map((p) => p.key)).toEqual(['2010', '2015', '2020']);
	});

	test('bracketed columns are not terms', () => {
		expect(usedLetters({ ...perNdvi, formula: '[pop] / A' })).toEqual(['A']);
	});

	test('the fixed key is not a period label', () => {
		expect(FIXED_PERIOD).toBe('~fixed');
	});
});
