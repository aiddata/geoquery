<script lang="ts">
	import { onMount } from 'svelte';
	import * as Alert from '#lib/components/ui/alert/index.js';
	import * as Dialog from '#lib/components/ui/dialog/index.js';
	import { Badge } from '#lib/components/ui/badge/index.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Checkbox } from '#lib/components/ui/checkbox/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { Label } from '#lib/components/ui/label/index.js';
	import OptionSelect from '#lib/components/viz/OptionSelect.svelte';
	import { createApiKey, listApiKeys, revokeApiKey, type ApiKey } from '#lib/api.js';
	import { Check, CircleAlert, Copy, KeyRound, Plus } from '@lucide/svelte';

	const EXPIRY = [
		{ value: '30', label: '30 days' },
		{ value: '90', label: '90 days' },
		{ value: '365', label: '1 year' },
		{ value: 'never', label: 'Never' }
	];

	let keys = $state<ApiKey[]>([]);
	let loading = $state(true);
	let error = $state('');

	let createOpen = $state(false);
	let name = $state('');
	let canSubmit = $state(false);
	let expiry = $state('365');
	let creating = $state(false);
	let createError = $state('');
	// The new key, held only while the dialog showing it is open
	let created = $state('');
	let copied = $state(false);

	let revoking = $state<ApiKey | null>(null);
	let revokeBusy = $state(false);
	let revokeError = $state('');

	onMount(async () => {
		try {
			keys = await listApiKeys();
		} catch (e: any) {
			error = e.message;
		} finally {
			loading = false;
		}
	});

	const day = (iso: string) =>
		new Date(iso).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' });

	function openCreate() {
		name = '';
		canSubmit = false;
		expiry = '365';
		createError = '';
		created = '';
		copied = false;
		createOpen = true;
	}

	async function handleCreate() {
		if (!name.trim() || creating) return;
		creating = true;
		createError = '';
		try {
			const { key, ...record } = await createApiKey({
				name: name.trim(),
				can_submit: canSubmit,
				expires_in_days: expiry === 'never' ? null : Number(expiry)
			});
			keys = [record, ...keys];
			created = key;
		} catch (e: any) {
			createError = e.message;
		} finally {
			creating = false;
		}
	}

	async function copy() {
		try {
			await navigator.clipboard.writeText(created);
			copied = true;
		} catch {
			// No clipboard (an insecure origin): the field is there to copy by hand
			document.querySelector<HTMLInputElement>('#new-api-key')?.select();
		}
	}

	async function handleRevoke() {
		const key = revoking;
		if (!key) return;
		revokeBusy = true;
		revokeError = '';
		try {
			await revokeApiKey(key.id);
			keys = keys.filter((k) => k.id !== key.id);
			revoking = null;
		} catch (e: any) {
			revokeError = e.message;
		} finally {
			revokeBusy = false;
		}
	}
</script>

<div class="card-surface mt-4 p-6">
	<h2 class="mb-1 text-h4">API keys</h2>
	<p class="mb-4 text-sm text-muted-foreground">
		For using GeoQuery from Python or other tools. A key acts as your account, so keep it private
		and revoke any you no longer use. See the
		<a class="underline underline-offset-2" href="/docs/using-geoquery/api/">API guide</a>.
	</p>

	{#if loading}
		<p class="text-muted-foreground">Loading…</p>
	{:else}
		{#if error}
			<Alert.Root variant="destructive" class="mb-4">
				<CircleAlert />
				<Alert.Description>{error}</Alert.Description>
			</Alert.Root>
		{/if}
		{#if keys.length > 0}
			<ul class="mb-4 space-y-2">
				{#each keys as key (key.id)}
					<li class="flex items-center justify-between gap-2 rounded-md border p-3">
						<div class="flex min-w-0 items-start gap-2">
							<KeyRound class="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
							<div class="min-w-0">
								<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
									<span class="truncate text-sm font-bold">{key.name}</span>
									<code class="text-xs text-muted-foreground">{key.start}…</code>
									{#if key.expired}
										<Badge variant="warning">expired</Badge>
									{:else if key.can_submit}
										<Badge variant="secondary">can submit</Badge>
									{/if}
								</div>
								<p class="text-xs text-muted-foreground">
									Created {day(key.created_at)} ·
									{key.last_used_at ? `last used ${day(key.last_used_at)}` : 'never used'} ·
									{#if key.expires_at}
										{key.expired ? 'expired' : 'expires'} {day(key.expires_at)}
									{:else}
										doesn't expire
									{/if}
								</p>
							</div>
						</div>
						<Button
							variant="ghost"
							size="sm"
							class="shrink-0 text-destructive hover:text-destructive"
							aria-label="Revoke {key.name}"
							onclick={() => {
								revokeError = '';
								revoking = key;
							}}
						>
							Revoke
						</Button>
					</li>
				{/each}
			</ul>
		{/if}
		<Button variant="outline" onclick={openCreate}>
			<Plus />
			Create a key
		</Button>
	{/if}
</div>

<Dialog.Root
	bind:open={createOpen}
	onOpenChange={(open) => {
		if (!open) created = '';
	}}
>
	<!-- Once the key is showing, a stray click outside mustn't lose it -->
	<Dialog.Content interactOutsideBehavior={created ? 'ignore' : 'close'}>
		{#if created}
			<Dialog.Header>
				<Dialog.Title>Copy your new key</Dialog.Title>
				<Dialog.Description>
					This is the only time it's shown. Store it like a password, not in code you share.
				</Dialog.Description>
			</Dialog.Header>
			<div class="flex gap-2">
				<Input
					id="new-api-key"
					readonly
					value={created}
					aria-label="New API key"
					class="flex-1 font-mono text-sm"
					onfocus={(e) => e.currentTarget.select()}
				/>
				<Button variant="outline" onclick={copy}>
					{#if copied}<Check aria-hidden="true" />{:else}<Copy aria-hidden="true" />{/if}
					<span aria-live="polite">{copied ? 'Copied' : 'Copy'}</span>
				</Button>
			</div>
			<p class="text-sm text-muted-foreground">
				In Python, set it as the environment variable <code>GEOQUERY_API_KEY</code>.
			</p>
			<Dialog.Footer>
				<Button onclick={() => { createOpen = false; created = ''; }}>Done</Button>
			</Dialog.Footer>
		{:else}
			<Dialog.Header>
				<Dialog.Title>Create an API key</Dialog.Title>
				<Dialog.Description>
					It can read everything your account can see in GeoQuery.
				</Dialog.Description>
			</Dialog.Header>
			<form
				class="grid gap-4"
				onsubmit={(e) => {
					e.preventDefault();
					handleCreate();
				}}
			>
				<div class="grid gap-2">
					<Label for="api-key-name">Name</Label>
					<Input
						id="api-key-name"
						maxlength={100}
						placeholder="Where you'll use it, such as “Lab server”"
						bind:value={name}
						disabled={creating}
					/>
				</div>
				<div class="grid gap-2">
					<span class="text-sm font-bold" aria-hidden="true">Expires after</span>
					<OptionSelect
						label="Expires after"
						class="w-40"
						options={EXPIRY}
						value={expiry}
						onchange={(v) => (expiry = v)}
					/>
				</div>
				<div class="flex items-start gap-2">
					<Checkbox id="api-key-submit" bind:checked={canSubmit} disabled={creating} class="mt-0.5" />
					<Label for="api-key-submit" class="font-normal">
						Also let it submit requests, which are created under your account
					</Label>
				</div>
				{#if createError}
					<Alert.Root variant="destructive">
						<CircleAlert />
						<Alert.Description>{createError}</Alert.Description>
					</Alert.Root>
				{/if}
				<Dialog.Footer>
					<Button type="button" variant="outline" onclick={() => (createOpen = false)} disabled={creating}>
						Cancel
					</Button>
					<Button type="submit" disabled={!name.trim() || creating}>
						{creating ? 'Creating…' : 'Create key'}
					</Button>
				</Dialog.Footer>
			</form>
		{/if}
	</Dialog.Content>
</Dialog.Root>

<Dialog.Root bind:open={() => revoking !== null, (open) => { if (!open) revoking = null; }}>
	<Dialog.Content>
		<Dialog.Header>
			<Dialog.Title>Revoke “{revoking?.name}”?</Dialog.Title>
			<Dialog.Description>
				Anything using this key stops working at once. This can't be undone.
			</Dialog.Description>
		</Dialog.Header>
		{#if revokeError}
			<Alert.Root variant="destructive">
				<CircleAlert />
				<Alert.Description>{revokeError}</Alert.Description>
			</Alert.Root>
		{/if}
		<Dialog.Footer>
			<Button variant="outline" onclick={() => (revoking = null)} disabled={revokeBusy}>Cancel</Button>
			<Button variant="destructive" onclick={handleRevoke} disabled={revokeBusy}>
				{revokeBusy ? 'Revoking…' : 'Revoke key'}
			</Button>
		</Dialog.Footer>
	</Dialog.Content>
</Dialog.Root>
