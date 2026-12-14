# Custom indices and change over time in Map & Visualize — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers-extended-cc:subagent-driven-development (recommended) or superpowers-extended-cc:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let Map & Visualize show a dataset's change between two years, and custom indices built from lettered terms, on the map, in the popup, in charts and in share links (GEO-200).

**Architecture:** Change views and indices become *derived columns* (ids starting with `~`) that are computed in the browser from real columns the page already fetches. A pure module, `derivedColumns.ts`, owns the ids, inputs and values. The step adds index layers next to the real datasets, expands derived columns into their real inputs for fetching, and reads everything through one `viewData` object. The saved view and the backend's share-link check gain the new fields.

**Tech Stack:** SvelteKit with Svelte 5 runes, TypeScript, `bun test`, Django (`backend/analytics/recipe.py`), MapLibre.

**User decisions (already made):**
- Scope: indices and change over time only. MCP `viz_url` links keep opening `/viz/explore`, and the old viz pages stay.
- Change over time is a three-way **Show** switch on each dataset card: `One year | Difference | % change`.
- Indices are written with lettered terms (A, B, C…) and a formula over the letters.
- A term can be "Same year", so that index gets its own slider and Show switch.
- Indices and change views appear in the map, legend, Summary, popup, Charts tab, share links and saved view. They are *not* in request downloads.
- Values are computed in the browser (approach 1).
- The builder is a dialog. Switching to a change view picks a diverging palette. Equal intervals are centred on zero for change columns.

**Spec:** `docs/superpowers/specs/2026-12-14-viz-indices-change-design.md`

**Repository rules for whoever runs this plan:**
- **Do not commit or push.** The user approves every commit. Leave changes in the working tree of `.worktrees/geo-200`.
- Run frontend tests from `frontend/` with `bun test`. Two failures (`#lib/viz.js` and `#lib/allauth.js` can't be resolved under bun) are known and already on main. Runtime imports in files that tests load must be relative (`'../formula'`), not `#lib/…`. Type-only imports through `#lib` are fine.
- Run type checks with `npx svelte-check --threshold error` from `frontend/`. In this worktree, an error in `src/routes/sitemap.xml/+server.ts` is a known quirk of its type generation.
- Run backend tests with Docker (passwordless sudo), from the repo root `/home/userx/work/geoquery/geoquery-update`:
  `sudo docker compose run --rm -T -v /home/userx/work/geoquery/geoquery-update/.worktrees/geo-200/backend:/app/backend backend uv run python manage.py test analytics`
  If the stack is down, start it first: `sudo docker compose up -d db redis`.

---

## File structure

| File | Responsibility |
|---|---|
| `frontend/src/lib/formula.ts` (modify) | Parse formulas: add letter terms, unary minus, `×`, `÷` and `−` |
| `frontend/src/lib/formula.test.ts` (create) | Formula parser tests |
| `frontend/src/lib/utils/derivedColumns.ts` (create) | Derived column ids, index periods and layers, inputs, values, `withDerived` |
| `frontend/src/lib/utils/derivedColumns.test.ts` (create) | Tests for the above |
| `frontend/src/lib/viz.ts` (modify) | `centeredBreaks`, `isDiverging`, `DIVERGING_DEFAULT` |
| `frontend/src/lib/utils/selectionColumns.ts` (modify) | `withoutColumns` for chart cards |
| `frontend/src/lib/utils/vizHelpers.test.ts` (create) | Tests for `centeredBreaks`, `isDiverging` and `withoutColumns` |
| `frontend/src/lib/visualizeView.ts` (modify) | View types and `parseView` for show, from, indices and index targets |
| `frontend/src/lib/visualizeView.test.ts` (modify) | parseView tests |
| `backend/analytics/recipe.py` (modify) | `_normalize_view` validates the new fields |
| `backend/analytics/tests/test_share_links.py` (modify) | Share-link view tests |
| `frontend/src/lib/components/viz/MapLegend.svelte` (modify) | `unit` suffix |
| `frontend/src/lib/components/viz/ChartPanel.svelte` (modify) | `removeColumns` |
| `frontend/src/lib/components/viz/IndexDialog.svelte` (create) | The add/edit index dialog |
| `frontend/src/lib/components/steps/VisualizeStep.svelte` (modify) | Wire it all in: `viewData`, the Show switch, the range slider, index cards, the dialog and the saved view |

---

### Task 1: Formula letters, unary minus and operator aliases

**Goal:** `parseFormula` accepts single-letter terms (A–Z, case-insensitive), unary minus, and `×`, `÷` and `−`, while still accepting `[column]` references.

**Files:**
- Modify: `frontend/src/lib/formula.ts` (`tokenize` and `Parser.parseFactor`)
- Create: `frontend/src/lib/formula.test.ts`

**Acceptance Criteria:**
- [ ] `parseFormula('(A - B) / B * 100')` with `{A: 15, B: 10}` evaluates to 50.
- [ ] `A × 2 ÷ B` and `A − B` work. `-A + 1` gives −1 for A = 2, and `2 * -A` gives −4.
- [ ] Lowercase `a / b` gives the columns `['A', 'B']`.
- [ ] `AB` and `pop` throw an error that contains `isn't a term`.
- [ ] `[pop] / [area]` still gives the columns `['pop', 'area']`.
- [ ] Dividing by zero evaluates to null.

**Verify:** `cd frontend && bun test src/lib/formula.test.ts` → all pass

**Steps:**

- [ ] **Step 1: Write the failing test** in `frontend/src/lib/formula.test.ts`

```ts
import { describe, expect, test } from 'bun:test';
import { evaluateFormula, formulaColumns, parseFormula } from './formula';

const run = (f: string, vars: Record<string, number | null>) => evaluateFormula(parseFormula(f), vars);

describe('letter formulas', () => {
	test('letters are terms', () => {
		expect(run('(A - B) / B * 100', { A: 15, B: 10 })).toBe(50);
		expect(formulaColumns(parseFormula('(A - B) / B'))).toEqual(['A', 'B', 'B']);
	});

	test('× ÷ and − are accepted', () => {
		expect(run('A × 2 ÷ B', { A: 3, B: 2 })).toBe(3);
		expect(run('A − B', { A: 3, B: 2 })).toBe(1);
	});

	test('unary minus', () => {
		expect(run('-A + 1', { A: 2 })).toBe(-1);
		expect(run('2 * -A', { A: 2 })).toBe(-4);
		expect(run('-(A + 1)', { A: 2 })).toBe(-3);
	});

	test('lowercase letters are the same terms', () => {
		expect(formulaColumns(parseFormula('a / b'))).toEqual(['A', 'B']);
	});

	test('words are not terms', () => {
		expect(() => parseFormula('AB')).toThrow("isn't a term");
		expect(() => parseFormula('pop / 2')).toThrow("isn't a term");
	});

	test('bracketed columns still parse', () => {
		expect(formulaColumns(parseFormula('[pop] / [area]'))).toEqual(['pop', 'area']);
	});

	test('missing values and division by zero are null', () => {
		expect(run('A / B', { A: 1, B: 0 })).toBeNull();
		expect(run('A + B', { A: 1, B: null })).toBeNull();
	});

	test('incomplete formulas throw', () => {
		expect(() => parseFormula('A +')).toThrow();
		expect(() => parseFormula('(A')).toThrow('Expected )');
	});
});
```

- [ ] **Step 2: Run the test to see it fail**

Run: `cd frontend && bun test src/lib/formula.test.ts`
Expected: FAIL, with `Unexpected character: "A"`.

- [ ] **Step 3: Implement.** Replace `tokenize` in `frontend/src/lib/formula.ts` with:

```ts
// × ÷ and the minus sign, as people type or paste them
const ALIASES: Record<string, string> = { '×': '*', '÷': '/', '−': '-' };

function tokenize(input: string): string[] {
	const tokens: string[] = [];
	let i = 0;
	while (i < input.length) {
		const ch = ALIASES[input[i]] ?? input[i];
		if (/\s/.test(ch)) { i++; continue; }
		if (ch === '[') {
			const end = input.indexOf(']', i);
			if (end === -1) throw new Error('Unclosed [');
			tokens.push(input.slice(i, end + 1));
			i = end + 1;
		} else if (/[0-9.]/.test(ch)) {
			let j = i;
			while (j < input.length && /[0-9.]/.test(input[j])) j++;
			tokens.push(input.slice(i, j));
			i = j;
		} else if (/[A-Za-z]/.test(ch)) {
			// A term is one letter; anything longer is a mistake worth naming
			let j = i;
			while (j < input.length && /[A-Za-z0-9_]/.test(input[j])) j++;
			const word = input.slice(i, j);
			if (word.length !== 1) throw new Error(`"${word}" isn't a term: use the term letters, like A`);
			tokens.push(word.toUpperCase());
			i = j;
		} else if (['+', '-', '*', '/', '(', ')'].includes(ch)) {
			tokens.push(ch);
			i++;
		} else {
			throw new Error(`Unexpected character: "${input[i]}"`);
		}
	}
	return tokens;
}
```

Then, in `Parser.parseFactor`, insert these two branches before the `if (tok?.startsWith('['))` branch:

```ts
		if (tok === '-') {
			this.consume();
			return { type: 'binop', op: '-', left: { type: 'num', val: 0 }, right: this.parseFactor() };
		}
		if (tok && /^[A-Z]$/.test(tok)) {
			this.consume();
			return { type: 'col', name: tok };
		}
```

Update the comment at the top of the file to say that terms can be single letters (A–Z) or `[column]` references, and that unary minus is supported.

- [ ] **Step 4: Run the tests to see them pass**

Run: `cd frontend && bun test src/lib/formula.test.ts`
Expected: PASS (8 tests).

- [ ] **Step 5: Leave the changes uncommitted.** The user approves commits.

---

### Task 2: Derived columns module

**Goal:** A pure module that names derived columns, works out index periods, layers and inputs, and computes derived values into a payload.

**Files:**
- Create: `frontend/src/lib/utils/derivedColumns.ts`
- Create: `frontend/src/lib/utils/derivedColumns.test.ts`

**Acceptance Criteria:**
- [ ] `changeColumn` and `indexColumn` ids round-trip through `parseDerived`, even when the parts contain `.`, `~` or `:`. The text after the first `.` is `difference`, `percent_change` or `index`.
- [ ] `indexPeriods` returns the labels that all Same-year terms share, or `[{key: '~fixed', label: 'One value'}]`.
- [ ] `inputsOf` and `realInputs` list the right real columns, including for a change of an index.
- [ ] `changeValue` returns null for a missing input, and for % change from 0.
- [ ] `withDerived`:
  - adds index layers and columns (with `col_temporal`, `col_groups`, `col_dataset_titles` and `col_progress` = the smallest `done` among inputs);
  - computes the wanted index and change columns;
  - returns `data` unchanged when there's nothing derived;
  - never mutates its input.

**Verify:** `cd frontend && bun test src/lib/utils/derivedColumns.test.ts` → all pass

**Steps:**

- [ ] **Step 1: Write the failing test** in `frontend/src/lib/utils/derivedColumns.test.ts`

```ts
import { describe, expect, test } from 'bun:test';
import type { SelectionLayer, SelectionPayload } from '#lib/api.js';
import {
	FIXED_PERIOD,
	changeColumn,
	changeValue,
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
		expect(out.col_groups['Lightning per NDVI']).toEqual([indexColumn('ix1', '2015'), idx]);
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
});
```

- [ ] **Step 2: Run the test to see it fail**

Run: `cd frontend && bun test src/lib/utils/derivedColumns.test.ts`
Expected: FAIL, with `Cannot find module './derivedColumns'`.

- [ ] **Step 3: Implement** `frontend/src/lib/utils/derivedColumns.ts`

```ts
import type { SelectionLayer, SelectionPayload } from '#lib/api.js';
import { evaluateFormula, formulaColumns, parseFormula, type FormulaExpr } from '../formula';
import { numericValue } from '../viz';

/**
 * Derived columns (GEO-200): a dataset's change between two periods, and
 * custom indices, computed in the browser from the real columns the page
 * fetches. Their ids start with `~`, which no real column's does; the parts
 * are URI-encoded (`.` and `~` too) and joined with `~`, then a `.suffix`
 * the charts show as the field name.
 */

export type ShowMode = 'year' | 'diff' | 'pct';
export type ChangeMode = Exclude<ShowMode, 'year'>;

/** One input of an index: a dataset's measure at a fixed period, or (null) at the index's own period */
export interface IndexTerm {
	/** The dataset's layer key */
	layer: string;
	measure: string;
	/** A period key of that dataset, or null for "Same year" */
	period: string | null;
}

export interface IndexDef {
	id: string;
	name: string;
	/** Over the term letters, as `parseFormula` reads it */
	formula: string;
	terms: Record<string, IndexTerm>;
}

/** The one period of an index whose terms are all fixed */
export const FIXED_PERIOD = '~fixed';
export const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('');

const enc = (s: string) => encodeURIComponent(s).replace(/\./g, '%2E').replace(/~/g, '%7E');

export function newIndexId(): string {
	return Math.random().toString(36).slice(2, 10);
}

export function isDerived(col: string): boolean {
	return col.startsWith('~');
}

export function indexLayerKey(id: string): string {
	return `~idxlayer~${enc(id)}`;
}

export function isIndexLayer(key: string): boolean {
	return key.startsWith('~idxlayer~');
}

export function indexColumn(id: string, period: string): string {
	return `~idx~${enc(id)}~${enc(period)}.index`;
}

export function changeColumn(layer: string, measure: string, from: string, to: string, mode: ChangeMode): string {
	const suffix = mode === 'pct' ? 'percent_change' : 'difference';
	return `~chg~${[layer, measure, from, to].map(enc).join('~')}~${mode}.${suffix}`;
}

export type Derived =
	| { kind: 'idx'; id: string; period: string }
	| { kind: 'chg'; layer: string; measure: string; from: string; to: string; mode: ChangeMode };

export function parseDerived(col: string): Derived | null {
	if (!isDerived(col)) return null;
	const dot = col.indexOf('.');
	const parts = (dot < 0 ? col : col.slice(0, dot)).split('~').slice(1);
	try {
		if (parts[0] === 'idx' && parts.length === 3) {
			return { kind: 'idx', id: decodeURIComponent(parts[1]), period: decodeURIComponent(parts[2]) };
		}
		if (parts[0] === 'chg' && parts.length === 6 && (parts[5] === 'diff' || parts[5] === 'pct')) {
			const [layer, measure, from, to] = parts.slice(1, 5).map(decodeURIComponent);
			return { kind: 'chg', layer, measure, from, to, mode: parts[5] };
		}
	} catch {
		return null;
	}
	return null;
}

/** A column that shows an index, or a change built on one */
export function dependsOnIndex(col: string, id: string): boolean {
	const d = parseDerived(col);
	if (!d) return false;
	return d.kind === 'idx' ? d.id === id : d.layer === indexLayerKey(id);
}

/** The letters a formula uses, once each; none when it doesn't parse */
export function usedLetters(def: IndexDef): string[] {
	try {
		return [...new Set(formulaColumns(parseFormula(def.formula)))];
	} catch {
		return [];
	}
}

/**
 * An index's periods: the labels every Same-year term's dataset has (period
 * keys differ between datasets, labels don't), in the first such dataset's
 * order; or one fixed period when every term has its own.
 */
export function indexPeriods(def: IndexDef, layers: SelectionLayer[]): { key: string; label: string }[] {
	const following = Object.values(def.terms).filter((t) => t.period === null);
	if (!following.length) return [{ key: FIXED_PERIOD, label: 'One value' }];
	const lists = following.map((t) => layers.find((l) => l.key === t.layer)?.periods.map((p) => p.label) ?? []);
	return lists[0].filter((label) => lists.every((list) => list.includes(label))).map((label) => ({ key: label, label }));
}

/** The real column each term reads at an index period; null when its dataset has none */
export function termColumns(def: IndexDef, period: string, layers: SelectionLayer[]): Record<string, string | null> {
	const out: Record<string, string | null> = {};
	for (const [letter, term] of Object.entries(def.terms)) {
		const layer = layers.find((l) => l.key === term.layer);
		const key = term.period ?? layer?.periods.find((p) => p.label === period)?.key;
		out[letter] = (layer && key && layer.cells[term.measure]?.[key]) || null;
	}
	return out;
}

/** An index as a layer, so the cards, popup and charts treat it like a dataset */
export function indexLayer(def: IndexDef, layers: SelectionLayer[]): SelectionLayer {
	const periods = indexPeriods(def, layers);
	return {
		key: indexLayerKey(def.id),
		dataset: `~index:${def.id}`,
		version: null,
		title: def.name,
		measures: [{ key: 'index', description: def.name }],
		periods,
		cells: { index: Object.fromEntries(periods.map((p) => [p.key, indexColumn(def.id, p.key)])) }
	};
}

function layerFor(key: string, layers: SelectionLayer[], indices: IndexDef[]): SelectionLayer | undefined {
	const found = layers.find((l) => l.key === key);
	if (found) return found;
	const def = indices.find((i) => indexLayerKey(i.id) === key);
	return def ? indexLayer(def, layers) : undefined;
}

/**
 * The columns a derived column is computed from, one level down: real
 * columns, or an index's columns for a change of an index. `layers` are the
 * request's datasets.
 */
export function inputsOf(col: string, layers: SelectionLayer[], indices: IndexDef[]): string[] {
	const d = parseDerived(col);
	if (!d) return [];
	if (d.kind === 'chg') {
		const cells = layerFor(d.layer, layers, indices)?.cells[d.measure] ?? {};
		return [cells[d.from], cells[d.to]].filter((c): c is string => !!c);
	}
	const def = indices.find((i) => i.id === d.id);
	if (!def) return [];
	const cols = termColumns(def, d.period, layers);
	return usedLetters(def)
		.map((letter) => cols[letter])
		.filter((c): c is string => !!c);
}

/** Every real column `cols` need: real ones as they are, derived ones expanded */
export function realInputs(cols: string[], layers: SelectionLayer[], indices: IndexDef[]): string[] {
	const out = new Set<string>();
	const visit = (col: string, depth: number) => {
		if (!isDerived(col)) {
			out.add(col);
			return;
		}
		if (depth > 3) return;
		for (const input of inputsOf(col, layers, indices)) visit(input, depth + 1);
	};
	for (const col of cols) visit(col, 0);
	return [...out];
}

export function changeValue(from: number | null, to: number | null, mode: ChangeMode): number | null {
	if (from === null || to === null) return null;
	const value = mode === 'diff' ? to - from : from === 0 ? null : ((to - from) / Math.abs(from)) * 100;
	return value !== null && Number.isFinite(value) ? value : null;
}

function progressOf(inputs: string[], progress: SelectionPayload['col_progress']) {
	const known = inputs.map((c) => progress[c]);
	if (!known.length || known.some((p) => !p)) return { total: 0, done: 0, failed: 0 };
	return {
		total: Math.max(...known.map((p) => p.total)),
		done: Math.min(...known.map((p) => p.done)),
		failed: Math.max(...known.map((p) => p.failed))
	};
}

/**
 * `data` with its indices added as layers, every index column listed (so the
 * charts can pick them, with progress from their inputs), the change columns
 * in `wanted` listed, and values for the derived columns in `wanted`. A
 * missing or non-numeric input, a division by zero, or a % change from 0 is
 * null. `data` itself is never changed.
 */
export function withDerived(data: SelectionPayload, indices: IndexDef[], wanted: string[]): SelectionPayload {
	const wantedDerived = wanted.filter(isDerived);
	if (!indices.length && !wantedDerived.length) return data;
	const real = data.layers;
	const all = [...real, ...indices.map((def) => indexLayer(def, real))];
	const columns = [...data.columns];
	const listed = new Set(columns);
	const col_groups = { ...data.col_groups };
	const col_descriptions = { ...data.col_descriptions };
	const col_dataset_titles = { ...data.col_dataset_titles };
	const col_temporal = { ...data.col_temporal };
	const col_progress = { ...data.col_progress };

	const list = (col: string, group: string, title: string, description: string, temporal: string | null) => {
		if (!listed.has(col)) {
			columns.push(col);
			listed.add(col);
			col_groups[group] = [...(col_groups[group] ?? []), col];
		}
		col_dataset_titles[col] = title;
		col_descriptions[col] = description;
		if (temporal) col_temporal[col] = temporal;
		col_progress[col] = progressOf(inputsOf(col, real, indices), col_progress);
	};

	// Index columns first, so a change of an index sees their progress
	for (const def of indices) {
		for (const p of indexPeriods(def, real)) {
			list(indexColumn(def.id, p.key), def.name, def.name, def.name, p.key === FIXED_PERIOD ? null : p.label);
		}
	}
	for (const col of wantedDerived) {
		const d = parseDerived(col);
		if (d?.kind !== 'chg') continue;
		const layer = all.find((l) => l.key === d.layer);
		if (!layer) continue;
		const label = (key: string) => layer.periods.find((p) => p.key === key)?.label ?? key;
		const what = d.mode === 'pct' ? '% change' : 'Difference';
		list(col, `${layer.title} · change`, layer.title, `${what} ${label(d.from)}–${label(d.to)}`, null);
	}

	// What to compute: the wanted derived columns, and the index columns a wanted change reads
	const needed = new Set<string>();
	for (const col of wantedDerived) {
		const d = parseDerived(col);
		if (!d) continue;
		needed.add(col);
		if (d.kind === 'chg') for (const input of inputsOf(col, real, indices)) if (isDerived(input)) needed.add(input);
	}
	const order = [...needed].sort(
		(a, b) => Number(parseDerived(a)?.kind === 'chg') - Number(parseDerived(b)?.kind === 'chg')
	);
	const exprs = new Map<string, FormulaExpr | null>();
	for (const def of indices) {
		try {
			exprs.set(def.id, parseFormula(def.formula));
		} catch {
			exprs.set(def.id, null);
		}
	}

	const features: SelectionPayload['features'] = {};
	for (const [id, record] of Object.entries(data.features)) features[id] = { ...record };
	const records = Object.values(features);
	for (const col of order) {
		const d = parseDerived(col)!;
		if (d.kind === 'idx') {
			const def = indices.find((i) => i.id === d.id);
			const expr = def ? exprs.get(def.id) : null;
			const cols = def ? termColumns(def, d.period, real) : {};
			for (const record of records) {
				let value: number | null = null;
				if (expr) {
					const vars: Record<string, number | null> = {};
					for (const [letter, c] of Object.entries(cols)) vars[letter] = c ? numericValue(record[c]) : null;
					value = evaluateFormula(expr, vars);
					if (value !== null && !Number.isFinite(value)) value = null;
				}
				record[col] = value;
			}
		} else {
			const cells = all.find((l) => l.key === d.layer)?.cells[d.measure] ?? {};
			const fromCol = cells[d.from];
			const toCol = cells[d.to];
			for (const record of records) {
				record[col] = changeValue(
					fromCol ? numericValue(record[fromCol]) : null,
					toCol ? numericValue(record[toCol]) : null,
					d.mode
				);
			}
		}
	}

	return {
		...data,
		layers: all,
		columns,
		col_groups,
		col_descriptions,
		col_dataset_titles,
		col_temporal,
		col_progress,
		features
	};
}
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `cd frontend && bun test src/lib/utils/derivedColumns.test.ts`
Expected: PASS. Fix the implementation if any expected value differs; do not change the test's expectations unless one contradicts the spec.

- [ ] **Step 5: Leave the changes uncommitted.**

---

### Task 3: Palette, breaks and chart-card helpers

**Goal:** Add `centeredBreaks`, `isDiverging` and `DIVERGING_DEFAULT` to `viz.ts`, and `withoutColumns` to `selectionColumns.ts`.

**Files:**
- Modify: `frontend/src/lib/viz.ts` (after `equalBreaks`, and after `PALETTES`)
- Modify: `frontend/src/lib/utils/selectionColumns.ts` (after `cardColumns`)
- Create: `frontend/src/lib/utils/vizHelpers.test.ts`

**Acceptance Criteria:**
- [ ] `centeredBreaks([-2, 1], 5)` equals `[-2, -1.2, -0.4, 0.4, 1.2, 2]`, and all-zero values give breaks from −1 to 1.
- [ ] `isDiverging` is true for `RdBu`, `PuOr` and `BrBG` only. `DIVERGING_DEFAULT` is `'RdBu'`.
- [ ] `withoutColumns` takes dropped columns out of time-series and correlation cards (dropping a card that ends up empty), and drops single-column and scatter cards that use one.

**Verify:** `cd frontend && bun test src/lib/utils/vizHelpers.test.ts` → all pass

**Steps:**

- [ ] **Step 1: Write the failing test** in `frontend/src/lib/utils/vizHelpers.test.ts`

```ts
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
```

- [ ] **Step 2: Run the test to see it fail**

Run: `cd frontend && bun test src/lib/utils/vizHelpers.test.ts`
Expected: FAIL, because `centeredBreaks` isn't exported.

- [ ] **Step 3: Implement.** In `frontend/src/lib/viz.ts`, after the `PALETTES` object:

```ts
/** Palettes with a light middle, for values either side of zero */
const DIVERGING = new Set(['RdBu', 'PuOr', 'BrBG']);
export const DIVERGING_DEFAULT = 'RdBu';

export function isDiverging(palette: string): boolean {
	return DIVERGING.has(palette);
}
```

After `equalBreaks`:

```ts
/** Equal steps from −m to +m, m the largest absolute value: a change's middle class holds zero */
export function centeredBreaks(values: number[], n: number): number[] {
	const m = values.reduce((a, b) => Math.max(a, Math.abs(b)), 0) || 1;
	const step = (2 * m) / n;
	return Array.from({ length: n + 1 }, (_, i) => -m + i * step);
}
```

In `frontend/src/lib/utils/selectionColumns.ts`, after `cardColumns`:

```ts
/** `cards` without `drop`'s columns: series leave multi-column charts, and charts left with nothing go */
export function withoutColumns(cards: ChartCard[], drop: (col: string) => boolean): ChartCard[] {
	return cards.flatMap((card): ChartCard[] => {
		if (card.type === 'time_series' || card.type === 'correlation') {
			const columns = card.columns.filter((c) => !drop(c));
			return columns.length ? [{ ...card, columns }] : [];
		}
		if (card.type === 'scatter') return drop(card.xCol) || drop(card.yCol) ? [] : [card];
		return drop(card.column) ? [] : [card];
	});
}
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `cd frontend && bun test src/lib/utils/vizHelpers.test.ts src/lib/utils/selectionColumns.test.ts`
Expected: PASS.

- [ ] **Step 5: Leave the changes uncommitted.**

---

### Task 4: Saved view types and parsing

**Goal:** `VisualizeView` holds each dataset's show and from settings, the indices, and mapped and hover targets that can name an index. `parseView` reads them safely.

**Files:**
- Modify: `frontend/src/lib/visualizeView.ts` (the interfaces at lines 12–36, and `parseView`)
- Modify: `frontend/src/lib/visualizeView.test.ts`

**Acceptance Criteria:**
- [ ] A view with `choices[].show` and `from`, `indices`, `mapped: {index: 0}` and `hover: [{index: 0}, ref]` parses back to the same values.
- [ ] Malformed parts are dropped:
  - a bad `show`;
  - an index without a formula;
  - a term keyed `AB`;
  - an `{index: n}` with no index n.
- [ ] A view without the new fields parses to an object without an `indices` key, as before.

**Verify:** `cd frontend && bun test src/lib/visualizeView.test.ts` → all pass

**Steps:**

- [ ] **Step 1: Write the failing tests.** Append to `frontend/src/lib/visualizeView.test.ts`:

```ts
describe('views with change and indices (GEO-200)', () => {
	const ntl = { dataset: 'ntl', version: null, n: 0 };
	const pop = { dataset: 'pop', version: null, n: 0 };
	const base = { tab: 'map', palette: null, method: null, charts: null, camera: null };

	test('round-trip', () => {
		const view = {
			...base,
			mapped: { index: 0 },
			hover: [{ index: 0 }, ntl],
			choices: [{ layer: ntl, measure: 'mean', period: 'ntl_2020', show: 'pct', from: 'ntl_2015' }],
			indices: [
				{
					name: 'Lights per person',
					formula: 'A / B',
					terms: { A: { layer: ntl, measure: 'mean', period: null }, B: { layer: pop, measure: 'sum', period: 'pop_2020' } },
					show: 'diff',
					period: '2020',
					from: '2015'
				}
			]
		};
		expect(parseView(view)).toEqual(view as never);
	});

	test('malformed parts are dropped', () => {
		const parsed = parseView({
			...base,
			mapped: { index: 3 },
			hover: [{ index: 0 }, { index: -1 }],
			choices: [{ layer: ntl, measure: 'mean', period: 'ntl_2020', show: 'ratio', from: 5 }],
			indices: [
				{ name: 'No formula', terms: { A: { layer: ntl, measure: 'mean', period: null } } },
				{ name: 'Bad term', formula: 'A', terms: { AB: { layer: ntl, measure: 'mean', period: null } } },
				{ name: 'Kept', formula: 'A', terms: { A: { layer: ntl, measure: 'mean', period: null }, b: {} } }
			]
		})!;
		expect(parsed.mapped).toBeNull();
		expect(parsed.hover).toEqual([{ index: 0 }]);
		expect(parsed.choices).toEqual([{ layer: ntl, measure: 'mean', period: 'ntl_2020' }]);
		expect(parsed.indices).toEqual([{ name: 'Kept', formula: 'A', terms: { A: { layer: ntl, measure: 'mean', period: null } } }]);
	});

	test('old views have no indices', () => {
		expect('indices' in parseView({ ...base, mapped: ntl, hover: [], choices: [] })!).toBe(false);
	});
});
```

Note: in "malformed parts are dropped", only the third index survives, so `{index: 0}` in `hover` names "Kept" and stays, while `{index: 3}` and `{index: -1}` go.

- [ ] **Step 2: Run the tests to see them fail**

Run: `cd frontend && bun test src/lib/visualizeView.test.ts`
Expected: the new tests FAIL.

- [ ] **Step 3: Implement.** In `frontend/src/lib/visualizeView.ts`, add `import type { ShowMode } from './utils/derivedColumns';` next to the other imports. Then change the view types:

```ts
/** A dataset's measure and period; with show and from when it shows a change (GEO-200) */
export interface ViewChoice {
	layer: LayerRef;
	measure: string;
	period: string;
	show?: ShowMode;
	/** The change's first period, by key */
	from?: string;
}

/** A custom index (GEO-200); its terms' datasets named like any layer */
export interface ViewIndex {
	name: string;
	formula: string;
	terms: Record<string, { layer: LayerRef; measure: string; period: string | null }>;
	show?: ShowMode;
	/** The index's period (a label, or "~fixed") and a change's first period */
	period?: string;
	from?: string;
}

/** A dataset, or one of the view's indices by position */
export type ViewTarget = LayerRef | { index: number };
```

In `VisualizeView`:
- `mapped` becomes `ViewTarget | null`;
- `hover` becomes `ViewTarget[]`;
- `choices` becomes `ViewChoice[]`;
- add `indices?: ViewIndex[];` with the comment `/** Custom indices; absent in views without any */`.

In `parseView`, add these helpers above it:

```ts
const SHOWS: ShowMode[] = ['year', 'diff', 'pct'];
const parseShow = (v: unknown): ShowMode | undefined => (SHOWS.includes(v as ShowMode) ? (v as ShowMode) : undefined);

function parseIndex(v: unknown): ViewIndex | null {
	if (!isObject(v) || typeof v.name !== 'string' || typeof v.formula !== 'string' || !isObject(v.terms)) return null;
	const terms: ViewIndex['terms'] = {};
	for (const [letter, t] of Object.entries(v.terms)) {
		if (!/^[A-Z]$/.test(letter) || !isObject(t)) continue;
		const layer = parseRef(t.layer);
		if (!layer || typeof t.measure !== 'string' || !(t.period === null || typeof t.period === 'string')) continue;
		terms[letter] = { layer, measure: t.measure, period: t.period };
	}
	if (!Object.keys(terms).length) return null;
	const show = parseShow(v.show);
	return {
		name: v.name,
		formula: v.formula,
		terms,
		...(show ? { show } : {}),
		...(typeof v.period === 'string' ? { period: v.period } : {}),
		...(typeof v.from === 'string' ? { from: v.from } : {})
	};
}
```

In `parseView`'s body, compute the indices first, then the targets:

```ts
	const indices = list(value.indices).map(parseIndex).filter((i): i is ViewIndex => !!i);
	const parseTarget = (v: unknown): ViewTarget | null =>
		isObject(v) && 'index' in v
			? Number.isInteger(v.index) && (v.index as number) >= 0 && (v.index as number) < indices.length
				? { index: v.index as number }
				: null
			: parseRef(v);
```

Then, in the returned object:
- `mapped: parseTarget(value.mapped)`;
- `hover: list(value.hover).map(parseTarget).filter((r): r is ViewTarget => !!r)`;
- `choices`: keep the existing checks, and build each kept choice as

```ts
{
	layer,
	measure: c.measure,
	period: c.period,
	...(parseShow(c.show) ? { show: parseShow(c.show) } : {}),
	...(typeof c.from === 'string' ? { from: c.from } : {})
}
```

- add `...(indices.length ? { indices } : {})` at the end of the object.

- [ ] **Step 4: Run the tests to see them pass**

Run: `cd frontend && bun test src/lib/visualizeView.test.ts`
Expected: PASS, both old and new tests.

- [ ] **Step 5: Leave the changes uncommitted.**

---

### Task 5: Share-link validation of the new view fields

**Goal:** `_normalize_view` in `backend/analytics/recipe.py` accepts and checks `choices[].show` and `from`, `indices`, and `{index: n}` targets, and normalizes old views exactly as before.

**Files:**
- Modify: `backend/analytics/recipe.py` (around `_normalize_view`, lines 323–420)
- Modify: `backend/analytics/tests/test_share_links.py` (after `test_malformed_views_are_refused`)

**Acceptance Criteria:**
- [ ] A view with change settings and one index is saved and returned unchanged.
- [ ] A view without the new fields normalizes exactly as before. The existing tests still pass, including the exact dict in `test_a_view_is_filled_in_and_its_unknown_fields_dropped`.
- [ ] A share is refused with 400 for each of:
  - `show` outside `year`, `diff`, `pct`;
  - a formula with characters other than letters, digits, `.`, spaces and `+-*/×÷−()`;
  - more than 10 indices;
  - a term key that isn't a single uppercase letter;
  - no terms;
  - a term period that's neither text nor null;
  - `{index: n}` out of range.

**Verify:** `sudo docker compose run --rm -T -v /home/userx/work/geoquery/geoquery-update/.worktrees/geo-200/backend:/app/backend backend uv run python manage.py test analytics.tests.test_share_links` → OK

**Steps:**

- [ ] **Step 1: Write the failing tests.** Add to `ShareLinkTests` in `backend/analytics/tests/test_share_links.py`, after `test_malformed_views_are_refused`:

```python
    # Change over time and custom indices (GEO-200)

    NTL = {"dataset": "ntl", "version": None, "n": 0}
    INDEX = {
        "name": "Lights per person",
        "formula": "A / B × 1000",
        "terms": {
            "A": {"layer": NTL, "measure": "mean", "period": None},
            "B": {"layer": {"dataset": "pop", "version": None, "n": 0}, "measure": "sum", "period": "pop_2020"},
        },
        "show": "diff",
        "period": "2020",
        "from": "2015",
    }

    def test_change_and_indices_are_kept(self):
        view = {
            **self.VIEW,
            "mapped": {"index": 0},
            "hover": [{"index": 0}, self.NTL],
            "choices": [{**self.VIEW["choices"][0], "show": "pct", "from": "ntl_2015"}],
            "indices": [self.INDEX],
        }
        recipe = normalize_recipe({**self.recipe(), "view": view})
        self.assertEqual(recipe["view"], view)

    def test_old_views_gain_no_new_fields(self):
        recipe = normalize_recipe({**self.recipe(), "view": self.VIEW})
        self.assertNotIn("indices", recipe["view"])
        self.assertNotIn("show", recipe["view"]["choices"][0])

    def test_malformed_change_and_indices_are_refused(self):
        choice = self.VIEW["choices"][0]
        for view in (
            {"choices": [{**choice, "show": "ratio"}]},
            {"choices": [{**choice, "from": 2015}]},
            {"indices": "x"},
            {"indices": [self.INDEX] * 11},
            {"indices": [{**self.INDEX, "formula": "A; B"}]},
            {"indices": [{**self.INDEX, "formula": "A" * 301}]},
            {"indices": [{**self.INDEX, "terms": {}}]},
            {"indices": [{**self.INDEX, "terms": {"AB": self.INDEX["terms"]["A"]}}]},
            {"indices": [{**self.INDEX, "terms": {"A": {**self.INDEX["terms"]["A"], "period": 3}}}]},
            {"indices": [{**self.INDEX, "show": "ratio"}]},
            {"mapped": {"index": 0}},
            {"indices": [self.INDEX], "hover": [{"index": 1}]},
            {"indices": [self.INDEX], "mapped": {"index": "0"}},
        ):
            with self.subTest(view=view):
                self.share({**self.recipe(), "view": view}, expect=400)
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `sudo docker compose run --rm -T -v /home/userx/work/geoquery/geoquery-update/.worktrees/geo-200/backend:/app/backend backend uv run python manage.py test analytics.tests.test_share_links`
Expected: `test_change_and_indices_are_kept` FAILS, because `indices` is dropped. Some of the malformed cases FAIL because they're accepted.

- [ ] **Step 3: Implement** in `backend/analytics/recipe.py`.
  - Add `import re` to the imports.
  - Next to `VIEW_TABS`, add:

```python
VIEW_SHOWS = ("year", "diff", "pct")
MAX_VIEW_INDICES = 10
MAX_FORMULA_LENGTH = 300
# Term letters, numbers and arithmetic: an index formula is data, never code
FORMULA_CHARS = re.compile(r"[A-Za-z0-9.+\-*/×÷−() ]*")
TERM_LETTER = re.compile(r"[A-Z]")
```

  - Above `_normalize_view`, add:

```python
def _show_fields(src: dict, dst: dict, what: str, keys: tuple[str, ...]) -> None:
    """A change view's settings (GEO-200), copied only when given."""
    if "show" in src:
        if src["show"] not in VIEW_SHOWS:
            raise InvalidRecipe(f"{what}.show must be year, diff or pct")
        dst["show"] = src["show"]
    for key in keys:
        if key in src:
            dst[key] = _text(src[key], f"{what}.{key}")


def _view_index(value) -> dict:
    if not isinstance(value, dict):
        raise InvalidRecipe("view.indices must hold indices")
    formula = _text(value.get("formula"), "view.indices.formula", MAX_FORMULA_LENGTH)
    if not FORMULA_CHARS.fullmatch(formula):
        raise InvalidRecipe("view.indices.formula may only use term letters, numbers and + - * / ( )")
    terms = value.get("terms")
    if (
        not isinstance(terms, dict)
        or not terms
        or not all(isinstance(k, str) and TERM_LETTER.fullmatch(k) for k in terms)
    ):
        raise InvalidRecipe("view.indices.terms must be keyed by the letters A to Z")
    index = {
        "name": _text(value.get("name"), "view.indices.name", 80),
        "formula": formula,
        "terms": {letter: _view_term(term) for letter, term in terms.items()},
    }
    _show_fields(value, index, "view.indices", ("period", "from"))
    return index


def _view_term(value) -> dict:
    if not isinstance(value, dict):
        raise InvalidRecipe("view.indices.terms must hold terms")
    period = value.get("period")
    return {
        "layer": _layer_ref(value.get("layer"), "view.indices.terms.layer"),
        "measure": _text(value.get("measure"), "view.indices.terms.measure"),
        "period": None if period is None else _text(period, "view.indices.terms.period"),
    }


def _view_target(value, what: str, n_indices: int) -> dict:
    """A dataset, or one of the view's indices by position."""
    if isinstance(value, dict) and "index" in value:
        i = value["index"]
        if type(i) is not int or not 0 <= i < n_indices:
            raise InvalidRecipe(f"{what}.index must name one of the view's indices")
        return {"index": i}
    return _layer_ref(value, what)
```

  - In `_normalize_view`, right after `view["tab"] = tab`, read the indices:

```python
    indices = value.get("indices")
    if indices is not None:
        if not isinstance(indices, list) or len(indices) > MAX_VIEW_INDICES:
            raise InvalidRecipe(f"view.indices must be a list of at most {MAX_VIEW_INDICES} indices")
        view["indices"] = [_view_index(i) for i in indices]
    n_indices = len(view.get("indices", []))
```

  - Replace the `mapped` and `hover` lines with:

```python
    mapped = value.get("mapped")
    view["mapped"] = None if mapped is None else _view_target(mapped, "view.mapped", n_indices)
    hover = value.get("hover", [])
    if not isinstance(hover, list):
        raise InvalidRecipe("view.hover must be a list")
    view["hover"] = [_view_target(h, "view.hover", n_indices) for h in hover]
```

  - Replace the `choices` list comprehension with a loop that keeps the change fields:

```python
    view["choices"] = []
    for c in choices:
        choice = {
            "layer": _layer_ref(c.get("layer") if isinstance(c, dict) else None, "view.choices.layer"),
            "measure": _text(c.get("measure"), "view.choices.measure"),
            "period": _text(c.get("period"), "view.choices.period"),
        }
        _show_fields(c, choice, "view.choices", ("from",))
        view["choices"].append(choice)
```

  - Update the comment block above `VIEW_TABS` with one sentence: "Change settings and custom indices (GEO-200) are optional; views without them normalize as before."

- [ ] **Step 4: Run the tests to see them pass**

Run: `sudo docker compose run --rm -T -v /home/userx/work/geoquery/geoquery-update/.worktrees/geo-200/backend:/app/backend backend uv run python manage.py test analytics`
Expected: OK. The whole analytics suite passes.

- [ ] **Step 5: Leave the changes uncommitted.**

---

### Task 6: Change over time on dataset cards

**Goal:** In `VisualizeStep.svelte`:
- each multi-period dataset card gets the Show switch and a from–to range;
- the map, legend, Summary, popup and charts show the derived change column;
- the page fetches the change's real inputs;
- the palette switches to a diverging one, with centred equal intervals.

**Files:**
- Modify: `frontend/src/lib/components/steps/VisualizeStep.svelte`
- Modify: `frontend/src/lib/components/viz/MapLegend.svelte`

**Acceptance Criteria:**
- [ ] On a dataset card with more than one period, Show offers One year, Difference and % change. Choosing Difference or % change shows two handles labelled "Years", defaulting to the earliest period → the selected one (or → the latest, if the selected one is the earliest). The handles can't cross or meet.
- [ ] The map colours by the change, and fetches only the two real columns it needs. The legend reads "<measure> · Difference 2010–2020".
- [ ] % change values end in `%` in the legend, the Summary (Min, Max, Mean) and the popup.
- [ ] Switching to a change view from a non-diverging palette picks Red → Blue. Equal intervals on a change column with a diverging palette are centred on zero.
- [ ] One year behaves exactly as before.
- [ ] `svelte-check` reports no errors in `VisualizeStep.svelte` or `MapLegend.svelte`.

**Verify:** `cd frontend && npx svelte-check --threshold error 2>&1 | grep -E "VisualizeStep|MapLegend" ; bun test` → no matches from svelte-check, and only the 2 known test errors

**Steps:**

- [ ] **Step 1: Imports and state.**
  - Add `centeredBreaks, isDiverging, DIVERGING_DEFAULT` to the existing `import { … } from '#lib/viz.js'`.
  - Add:

```ts
	import {
		changeColumn,
		FIXED_PERIOD,
		indexLayer,
		isDerived,
		isIndexLayer,
		parseDerived,
		realInputs,
		withDerived,
		type IndexDef,
		type ShowMode
	} from '#lib/utils/derivedColumns.js';
```

  - Replace `type Choice = { measure: string; period: number };` with:

```ts
	// show and from are set when the card shows a change (GEO-200): `from`
	// is the first period's index, `period` the last
	type Choice = { measure: string; period: number; show?: ShowMode; from?: number };
	const SHOW_OPTIONS: { value: ShowMode; label: string }[] = [
		{ value: 'year', label: 'One year' },
		{ value: 'diff', label: 'Difference' },
		{ value: 'pct', label: '% change' }
	];
	// Custom indices (GEO-200); the cards for them come in a later change
	let indices = $state<IndexDef[]>([]);
```

  - Replace `const layers = $derived(data?.layers ?? []);` with:

```ts
	// The request's datasets, then the custom indices as layers of their own
	const layers = $derived(data ? [...data.layers, ...indices.map((def) => indexLayer(def, data!.layers))] : []);
```

- [ ] **Step 2: The column a card shows.** Replace `columnFor` with:

```ts
	function columnFor(layer: SelectionLayer, choice: Choice | undefined): string | null {
		if (!choice) return null;
		const period = layer.periods[choice.period];
		const col = (period && layer.cells[choice.measure]?.[period.key]) ?? null;
		if (!col || !choice.show || choice.show === 'year' || choice.from === undefined) return col;
		const from = layer.periods[choice.from];
		if (!from || choice.from >= choice.period) return col;
		return changeColumn(layer.key, choice.measure, from.key, period.key, choice.show);
	}
```

- [ ] **Step 3: One object for derived values, and fetching their inputs.** Directly after the `wantedColumns` declaration, add:

```ts
	// The page's data with the derived columns on screen computed (GEO-200):
	// everything that draws reads this; fetching works on the real columns
	// they need
	const derivedWanted = $derived(wantedColumns.filter(isDerived));
	const viewData = $derived(data ? withDerived(data, indices, derivedWanted) : null);
	const realOf = (cols: (string | null)[]) =>
		realInputs(cols.filter((c): c is string => !!c), data?.layers ?? [], indices);
	const fetchColumns = $derived(realOf(wantedColumns));
```

  Then change these existing uses:
  - `computed`: `return !!col && (viewData?.col_progress[col]?.done ?? 0) > 0;`
  - In the fetch effect: `const missing = fetchColumns.filter((col) => needsValues(col) && !fetchingCols.has(col));` and `planValueFetches(missing, colLayer, realOf([activeColumn])[0] ?? null, slots)`.
  - In `load`: `const sent = first ? untrack(() => fetchColumns) : [...loaded];`
  - `const mapLoading = $derived(realOf([activeColumn]).some((col) => needsValues(col)));`
  - `const chartsLoading = $derived(!namesReady || realOf(chartCols).some((col) => needsValues(col)));`
  - `const failedOnScreen = $derived(fetchColumns.filter((col) => failedCols.has(col)));`
  - `const chartData = $derived(viewData && names && namesReady ? withNames(viewData, names.names) : viewData);`
  - In the ChartPanel markup, `data={chartData ?? data}` stays as it is.
  - `partialCols` stays on `data`, since it describes real columns.

- [ ] **Step 4: Labels.**
  - In `measureLabel`, return `''` when `isIndexLayer(layer.key)`.
  - Replace the `colInfo` derivation with:

```ts
	const colInfo = $derived.by(() => {
		const info: Record<string, { layer: string; measure: string; period: string }> = {};
		for (const layer of layers) {
			for (const [measure, byPeriod] of Object.entries(layer.cells)) {
				for (const [periodKey, col] of Object.entries(byPeriod)) {
					info[col] = {
						layer: layer.title,
						measure: measureLabel(layer, measure),
						period: periodKey === FIXED_PERIOD ? '' : (layer.periods.find((p) => p.key === periodKey)?.label ?? '')
					};
				}
			}
			// The change the card shows, if any
			const col = columnFor(layer, choices[layer.key]);
			const d = col ? parseDerived(col) : null;
			if (col && d?.kind === 'chg') {
				const label = (key: string) => layer.periods.find((p) => p.key === key)?.label ?? key;
				info[col] = {
					layer: layer.title,
					measure: measureLabel(layer, d.measure),
					period: `${d.mode === 'pct' ? '% change' : 'Difference'} ${label(d.from)}–${label(d.to)}`
				};
			}
		}
		return info;
	});

	// "%" after % change values
	function unitOf(col: string | null): string {
		const d = col ? parseDerived(col) : null;
		return d?.kind === 'chg' && d.mode === 'pct' ? '%' : '';
	}

	function formatValue(col: string, value: unknown): string {
		if (value === null || value === undefined) return '—';
		return isDerived(col) ? `${fmt(Number(value))}${unitOf(col)}` : String(value);
	}
```

  - In `popupHtml`, replace the value expression `escapeHtml(value === null || value === undefined ? '—' : String(value))` with `escapeHtml(formatValue(col, value))`.
  - In `bindHover`, read the record from `viewData`: `const record = viewData?.features[String(feature.properties?.id ?? id)];`

- [ ] **Step 5: Colours.** In `applyColors`:
  - replace every `data` with `viewData` (the `values` source, the guard, and the `buildColorExpression(..., viewData.features)` argument);
  - replace the breaks selection with:

```ts
		let breaks: number[];
		const change = parseDerived(activeColumn)?.kind === 'chg';
		if (currentMethod === 'equal' && change && isDiverging(currentPalette)) breaks = centeredBreaks(values, 5);
		else if (currentMethod === 'quantile') breaks = quantileBreaks(values, 5);
		else if (currentMethod === 'equal') breaks = equalBreaks(values, 5);
		else breaks = (await import('simple-statistics')).jenks(values, 5) as number[];
```

  In the effect below it, change `void data;` to `void viewData;`.

- [ ] **Step 6: Switching and the range handles.** Next to `setChoice`, add:

```ts
	// Off One year, the range starts at the first period and ends at the one
	// picked (or the last, when that was the first); the palette turns
	// diverging, since a change runs either side of zero
	function setShow(layer: SelectionLayer, show: ShowMode) {
		const choice = choices[layer.key];
		if (!choice) return;
		const was = choice.show ?? 'year';
		if (show === 'year') return setChoice(layer.key, { show });
		let { from, period } = choice;
		if (from === undefined || from >= period) {
			from = 0;
			if (period === 0) period = layer.periods.length - 1;
		}
		setChoice(layer.key, { show, from, period });
		if (was === 'year' && !isDiverging(currentPalette)) currentPalette = DIVERGING_DEFAULT;
	}

	// The handles can't meet: from stays before to
	function setFrom(layer: SelectionLayer, input: HTMLInputElement) {
		const choice = choices[layer.key];
		const from = Math.min(Number(input.value), choice.period - 1);
		setChoice(layer.key, { from });
		input.value = String(from);
	}

	function setTo(layer: SelectionLayer, input: HTMLInputElement) {
		const choice = choices[layer.key];
		const period = Math.max(Number(input.value), (choice.from ?? 0) + 1);
		setChoice(layer.key, { period });
		input.value = String(period);
	}
```

- [ ] **Step 7: Card markup.**
  - In the `{#each layers as layer (layer.key)}` block, after `{@const period = …}`, add:

```svelte
							{@const changing = (choice?.show ?? 'year') !== 'year' && choice?.from !== undefined}
```

  - Inside `<div class="layer-fields">`, after the Measure radiogroup `</div>` and before the Time period label, add:

```svelte
											{#if layer.periods.length > 1}
												<span class="field-label" id="show-label-{layer.key}">Show</span>
												<div class="show-switch" role="radiogroup" aria-labelledby="show-label-{layer.key}">
													{#each SHOW_OPTIONS as opt (opt.value)}
														<button
															type="button"
															role="radio"
															aria-checked={(choice.show ?? 'year') === opt.value}
															class="show-option"
															onclick={() => setShow(layer, opt.value)}
														>{opt.label}</button>
													{/each}
												</div>
											{/if}
```

  - Change the Time period label text to `{changing ? 'Years' : 'Time period'}`.
  - Wrap the existing `{#if layer.periods.length > 1}` slider block so that, when `changing`, this renders instead:

```svelte
											{#if layer.periods.length > 1 && changing}
												<div class="flex items-center gap-2">
													<span class="period-value">{layer.periods[choice.from ?? 0]?.label}</span>
													<div class="period-track min-w-0 flex-1">
														{#each layer.periods as p, i (p.key)}
															<span
																class="period-tick {computed(layer.cells[choice.measure]?.[p.key]) ? '' : 'period-tick-missing'}"
																style="--at: {i / (layer.periods.length - 1)}"
																aria-hidden="true"
															></span>
														{/each}
														<input
															type="range"
															min="0"
															max={layer.periods.length - 1}
															step="1"
															value={choice.from}
															oninput={(e) => setFrom(layer, e.currentTarget)}
															aria-label="First year for {layer.title}"
															aria-valuetext={layer.periods[choice.from ?? 0]?.label}
															class="period-slider period-slider-dual"
														/>
														<input
															id="period-{layer.key}"
															type="range"
															min="0"
															max={layer.periods.length - 1}
															step="1"
															value={choice.period}
															oninput={(e) => setTo(layer, e.currentTarget)}
															aria-label="Last year for {layer.title}"
															aria-valuetext={period?.label}
															class="period-slider period-slider-dual"
														/>
													</div>
													<span class="period-value">{period?.label}</span>
												</div>
											{:else if layer.periods.length > 1}
												<!-- the existing single slider, unchanged -->
```

  Keep the existing single-slider markup and the `{:else}` one-period branch after it, unchanged.

- [ ] **Step 8: CSS.** Add to the `<style>` block, after the `.period-slider` rules:

```css
	/* One year | Difference | % change (GEO-200) */
	.show-switch {
		display: inline-flex;
		justify-self: start;
		border: 1px solid var(--border);
		border-radius: 4px;
		overflow: hidden;
	}
	.show-option {
		padding: 1px 8px;
		font-size: var(--text-xs);
		color: var(--muted-foreground);
	}
	.show-option[aria-checked='true'] {
		background: var(--primary);
		color: var(--primary-foreground);
		font-weight: 700;
	}
	.show-option:focus-visible { outline: 2px solid var(--ring); outline-offset: -2px; }
	/* Two handles on one track: the second input lies over the first, and only the thumbs take clicks */
	.period-slider-dual { pointer-events: none; }
	.period-slider-dual + .period-slider-dual { position: absolute; left: 0; top: 0; }
	.period-slider-dual::-webkit-slider-thumb { pointer-events: auto; }
	.period-slider-dual::-moz-range-thumb { pointer-events: auto; }
```

  If `.period-track` isn't `position: relative`, add that to its rule.

- [ ] **Step 9: Units in the legend and Summary.**
  - In `MapLegend.svelte`, add an optional prop: `unit?: string` in `Props`, and `let { palette, breaks, unit = '' }: Props = $props();`. Render the range as `{fmt(breaks[i])}{unit} – {fmt(breaks[i + 1])}{unit}`.
  - In `VisualizeStep.svelte`, pass `unit={unitOf(activeColumn)}` to `<MapLegend>`.
  - In the Summary, render Min, Max and Mean as `{fmt(stats.min)}{unitOf(activeColumn)}` (and the same for max and mean). Features stays as it is.

- [ ] **Step 10: Check.**

Run: `cd frontend && npx svelte-check --threshold error 2>&1 | grep -E "VisualizeStep|MapLegend"; bun test 2>&1 | tail -4`
Expected: no svelte-check lines for these files. The tests show only the 2 known errors.

- [ ] **Step 11: Leave the changes uncommitted.**

---

### Task 7: Index builder dialog and index cards

**Goal:** Users can add, edit and remove custom indices. Index cards map, hover, slide and show change like datasets. A dialog builds them with a live preview, and removing one also clears it from the popup, the map and the charts.

**Files:**
- Create: `frontend/src/lib/components/viz/IndexDialog.svelte`
- Modify: `frontend/src/lib/components/viz/ChartPanel.svelte` (add `removeColumns`)
- Modify: `frontend/src/lib/components/steps/VisualizeStep.svelte`

**Acceptance Criteria:**
- [ ] "+ Add custom index" under the Data list opens the dialog. Name and terms A and B are filled in; the formula defaults to `A / B`.
- [ ] The dialog reports these errors:
  - a missing or duplicate name;
  - a formula that doesn't parse;
  - a letter that isn't a term;
  - a formula that uses no term;
  - Same-year terms with no years in common.

  With no error, it shows "<range> · N features in <year> have a value", or "<range> · Loading values…" while inputs load.
- [ ] Add index puts an italic card at the end of the list and maps it. The card shows ✎, ✕ and the formula line; Show and the slider appear when the index has more than one period, with "Years all inputs have: first–last".
- [ ] ✎ reopens the dialog with the index filled in, and Save updates the card, map and charts in place.
- [ ] ✕ removes the card, takes it off hover, remaps to the first dataset if it was mapped, and removes its columns from charts.
- [ ] Polling (`syncChoices`) keeps the index cards' choices, and a mapped or hovered index.

**Verify:** `cd frontend && npx svelte-check --threshold error 2>&1 | grep -E "VisualizeStep|IndexDialog|ChartPanel"` → no output

**Steps:**

- [ ] **Step 1: `removeColumns` on ChartPanel.** In `frontend/src/lib/components/viz/ChartPanel.svelte`:
  - import `withoutColumns` from `#lib/utils/selectionColumns.js` (alongside the existing `cardColumns` import if there is one; otherwise add it);
  - add next to the other exported functions:

```ts
	/** Take columns that no longer exist out of the charts (a removed custom index, GEO-200) */
	export function removeColumns(drop: (col: string) => boolean) {
		chartCards = withoutColumns(chartCards, drop);
	}
```

- [ ] **Step 2: Create `frontend/src/lib/components/viz/IndexDialog.svelte`.**

```svelte
<script lang="ts">
	import { untrack } from 'svelte';
	import { Plus, X } from '@lucide/svelte';
	import * as Dialog from '#lib/components/ui/dialog/index.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import type { SelectionLayer } from '#lib/api.js';
	import { formulaColumns, parseFormula } from '#lib/formula.js';
	import { parseMeasure } from '#lib/utils/measures.js';
	import { indexPeriods, LETTERS, newIndexId, type IndexDef } from '#lib/utils/derivedColumns.js';

	// Builds or edits a custom index (GEO-200): lettered terms, each a
	// dataset's measure at a fixed period or at the index's own ("Same
	// year"), and a formula over the letters
	interface Props {
		open: boolean;
		/** The request's datasets */
		layers: SelectionLayer[];
		/** The index being edited, or null to add one */
		editing: IndexDef | null;
		/** The other indices' names */
		takenNames: string[];
		/** A line about what the index would show */
		preview: (def: IndexDef) => string;
		/** The index as it stands while it's valid, so its values can be fetched; null otherwise */
		onDraft: (def: IndexDef | null) => void;
		onSave: (def: IndexDef) => void;
	}

	let { open = $bindable(), layers, editing, takenNames, preview, onDraft, onSave }: Props = $props();

	type Row = { letter: string; option: string; period: string | null };
	const SEP = '\u0000';

	let name = $state('');
	let formula = $state('');
	let rows = $state<Row[]>([]);
	let draftId = newIndexId();

	const options = $derived(
		layers.flatMap((l) =>
			l.measures.map((m) => ({
				value: `${l.key}${SEP}${m.key}`,
				label: `${l.title} · ${parseMeasure(m.key, m.description).label}`
			}))
		)
	);

	function layerOf(option: string) {
		return layers.find((l) => l.key === option.split(SEP)[0]);
	}

	// "Same year" where the dataset has several; otherwise its one period
	function defaultPeriod(option: string): string | null {
		const periods = layerOf(option)?.periods ?? [];
		return periods.length > 1 ? null : (periods[0]?.key ?? null);
	}

	// Filled in each time the dialog opens
	$effect(() => {
		if (!open) return;
		untrack(() => {
			draftId = newIndexId();
			name = editing?.name ?? '';
			formula = editing?.formula ?? 'A / B';
			rows = editing
				? Object.entries(editing.terms).map(([letter, t]) => ({ letter, option: `${t.layer}${SEP}${t.measure}`, period: t.period }))
				: ['A', 'B'].map((letter, i) => {
						const option = options[Math.min(i, options.length - 1)]?.value ?? '';
						return { letter, option, period: defaultPeriod(option) };
					});
		});
	});

	const draft = $derived<IndexDef>({
		id: editing?.id ?? draftId,
		name: name.trim(),
		formula: formula.trim(),
		terms: Object.fromEntries(
			rows
				.filter((r) => r.option)
				.map((r) => {
					const [layer, measure] = r.option.split(SEP);
					return [r.letter, { layer, measure, period: r.period }];
				})
		)
	});

	const error = $derived.by(() => {
		if (!draft.name) return 'Give the index a name.';
		if (takenNames.includes(draft.name)) return 'Another index has that name.';
		let used: string[];
		try {
			used = formulaColumns(parseFormula(draft.formula));
		} catch (e) {
			return e instanceof Error ? e.message : "The formula can't be read.";
		}
		if (!used.length) return 'Use at least one term in the formula.';
		const missing = used.find((letter) => !(letter in draft.terms));
		if (missing) return `${missing} isn't a term.`;
		if (!indexPeriods(draft, layers).length) return 'The "Same year" terms have no years in common.';
		return '';
	});

	$effect(() => {
		onDraft(open && !error ? $state.snapshot(draft) : null);
	});

	function addTerm() {
		const letter = LETTERS.find((l) => !rows.some((r) => r.letter === l));
		if (!letter) return;
		const option = options[0]?.value ?? '';
		rows = [...rows, { letter, option, period: defaultPeriod(option) }];
	}

	function save(e: SubmitEvent) {
		e.preventDefault();
		if (error) return;
		onSave($state.snapshot(draft));
		open = false;
	}
</script>

<Dialog.Root bind:open>
	<Dialog.Content class="sm:max-w-md">
		<Dialog.Header>
			<Dialog.Title>{editing ? 'Edit custom index' : 'Add a custom index'}</Dialog.Title>
			<Dialog.Description>
				Combine your datasets with a formula. Each term is a dataset's measure for one year, or for the year the
				index's slider picks.
			</Dialog.Description>
		</Dialog.Header>
		<form class="space-y-3" onsubmit={save}>
			<label class="block text-xs font-bold">
				Name
				<Input bind:value={name} maxlength={80} class="mt-1" />
			</label>
			<fieldset class="space-y-2">
				<legend class="text-xs font-bold">Terms</legend>
				{#each rows as row, i (row.letter)}
					<div class="flex items-center gap-2">
						<span class="term-letter" aria-hidden="true">{row.letter}</span>
						<select
							class="index-select min-w-0 flex-1"
							aria-label="Term {row.letter}: dataset and measure"
							bind:value={row.option}
							onchange={() => (row.period = defaultPeriod(row.option))}
						>
							{#each options as o (o.value)}
								<option value={o.value}>{o.label}</option>
							{/each}
						</select>
						<select
							class="index-select w-28"
							aria-label="Term {row.letter}: year"
							value={row.period ?? ''}
							onchange={(e) => (row.period = e.currentTarget.value || null)}
						>
							{#if (layerOf(row.option)?.periods.length ?? 0) > 1}
								<option value="">Same year</option>
							{/if}
							{#each layerOf(row.option)?.periods ?? [] as p (p.key)}
								<option value={p.key}>{p.label}</option>
							{/each}
						</select>
						{#if i > 0}
							<Button
								variant="ghost"
								size="icon-sm"
								aria-label="Remove term {row.letter}"
								onclick={() => (rows = rows.filter((r) => r.letter !== row.letter))}
							>
								<X class="size-3.5" />
							</Button>
						{/if}
					</div>
				{/each}
				{#if rows.length < LETTERS.length}
					<Button variant="link" size="xs" class="px-0" onclick={addTerm}><Plus />Add term</Button>
				{/if}
			</fieldset>
			<label class="block text-xs font-bold">
				Formula
				<Input bind:value={formula} maxlength={300} class="mt-1 font-mono" />
			</label>
			<p class="text-xs text-muted-foreground">
				Use the term letters, numbers, + − × ÷ and ( ). Features missing an input, or dividing by zero, show as No
				data.
			</p>
			<p class="text-xs {error ? 'text-danger-text' : 'text-foreground'}" role="status">
				{error || preview(draft)}
			</p>
			<Dialog.Footer>
				<Button type="button" variant="outline" onclick={() => (open = false)}>Cancel</Button>
				<Button type="submit" disabled={!!error}>{editing ? 'Save' : 'Add index'}</Button>
			</Dialog.Footer>
		</form>
	</Dialog.Content>
</Dialog.Root>

<style>
	.term-letter {
		display: inline-flex;
		width: 22px;
		height: 22px;
		flex-shrink: 0;
		align-items: center;
		justify-content: center;
		border-radius: 4px;
		background: var(--primary);
		color: var(--primary-foreground);
		font-size: var(--text-xs);
		font-weight: 800;
	}
	.index-select {
		height: 32px;
		border: 1px solid var(--input);
		border-radius: 6px;
		background: var(--background);
		padding: 0 6px;
		font-size: var(--text-xs);
		color: var(--foreground);
	}
</style>
```

  If `text-danger-text` isn't a defined utility in this codebase (search `frontend/src` for `danger-text`), use the class the codebase uses for error text instead.

- [ ] **Step 3: Wire the dialog into `VisualizeStep.svelte`.**
  - Add the imports:
    - `import IndexDialog from '#lib/components/viz/IndexDialog.svelte';`
    - `dependsOnIndex`, `indexColumn`, `indexLayerKey`, `indexPeriods` and `usedLetters` from `#lib/utils/derivedColumns.js`;
    - `Pencil`, `Plus` and `X` from `@lucide/svelte`.
  - Add the state and helpers below `let indices`:

```ts
	let indexDialogOpen = $state(false);
	let editingIndex = $state<IndexDef | null>(null);
	// The dialog's index while it's valid: its inputs are fetched for the preview
	let draftIndex = $state<IndexDef | null>(null);

	function indexOf(key: string): IndexDef | undefined {
		return indices.find((i) => indexLayerKey(i.id) === key);
	}

	function openIndexDialog(def: IndexDef | null) {
		editingIndex = def;
		indexDialogOpen = true;
	}

	const draftInputs = $derived.by(() => {
		if (!draftIndex || !data) return [];
		const last = indexPeriods(draftIndex, data.layers).at(-1);
		return last ? realInputs([indexColumn(draftIndex.id, last.key)], data.layers, [draftIndex]) : [];
	});

	function previewOf(def: IndexDef): string {
		if (!data) return '';
		const periods = indexPeriods(def, data.layers);
		const last = periods.at(-1);
		if (!last) return '';
		const fixed = last.key === FIXED_PERIOD;
		const range = fixed ? 'One value' : periods.length > 1 ? `${periods[0].label}–${last.label}` : last.label;
		const col = indexColumn(def.id, last.key);
		const inputs = realInputs([col], data.layers, [def]);
		if (inputs.some((c) => computed(c) && !loadedCols.has(c) && !failedCols.has(c))) return `${range} · Loading values…`;
		const features = withDerived(data, [def], [col]).features;
		const n = Object.values(features).filter((f) => f[col] !== null && f[col] !== undefined).length;
		return `${range} · ${n.toLocaleString()} features${fixed ? '' : ` in ${last.label}`} have a value`;
	}

	function saveIndex(def: IndexDef) {
		const exists = indices.some((i) => i.id === def.id);
		indices = exists ? indices.map((i) => (i.id === def.id ? def : i)) : [...indices, def];
		const key = indexLayerKey(def.id);
		const count = data ? indexPeriods(def, data.layers).length : 1;
		const prev = choices[key];
		const kept =
			prev && prev.period < count
				? { ...prev, ...(prev.from !== undefined && prev.from >= prev.period ? { show: 'year' as const, from: undefined } : {}) }
				: { measure: 'index', period: Math.max(count - 1, 0) };
		choices = { ...choices, [key]: kept };
		if (!exists) mappedLayer = key;
		draftIndex = null;
	}

	function removeIndex(def: IndexDef) {
		const key = indexLayerKey(def.id);
		indices = indices.filter((i) => i.id !== def.id);
		const { [key]: _removed, ...rest } = choices;
		choices = rest;
		hoverLayers = new Set([...hoverLayers].filter((k) => k !== key));
		if (mappedLayer === key) mappedLayer = data?.layers[0]?.key ?? null;
		chartPanel?.removeColumns((col) => dependsOnIndex(col, def.id));
	}

	// "A / B · A = Lightning · Average, B = NDVI · max · 2015"
	function formulaLine(def: IndexDef): string {
		const parts = usedLetters(def).map((letter) => {
			const term = def.terms[letter];
			const layer = data?.layers.find((l) => l.key === term.layer);
			if (!layer) return `${letter} = a dataset no longer in the request`;
			const year = term.period ? layer.periods.find((p) => p.key === term.period)?.label : null;
			return `${letter} = ${layer.title} · ${measureLabel(layer, term.measure)}${year ? ` · ${year}` : ''}`;
		});
		return `${def.formula} · ${parts.join(', ')}`;
	}
```

  - Change `fetchColumns` to include the draft's inputs:

```ts
	const fetchColumns = $derived([...new Set([...realOf(wantedColumns), ...draftInputs])]);
```

  Declare `draftInputs` above `fetchColumns`.

- [ ] **Step 4: Keep index cards through polling.** In `syncChoices`, after the `for (const layer of next)` loop and before `choices = updated;`, add:

```ts
		// Custom indices aren't in the server's layers; their cards keep their choices
		for (const def of indices) {
			const key = indexLayerKey(def.id);
			if (choices[key]) updated[key] = choices[key];
		}
		const known = new Set([...next.map((l) => l.key), ...indices.map((def) => indexLayerKey(def.id))]);
```

  Then replace the two later membership checks:
  - `if (!next.some((l) => l.key === mappedLayer))` becomes `if (!mappedLayer || !known.has(mappedLayer))`;
  - the `hoverLayers` filter becomes `hoverLayers = new Set([...hoverLayers].filter((k) => known.has(k)));`.

- [ ] **Step 5: Index card markup.**
  - In the `{#each layers as layer (layer.key)}` block, add `{@const def = indexOf(layer.key)}` to the `@const` list.
  - On the title `<button>`, add `{def ? 'italic' : ''}` to its class list.
  - After the title button, before the `{#if mapped}` badge, add:

```svelte
									{#if def}
										<span class="hover-toggle flex shrink-0 items-center">
											<Button variant="ghost" size="icon-sm" class="size-6" aria-label="Edit {def.name}" onclick={() => openIndexDialog(def)}>
												<Pencil class="size-3.5" />
											</Button>
											<Button
												variant="ghost"
												size="icon-sm"
												class="size-6 hover:text-destructive"
												aria-label="Remove {def.name}"
												onclick={() => removeIndex(def)}
											>
												<X class="size-3.5" />
											</Button>
										</span>
									{/if}
```

  - After the header row's closing `</div>`, add:

```svelte
								{#if def}
									<p class="mt-0.5 text-xs text-muted-foreground [overflow-wrap:anywhere]">{formulaLine(def)}</p>
								{/if}
```

  - Wrap the Measure label and radiogroup in `{#if !def}` … `{/if}`.
  - After the time-period block, inside `.layer-fields`, add:

```svelte
											{#if def && layer.periods.length > 1}
												<p class="col-span-2 text-xs text-muted-foreground">
													Years all inputs have: {layer.periods[0].label}–{layer.periods[layer.periods.length - 1].label}
												</p>
											{/if}
```

  - After the `{#each}` block's closing `{/each}`, still inside the scrolling list `<div>`, add:

```svelte
						{#if data && data.layers.length}
							<Button variant="link" size="xs" class="px-0" onclick={() => openIndexDialog(null)}>
								<Plus />Add custom index
							</Button>
						{/if}
```

  - Render the dialog once, at the end of the component's markup:

```svelte
<IndexDialog
	bind:open={indexDialogOpen}
	layers={data?.layers ?? []}
	editing={editingIndex}
	takenNames={indices.filter((i) => i.id !== editingIndex?.id).map((i) => i.name)}
	preview={previewOf}
	onDraft={(def) => (draftIndex = def)}
	onSave={saveIndex}
/>
```

  The existing `syncChoices` picks an index card's default choice only for server layers. New indices get theirs in `saveIndex`, so nothing else is needed.

- [ ] **Step 6: Check.**

Run: `cd frontend && npx svelte-check --threshold error 2>&1 | grep -E "VisualizeStep|IndexDialog|ChartPanel"; bun test 2>&1 | tail -4`
Expected: no svelte-check lines. The tests show only the 2 known errors.

- [ ] **Step 7: Leave the changes uncommitted.**

---

### Task 8: Indices and change settings in the saved view

**Goal:** Copy share link saves each card's change settings and the indices, with mapped and hover pointing at indices. Opening a link restores them, dropping what no longer fits.

**Files:**
- Modify: `frontend/src/lib/components/steps/VisualizeStep.svelte` (the `liveView` effect and `takeSavedChoices` / `syncChoices`)

**Acceptance Criteria:**
- [ ] `liveView` holds:
  - `choices[].show` and `from` (as period keys) for dataset cards that show a change;
  - `indices`, with term layers as refs and each index's `show`, `period` and `from`;
  - `mapped` and `hover` entries as `{index: n}` for indices.

  The `indices` key is left out when there are none.
- [ ] Opening a link with that view restores the indices (with new ids), their choices, each dataset's change view, and the mapped and hover indices.
- [ ] When a link is opened, an index whose term dataset, measure or period isn't in the request, or whose formula doesn't parse, is dropped, along with mapped and hover entries pointing to it.
- [ ] The saved view is applied once, at the first load with layers. Later polls don't re-apply it, so a card the user clicked stays mapped. This fixes an existing issue where `savedView` was never cleared.

**Verify:** `cd frontend && npx svelte-check --threshold error 2>&1 | grep VisualizeStep` → no output. Then Task 9's share-link check.

**Steps:**

- [ ] **Step 1: Save.** In the `liveView` effect:
  - Import `newIndexId` and `type IndexTerm` from `#lib/utils/derivedColumns.js`, and `type ViewTarget` from `#lib/visualizeView.js`.
  - Build refs from the real layers, `const refs = layerRefs(data?.layers ?? []);`.
  - Change the guard to `if (!data?.layers.length)`.
  - Add, inside the effect before `liveView.set`:

```ts
		const target = (key: string): ViewTarget | null => {
			if (!isIndexLayer(key)) return refs.get(key) ?? null;
			const n = indices.findIndex((i) => indexLayerKey(i.id) === key);
			return n >= 0 ? { index: n } : null;
		};
		const changeOf = (layer: SelectionLayer, choice: Choice | undefined) =>
			choice?.show && choice.show !== 'year' && choice.from !== undefined && layer.periods[choice.from]
				? { show: choice.show, from: layer.periods[choice.from].key }
				: {};
		const savedIndices = indices.flatMap((def) => {
			const terms: Record<string, { layer: LayerRef; measure: string; period: string | null }> = {};
			for (const [letter, t] of Object.entries(def.terms)) {
				const ref = refs.get(t.layer);
				if (!ref) return [];
				terms[letter] = { layer: ref, measure: t.measure, period: t.period };
			}
			const layer = layers.find((l) => l.key === indexLayerKey(def.id));
			const choice = choices[indexLayerKey(def.id)];
			const period = layer && choice ? layer.periods[choice.period]?.key : undefined;
			return [
				{
					name: def.name,
					formula: def.formula,
					terms,
					...(period ? { period } : {}),
					...(layer ? changeOf(layer, choice) : {})
				}
			];
		});
```

  Import `type LayerRef` from `#lib/visualizeView.js` if it isn't already.

  Then, in the object passed to `liveView.set`:
  - `mapped: mappedLayer ? target(mappedLayer) : null`;
  - `hover: [...hoverLayers].flatMap((k) => target(k) ?? [])`;
  - `choices`: iterate over `data.layers` (not `layers`), and spread `...changeOf(layer, choice)` into each entry;
  - add `...(savedIndices.length ? { indices: savedIndices } : {})`.

  If an index is dropped from `savedIndices` because its dataset is gone, the `{index: n}` positions would shift. To avoid that, compute `target` from the positions in `savedIndices`: keep a `Map<string, number>` filled while building `savedIndices` (index layer key → position), and use it in `target` instead of `indices.findIndex`.

- [ ] **Step 2: Restore.** Change `takeSavedChoices` to also restore indices and change settings, and to resolve `{index: n}` targets:

```ts
	function takeSavedChoices(next: SelectionLayer[]) {
		const view = savedView;
		if (!view) return null;
		// Taken once: polls must not restore it again (indices would come back
		// under new ids, and the saved mapped layer would undo the user's clicks)
		savedView = null;
		const refs = layerRefs(next);
		const saved: Record<string, Choice> = {};
		const changeFrom = (periods: { key: string }[], period: number, show?: ShowMode, from?: string) => {
			const f = from ? periods.findIndex((p) => p.key === from) : -1;
			return show && show !== 'year' && f >= 0 && f < period ? { show, from: f } : {};
		};
		for (const c of view.choices) {
			const key = layerKeyOf(refs, c.layer);
			const layer = next.find((l) => l.key === key);
			const period = layer?.periods.findIndex((p) => p.key === c.period) ?? -1;
			if (key && layer && period >= 0) {
				saved[key] = { measure: c.measure, period, ...changeFrom(layer.periods, period, c.show, c.from) };
			}
		}
		const restored: IndexDef[] = [];
		const indexKeys: (string | null)[] = [];
		for (const vi of view.indices ?? []) {
			const terms: Record<string, IndexTerm> = {};
			let fits = true;
			for (const [letter, t] of Object.entries(vi.terms)) {
				const key = layerKeyOf(refs, t.layer);
				const layer = next.find((l) => l.key === key);
				if (
					!key ||
					!layer ||
					!layer.measures.some((m) => m.key === t.measure) ||
					(t.period !== null && !layer.periods.some((p) => p.key === t.period))
				) {
					fits = false;
					break;
				}
				terms[letter] = { layer: key, measure: t.measure, period: t.period };
			}
			const def: IndexDef = { id: newIndexId(), name: vi.name, formula: vi.formula, terms };
			const used = fits ? usedLetters(def) : [];
			const periods = fits ? indexPeriods(def, next) : [];
			if (!used.length || used.some((l) => !(l in terms)) || !periods.length) {
				indexKeys.push(null);
				continue;
			}
			restored.push(def);
			const key = indexLayerKey(def.id);
			indexKeys.push(key);
			const found = periods.findIndex((p) => p.key === vi.period);
			const period = found >= 0 ? found : periods.length - 1;
			saved[key] = { measure: 'index', period, ...changeFrom(periods, period, vi.show, vi.from) };
		}
		const keyOf = (t: ViewTarget | null) =>
			!t ? null : 'index' in t ? (indexKeys[t.index] ?? null) : layerKeyOf(refs, t);
		return {
			choices: saved,
			indices: restored,
			mapped: keyOf(view.mapped),
			hover: view.hover.map(keyOf).filter((k): k is string => !!k)
		};
	}
```

  In `syncChoices`, right after `const saved = …`, add:

```ts
		if (saved?.indices.length) indices = saved.indices;
```

  In the index-choice loop added in Task 7, step 4, read `choices[key] ?? saved?.choices[key]`:

```ts
		for (const def of indices) {
			const key = indexLayerKey(def.id);
			const kept = choices[key] ?? saved?.choices[key];
			if (kept) updated[key] = kept;
		}
```

  `indices` is read after the assignment above, so restored indices are included.

- [ ] **Step 3: Check.**

Run: `cd frontend && npx svelte-check --threshold error 2>&1 | grep VisualizeStep; bun test 2>&1 | tail -4`
Expected: no svelte-check lines. The tests show only the 2 known errors.

- [ ] **Step 4: Leave the changes uncommitted.**

---

### Task 9: End-to-end check in the running app

**Goal:** See change views, indices, charts and a restored share link working in the local app, through headless Chrome screenshots.

**Files:**
- No source changes, unless a bug is found (fix it in the file concerned, and say so in the report).
- Scratch: `/tmp/claude-1000/s/197846977228/scratchpad/cdp/` (the existing `shoot.ts`, `setup.py` and `compose.*.yml`).

**Acceptance Criteria:**
- [ ] A screenshot of a dataset in Difference, with a Red → Blue legend centred on zero and the label "· Difference <from>–<to>".
- [ ] A screenshot of a dataset in % change, with `%` on the legend values.
- [ ] A screenshot of the index dialog with a valid preview line, and of the resulting italic index card, mapped.
- [ ] A screenshot of the Charts tab with a histogram of the index.
- [ ] A share link saved from that state reopens with the same change view and index. The view is checked by fetching `/api/analytics/shares/<id>/` and finding `indices` and `show` in `recipe.view`.
- [ ] `bun test` shows only the 2 known errors. `svelte-check` shows no errors outside `sitemap.xml`. The backend `analytics` tests pass.

**Verify:** the screenshots under `/tmp/claude-1000/s/197846977228/scratchpad/cdp/geo200-*.png`, plus the test output

**Steps:**

- [ ] **Step 1: Point the local frontend at the worktree.**

```bash
cd /tmp/claude-1000/s/197846977228/scratchpad && sed 's/viz-controls/geo-200/g' compose.vizcontrols.yml > compose.geo200.yml
cd /home/userx/work/geoquery/geoquery-update && sudo docker compose -f docker-compose.yml -f /tmp/claude-1000/s/197846977228/scratchpad/compose.geo200.yml up -d frontend backend
```

- [ ] **Step 2: Make a share link whose view already has a change view and an index.** Use `setup.py` in the scratchpad as the template. It creates a session and a share with `normalize_recipe`, `share_id` and `SharedRecipe`, and needs `extractTypes`. Add a `view` with:
  - `choices[0]` with `"show": "diff"` and a `from` period key;
  - one index over two of the request's datasets, with Same-year terms;
  - `"mapped": {"index": 0}`.

  Run it as the earlier setup was run, and note the share id it prints.

- [ ] **Step 3: Screenshots.** Copy `shoot.ts` to `shoot-geo200.ts`. Load `http://localhost:5173/app/<share>?to=visualize` once, at 1400×900. Then:
  1. Screenshot `geo200-index.png`, with the index mapped.
  2. Click the dataset card, so it's mapped in Difference. Screenshot `geo200-diff.png`.
  3. Click its `% change` button. Screenshot `geo200-pct.png`.
  4. Click "Add custom index". Screenshot `geo200-dialog.png`.
  5. Press Escape, open the Charts tab, add a Distribution chart of the index. Screenshot `geo200-charts.png`.

  Read each PNG and check it against the acceptance criteria.

- [ ] **Step 4: The share link round-trip.**
  - In the page, click "Copy share link" and read the new link's id. The CDP script can read it from the button's network request, which is a POST to `/api/analytics/shares/`.
  - Fetch the new link with `curl -s -b sessionid=<session> http://localhost:8000/api/analytics/shares/<id>/`, and confirm that `recipe.view.indices[0].formula` and `recipe.view.choices[0].show` are present.

- [ ] **Step 5: The full test runs.**

```bash
cd /home/userx/work/geoquery/geoquery-update/.worktrees/geo-200/frontend && bun test 2>&1 | tail -4 && npx svelte-check --threshold error 2>&1 | tail -3
cd /home/userx/work/geoquery/geoquery-update && sudo docker compose run --rm -T -v /home/userx/work/geoquery/geoquery-update/.worktrees/geo-200/backend:/app/backend backend uv run python manage.py test analytics visualize
```

Expected: the frontend shows only the 2 known errors, svelte-check shows only the `sitemap.xml` error, and the backend prints `OK`.

- [ ] **Step 6: Report** the screenshots and test results to the user. Do not commit.
