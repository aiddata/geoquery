<script lang="ts">
	import * as Alert from '#lib/components/ui/alert/index.js';
	import { TriangleAlert, CircleAlert } from '@lucide/svelte';
	import { requestSize } from '#lib/stores/requestLimit.js';

	interface Props {
		/**
		 * Where it's shown. On the boundary page it warns while there is still time
		 * to change the selection; on Review it says why the request can't be sent.
		 */
		context: 'boundaries' | 'review';
	}

	let { context }: Props = $props();

	const n = (value: number) => value.toLocaleString();
</script>

{#if $requestSize.over && $requestSize.limit !== null}
	{@const over = $requestSize.features - $requestSize.limit}
	<Alert.Root variant={context === 'review' ? 'destructive' : 'warning'} role="alert">
		{#if context === 'review'}<CircleAlert />{:else}<TriangleAlert />{/if}
		<Alert.Title>
			{context === 'review' ? 'This request is too large to submit' : 'Over the request size limit'}
		</Alert.Title>
		<Alert.Description>
			<p>
				You've selected {n($requestSize.features)} features across {n($requestSize.sets)} boundary sets,
				{n(over)} more than the {n($requestSize.limit)} a request can hold across several boundary sets.
				One whole boundary set, of any size, is always allowed.
			</p>
			<p>
				{context === 'review' ? 'To submit, go back and remove' : 'Remove'} boundary sets until the selection
				is {n($requestSize.limit)} features or fewer, or keep just one boundary set. If you need more, ask the
				GeoQuery team for access to larger requests.
			</p>
		</Alert.Description>
	</Alert.Root>
{/if}
