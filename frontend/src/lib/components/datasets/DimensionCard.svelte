<script lang="ts">
	import * as Card from '#lib/components/ui/card/index.js';
	import { Checkbox } from '#lib/components/ui/checkbox/index.js';
	import { Label } from '#lib/components/ui/label/index.js';
	import { ScrollArea } from '#lib/components/ui/scroll-area/index.js';
	import { MISSING_CARD } from './optionsHelp.js';
	import MissingNote from './MissingNote.svelte';

	// One dimension of a dataset group (GEO-52), e.g. Sex or Age band: a
	// checkbox per value. The group's members are the cross product of the
	// values ticked in every dimension.
	interface Props {
		name: string;
		values: string[];
		selected: string[];
		onChange: (selected: string[]) => void;
		missing?: boolean;
		/** A second line per value, e.g. its units when they differ by this dimension */
		hints?: Record<string, string | null>;
	}

	let { name, values, selected, onChange, missing = false, hints }: Props = $props();

	// Shift-click selects a range from the last value clicked
	let lastClicked = $state<number | null>(null);
	const allSelected = $derived(selected.length === values.length);

	function toggle(index: number, event?: MouseEvent) {
		const value = values[index];
		const adding = !selected.includes(value);
		let next: string[];
		if (event?.shiftKey && lastClicked !== null) {
			const range = values.slice(Math.min(lastClicked, index), Math.max(lastClicked, index) + 1);
			next = adding ? [...new Set([...selected, ...range])] : selected.filter((v) => !range.includes(v));
		} else {
			next = adding ? [...selected, value] : selected.filter((v) => v !== value);
		}
		lastClicked = index;
		// Kept in the group's order
		onChange(values.filter((v) => next.includes(v)));
	}

	function toggleAll() {
		lastClicked = null;
		onChange(allSelected ? [] : [...values]);
	}
</script>

<Card.Root class="w-56 max-w-full gap-2 {missing ? MISSING_CARD : ''}">
	<Card.Header class="pb-0">
		<Card.Title class="text-sm">
			{name}
			<span class="ml-1 text-xs text-muted-foreground">({selected.length}/{values.length})</span>
		</Card.Title>
		{#if missing}<MissingNote />{/if}
	</Card.Header>
	<Card.Content class="pt-0">
		<ScrollArea class={values.length > 10 ? 'h-64' : ''}>
			<div class="space-y-2 pr-3">
				<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
				<div class="flex cursor-pointer items-center gap-2 border-b pb-2" onclick={toggleAll}>
					<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
					<span onclick={(e) => e.stopPropagation()}>
						<Checkbox checked={allSelected} onCheckedChange={toggleAll} aria-label="All {name}" />
					</span>
					<Label class="cursor-pointer text-xs font-bold">All {name}</Label>
				</div>
				{#each values as value, i (value)}
					<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
					<div class="flex cursor-pointer gap-2 {hints ? 'items-start' : 'items-center'}" onclick={(e) => toggle(i, e)}>
						<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
						<span onclick={(e) => { e.stopPropagation(); toggle(i, e); }}>
							<Checkbox checked={selected.includes(value)} onCheckedChange={() => {}} aria-label={hints?.[value] ? `${name}: ${value} (${hints[value]})` : `${name}: ${value}`} />
						</span>
						<div class="flex min-w-0 flex-col">
							<Label class="cursor-pointer select-none text-xs font-normal">{value}</Label>
							{#if hints?.[value]}
								<span class="text-[11px] leading-tight text-muted-foreground">{hints[value]}</span>
							{/if}
						</div>
					</div>
				{/each}
			</div>
		</ScrollArea>
	</Card.Content>
</Card.Root>
