<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { Button } from '#lib/components/ui/button/index.js';
	import * as DropdownMenu from '#lib/components/ui/dropdown-menu/index.js';
	import { auth, signOut } from '#lib/stores/auth.js';
	import { loginWithGitHub } from '#lib/allauth.js';
	import { themePreference, type ThemePreference } from '#lib/stores/theme.js';
	import { BarChart2, History, LogIn, LogOut, Monitor, Moon, Sun, UserRound } from '@lucide/svelte';

	// System first: it's the default, and follows the device's own setting
	const themes: { value: ThemePreference; label: string; icon: typeof Sun }[] = [
		{ value: 'system', label: 'System', icon: Monitor },
		{ value: 'light', label: 'Light', icon: Sun },
		{ value: 'dark', label: 'Dark', icon: Moon }
	];
	const currentTheme = $derived(themes.find((t) => t.value === $themePreference) ?? themes[0]);

	let signingIn = $state(false);

	async function handleSignIn() {
		signingIn = true;
		try {
			await loginWithGitHub(page.url.pathname);
		} catch {
			signingIn = false;
		}
	}

	async function handleSignOut() {
		await signOut();
		goto('/app');
	}
</script>

<!-- In the menu whether or not you're signed in. Signed in, the theme is
     saved to the account (stores/themeSync); signed out, to this browser. -->
{#snippet siteLinks()}
	<DropdownMenu.Sub>
		<DropdownMenu.SubTrigger>
			<currentTheme.icon />
			Theme
			<span class="ml-auto text-xs text-muted-foreground">{currentTheme.label}</span>
		</DropdownMenu.SubTrigger>
		<DropdownMenu.SubContent class="w-40">
			<DropdownMenu.RadioGroup bind:value={$themePreference}>
				{#each themes as theme (theme.value)}
					<DropdownMenu.RadioItem value={theme.value}>
						<theme.icon />
						{theme.label}
					</DropdownMenu.RadioItem>
				{/each}
			</DropdownMenu.RadioGroup>
		</DropdownMenu.SubContent>
	</DropdownMenu.Sub>
	<DropdownMenu.Item onclick={() => goto('/stats')}>
		<BarChart2 />
		Usage and Status
	</DropdownMenu.Item>
{/snippet}

<!-- Rendered from the first paint, signed in or not, so it arrives with the
     rest of the header instead of after the session check. Only the menu's
     contents depend on that check. -->
<DropdownMenu.Root>
	<DropdownMenu.Trigger>
		{#snippet child({ props })}
			<Button {...props} variant="ghost">
				<UserRound />
				<span class="sr-only max-w-40 truncate sm:not-sr-only">
					Account
				</span>
			</Button>
		{/snippet}
	</DropdownMenu.Trigger>
	<DropdownMenu.Content align="end" class="w-56">
		{#if $auth.status === 'authenticated'}
			<DropdownMenu.Label class="truncate font-normal">
				{$auth.user.email}
			</DropdownMenu.Label>
			<DropdownMenu.Separator />
			<DropdownMenu.Item onclick={() => goto('/account')}>
				<UserRound />
				Account
			</DropdownMenu.Item>
			<DropdownMenu.Item onclick={() => goto('/requests')}>
				<History />
				My Requests
			</DropdownMenu.Item>
			<DropdownMenu.Separator />
			{@render siteLinks()}
			<DropdownMenu.Separator />
			<DropdownMenu.Item onclick={handleSignOut}>
				<LogOut />
				Sign out
			</DropdownMenu.Item>
		{:else if $auth.status === 'anonymous'}
			<!-- Signed out: sign in, or get an emailed link to past requests,
			     which needs no account -->
			<DropdownMenu.Item onclick={handleSignIn} disabled={signingIn}>
				<LogIn />
				Sign in
			</DropdownMenu.Item>
			<DropdownMenu.Item onclick={() => goto('/requests')}>
				<History />
				Past Requests
			</DropdownMenu.Item>
			<DropdownMenu.Separator />
			{@render siteLinks()}
		{:else}
			<!-- Still checking the session (a moment after a full page load) -->
			{@render siteLinks()}
		{/if}
	</DropdownMenu.Content>
</DropdownMenu.Root>
