<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import { Check, Copy } from '@lucide/svelte';
	import { MCP_PROMPT } from './examples.js';
	import claude from '#lib/assets/landing/claude.svg';
	import openai from '#lib/assets/landing/openai.svg';
	import openaiWhite from '#lib/assets/landing/openai_white.svg';
	import gemini from '#lib/assets/landing/gemini.svg';

	// Copies a first message for an AI assistant (MCP_PROMPT), with the logos
	// of the assistants it works with. `onDark` is the hero's version: outlined
	// in light on the dark green, where the OpenAI mark is always white.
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
	<span class="ml-1 flex items-center gap-2 border-l pl-3 {onDark ? 'border-sage-gray' : 'border-input'}" aria-hidden="true">
		<img src={claude} alt="" class="h-4 w-auto" />
		{#if onDark}
			<img src={openaiWhite} alt="" class="h-4 w-auto" />
		{:else}
			<img src={openai} alt="" class="h-4 w-auto dark:hidden" />
			<img src={openaiWhite} alt="" class="hidden h-4 w-auto dark:block" />
		{/if}
		<img src={gemini} alt="" class="h-4 w-auto" />
	</span>
	<span class="sr-only">for Claude, ChatGPT or Gemini</span>
</Button>
