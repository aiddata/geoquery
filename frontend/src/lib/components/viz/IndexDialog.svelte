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
			// A term whose dataset (or measure) has left the request starts over
			// on the first one, rather than showing it while holding the old one
			const first = options[0]?.value ?? '';
			rows = editing
				? Object.entries(editing.terms).map(([letter, t]) => {
						const option = `${t.layer}${SEP}${t.measure}`;
						return options.some((o) => o.value === option)
							? { letter, option, period: t.period }
							: { letter, option: first, period: defaultPeriod(first) };
					})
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
	<!-- One column that can shrink below its content, so long dataset names
	     narrow the selects instead of running out of the panel -->
	<Dialog.Content class="box-border w-[min(640px,calc(100vw_-_2rem))] max-w-none grid-cols-[minmax(0,1fr)] sm:max-w-none">
		<Dialog.Header>
			<Dialog.Title>{editing ? 'Edit custom index' : 'Add a custom index'}</Dialog.Title>
			<Dialog.Description>
				Combine your datasets with a formula. Each term is a dataset's measure for one year, or for the year the
				index's slider picks.
			</Dialog.Description>
		</Dialog.Header>
		<form class="min-w-0 space-y-3" onsubmit={save}>
			<label class="block text-xs font-bold">
				Name
				<Input bind:value={name} maxlength={80} class="mt-1" />
			</label>
			<fieldset class="min-w-0 space-y-2">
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
							class="index-select w-28 shrink-0"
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
		min-width: 0;
		box-sizing: border-box;
		height: 32px;
		border: 1px solid var(--input);
		border-radius: 6px;
		background: var(--background);
		padding: 0 6px;
		font-size: var(--text-xs);
		color: var(--foreground);
	}
</style>
