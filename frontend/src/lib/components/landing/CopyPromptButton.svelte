<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import { Bot, Check, Copy } from '@lucide/svelte';
	import { MCP_PROMPT } from './examples.js';

	// Copies a first message for an AI assistant (MCP_PROMPT). A generic
	// assistant icon stands in for the assistants it works with: Anthropic,
	// OpenAI and Google all require permission to show their logos.
	// `onDark` is the hero's version: outlined in light on the dark green.
	let { onDark = false }: { onDark?: boolean } = $props();

	let copied = $state(false);
	let timer: ReturnType<typeof setTimeout> | undefined;

	async function copy() {
		try {
			await navigator.clipboard.writeText(MCP_PROMPT);
		} catch {
			// No clipboard (an insecure origin): show the prompt to copy by hand
			window.prompt('Copy this prompt into your AI assistant:', MCP_PROMPT);
			return;
		}
		copied = true;
		clearTimeout(timer);
		timer = setTimeout(() => (copied = false), 2000);
	}
</script>

<Button
	variant="outline"
	size="lg"
	class={onDark ? 'border-sage-gray bg-transparent text-cream hover:bg-white/10 hover:text-cream' : ''}
	onclick={copy}
>
	{#if copied}<Check aria-hidden="true" />{:else}<Copy aria-hidden="true" />{/if}
	<span aria-live="polite">{copied ? 'Copied' : 'Copy prompt'}</span>
	<span class="ml-1 flex items-center border-l pl-3 {onDark ? 'border-sage-gray' : 'border-input'}" aria-hidden="true">
		<Bot class="size-4" />
	</span>
	<span class="sr-only">for Claude, ChatGPT or Gemini</span>
</Button>
