<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import { Badge } from '#lib/components/ui/badge/index.js';
	import UserMenu from '#lib/components/layout/UserMenu.svelte';
	import { canVisualize, visualizeStepOffered } from '#lib/stores/visualize.js';
	import { page } from '$app/state';
	import * as DropdownMenu from '#lib/components/ui/dropdown-menu/index.js';
	import { ChevronUp, Map, Menu as MenuIcon } from '@lucide/svelte';
	import aiddataLogo from '#lib/assets/aiddata_logo.svg';
	import aiddataLogoWhite from '#lib/assets/aiddata_logo_white.png';
	import geoqueryText from '#lib/assets/geoquery_text.svg';

	// Shown as text links on wide screens and in the menu on narrower ones.
	// The same four links, in the same order, as the docs' header
	// (overrides/partials/header.html), so moving between the two feels like
	// one site. The docs are served from this origin under /about/, /docs/ and
	// /updates/ (the chart's proxy sends those paths to them; in development,
	// Vite's proxy with DOCS_URL set), so the links stay in this tab and the
	// map keeps its state. `docs` marks the ones that aren't routes here: they
	// load the page rather than go through the client router.
	type NavLink = { label: string; href?: string; external?: boolean; docs?: boolean; onclick?: () => void };
	const navLinks: NavLink[] = [
		// The request steps: the map, then customize and review
		{ label: 'Home', href: '/' },
		// AidData's page, the data documentation, research and policies
		{ label: 'About', href: '/about/', docs: true },
		{ label: 'Docs', href: '/docs/', docs: true },
		// The news page: markdown posts in docs/updates/posts/, published with the docs.
		{ label: 'Updates', href: '/updates/', docs: true }
		// Past Requests is in the Account menu, signed in or not.
	];

	// The visualize step (beta), first in the navigation for those who have
	// it. It maps the boundaries and datasets chosen in the request steps, so
	// like the step's own header in the request panel it opens once there's
	// something to map. The request steps need no bar of their own: the
	// request panel on each step page shows where you are (GEO-149).
	const showViz = $derived($visualizeStepOffered);
	const VIZ_BLOCKED = 'Select boundaries and add a dataset to map them';

	// Home is underlined on the request steps, as the docs underline the
	// section you're in
	const onHome = $derived(['/', '/customize', '/review'].includes(page.url.pathname));
	const onViz = $derived(page.url.pathname === '/visualize');
	const current = (link: NavLink) => (link.href === '/' && onHome ? 'page' : undefined);

	// Published as --header-height, so the step pages can fill the rest of the
	// screen whatever the header's height
	let headerHeight = $state(0);
	$effect(() => {
		if (headerHeight) document.documentElement.style.setProperty('--header-height', `${headerHeight}px`);
	});
</script>

<!-- Small arrow at the top right of a link that opens another site. It takes
     the link's own colour so it reads as part of the label. -->
{#snippet externalMark()}
	<ChevronUp class="-ml-2 -mt-0.5 size-2.5 rotate-[40deg] self-start" stroke-width={3} aria-hidden="true" />
	<span class="sr-only">(opens in a new tab)</span>
{/snippet}

<!-- Heights are multiples of --lh, one line of body text (1.6em at the header's
     17px), so the header keeps its proportions if the base text size changes.
     The gold rule divides it from every page below, whatever that page's top
     is: the raised open step, the band of a collapsed one, or dark mode. -->
<header
	bind:offsetHeight={headerHeight}
	class="sticky top-0 z-50 w-full border-b-[3px] border-gold bg-card shadow-card [--lh:calc(var(--text-base--line-height)*1em)]"
>
	<!-- Main Header -->
	<!-- A size container, so the GeoQuery wordmark can drop out only when the
	     row itself has no room left beside the controls. -->
	<div class="@container flex min-h-[calc(3*var(--lh))] items-center justify-between gap-3 px-4">
		<!-- Logo: AidData's goes first on narrow screens; GeoQuery's stays. -->
		<div class="flex shrink-0 items-center gap-3">
			<!-- AidData's own white-lettered logo for dark mode; the triangles keep their colours. -->
			<a
				href="https://www.aiddata.org/"
				target="_blank"
				rel="noopener noreferrer"
				aria-label="AidData (opens in a new tab)"
				class="hidden md:block"
			>
				<img src={aiddataLogo} alt="" class="h-[calc(1.7*var(--lh))] w-auto dark:hidden" />
				<img src={aiddataLogoWhite} alt="" class="hidden h-[calc(1.7*var(--lh))] w-auto dark:block" />
			</a>
			<span class="hidden h-[calc(1.5*var(--lh))] w-px bg-border md:block" aria-hidden="true"></span>
			<!-- 21.25rem of content box (padding excluded): the ~200px wordmark, the row
			     gap and the three icon-only controls (~128px). -->
			<a href="/" class="hidden @min-[21.25rem]:block" aria-label="GeoQuery home">
				<img src={geoqueryText} alt="" class="h-[calc(1.5*var(--lh))] w-auto brightness-0 dark:invert" />
			</a>
		</div>

		<!-- Navigation Buttons -->
		<div class="flex items-center gap-2">
			<!-- Wide screens (xl+): text links divided by thin rules -->
			<nav aria-label="Main" class="hidden items-center gap-1 xl:flex">
				{#if showViz}
					<!-- A disabled link can't be focused for its tooltip, so the
					     title sits on a wrapper -->
					<span title={$canVisualize ? undefined : VIZ_BLOCKED}>
						<Button
							variant="ghost"
							href={$canVisualize ? '/visualize' : undefined}
							disabled={!$canVisualize}
							aria-current={onViz ? 'page' : undefined}
							class="aria-[current=page]:underline aria-[current=page]:decoration-gold aria-[current=page]:decoration-2 aria-[current=page]:underline-offset-[6px]"
						>
							<Map />
							Map and Visualize Data
							<Badge variant="new">new</Badge>
						</Button>
					</span>
					<span class="h-5 w-px bg-border" aria-hidden="true"></span>
				{/if}
				{#each navLinks as link, i}
					{#if i > 0}
						<span class="h-5 w-px bg-border" aria-hidden="true"></span>
					{/if}
					{#if link.href}
						<Button
							variant="ghost"
							href={link.href}
							target={link.external ? '_blank' : undefined}
							rel={link.external ? 'noopener noreferrer' : undefined}
							aria-current={current(link)}
							data-sveltekit-reload={link.docs ? '' : undefined}
							class="aria-[current=page]:underline aria-[current=page]:decoration-gold aria-[current=page]:decoration-2 aria-[current=page]:underline-offset-[6px]"
						>
							{link.label}{#if link.external}{@render externalMark()}{/if}
						</Button>
					{:else}
						<Button variant="ghost" onclick={link.onclick}>{link.label}</Button>
					{/if}
				{/each}
			</nav>

			<UserMenu />

			<!-- Narrower screens: the same links in a menu -->
			<DropdownMenu.Root>
				<DropdownMenu.Trigger>
					{#snippet child({ props })}
						<Button {...props} variant="ghost" size="icon" class="xl:hidden" aria-label="Menu">
							<MenuIcon />
						</Button>
					{/snippet}
				</DropdownMenu.Trigger>
				<DropdownMenu.Content align="end" class="w-64">
					{#if showViz}
						<DropdownMenu.Item disabled={!$canVisualize} title={$canVisualize ? undefined : VIZ_BLOCKED}>
							{#snippet child({ props })}
								<a {...props} href={$canVisualize ? '/visualize' : undefined}>
									<Map />
									Map and Visualize Data
									<Badge variant="new">new</Badge>
								</a>
							{/snippet}
						</DropdownMenu.Item>
						<DropdownMenu.Separator />
					{/if}
					{#each navLinks as link}
						{#if link.href}
							<DropdownMenu.Item>
								{#snippet child({ props })}
									<a {...props} href={link.href} target={link.external ? '_blank' : undefined} rel={link.external ? 'noopener noreferrer' : undefined} aria-current={current(link)} data-sveltekit-reload={link.docs ? '' : undefined}>
										{link.label}{#if link.external}{@render externalMark()}{/if}
									</a>
								{/snippet}
							</DropdownMenu.Item>
						{:else}
							<DropdownMenu.Item onclick={link.onclick}>{link.label}</DropdownMenu.Item>
						{/if}
					{/each}
				</DropdownMenu.Content>
			</DropdownMenu.Root>
		</div>
	</div>
</header>
