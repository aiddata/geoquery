import { describe, expect, test } from 'bun:test';
import { evaluateFormula, formulaColumns, normalizeFormula, parseFormula } from './formula';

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
		expect(() => parseFormula('pop')).toThrow('"pop" isn\'t a term: use a term letter like A, or a [column]');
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

	test('en dash and middle dot are accepted', () => {
		expect(run('A – B', { A: 3, B: 2 })).toBe(1);
		expect(run('A · B', { A: 3, B: 2 })).toBe(6);
	});

	test('precedence with unary minus', () => {
		expect(run('-A * B', { A: 3, B: 5 })).toBe(-15);
		expect(run('2 - -A', { A: 3, B: 5 })).toBe(5);
		expect(run('[a.b] + A', { 'a.b': 4, A: 3 })).toBe(7);
	});
});

describe('normalizeFormula', () => {
	test('aliases become plain arithmetic and whitespace collapses', () => {
		expect(normalizeFormula('  A · B\t÷  (C − D – 1) × 2\n')).toBe('A * B / (C - D - 1) * 2');
	});

	test('a normalised formula reads the same', () => {
		const f = 'A × B ÷ C';
		expect(run(normalizeFormula(f), { A: 6, B: 2, C: 3 })).toBe(run(f, { A: 6, B: 2, C: 3 }));
	});
});
