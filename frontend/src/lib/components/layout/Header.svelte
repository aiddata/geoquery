<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import UserMenu from '#lib/components/layout/UserMenu.svelte';
	import { page } from '$app/state';
	import * as Sheet from '#lib/components/ui/sheet/index.js';
	import { ChevronUp, Menu as MenuIcon } from '@lucide/svelte';
	import geoqueryLogo from '#lib/assets/geoquery_logo.svg';
	import geoqueryLogoWhite from '#lib/assets/geoquery_logo_white.svg';
	import geoqueryMark from '#lib/assets/favicon.svg';
	import geoqueryMarkWhite from '#lib/assets/geoquery_mark_white.svg';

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
		// The request steps (/app): the map, then customize and review
		{ label: 'Tool', href: '/app' },
		// AidData's page, the data documentation, research and policies
		{ label: 'About', href: '/about/', docs: true },
		{ label: 'Documentation', href: '/docs/', docs: true },
		// The news page: markdown posts in docs/updates/posts/, published with the docs.
		{ label: 'Updates', href: '/updates/', docs: true }
		// Past Requests is in the Account menu, signed in or not.
	];

	// Home is underlined on the request steps, as the docs underline the
	// section you're in. The request steps need no bar of their own: the
	// request panel on each step page shows where you are (GEO-149), and opens
	// the Map & Visualize step (beta) too.
	const onHome = $derived(page.url.pathname === '/app' || page.url.pathname.startsWith('/app/'));
	const current = (link: NavLink) => (link.href === '/app' && onHome ? 'page' : undefined);

	// Published as --header-height, so the step pages can fill the rest of the
	// screen whatever the header's height
	let headerHeight = $state(0);
	// The menu panel on narrower screens
	let menuOpen = $state(false);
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
		<!-- GeoQuery's logo; in dark mode, white lettering and a light outline
		     round the triangle so its dark band reads. AidData's logo is in the
		     footer. 26.5rem of content box (padding excluded) fits the ~280px logo,
		     the row gap and the three icon-only controls (~128px); below that only
		     the triangle shows. A soft glow (.gq-logo-glow, layout.css) lifts it off
		     the header. -->
		<a href="/" class="gq-logo-glow flex shrink-0 items-center" aria-label="GeoQuery home">
			<span class="hidden @min-[26.5rem]:contents">
				<img src={geoqueryLogo} alt="" class="h-[calc(2.1*var(--lh))] w-auto dark:hidden" />
				<img src={geoqueryLogoWhite} alt="" class="hidden h-[calc(2.1*var(--lh))] w-auto dark:block" />
			</span>
			<span class="contents @min-[26.5rem]:hidden">
				<img src={geoqueryMark} alt="" class="h-[calc(1.7*var(--lh))] w-auto dark:hidden" />
				<img src={geoqueryMarkWhite} alt="" class="hidden h-[calc(1.7*var(--lh))] w-auto dark:block" />
			</span>
		</a>

		<!-- Navigation Buttons -->
		<div class="flex items-center gap-2">
			<!-- Wide screens (xl+): text links divided by thin rules -->
			<nav aria-label="Main" class="hidden items-center gap-1 xl:flex">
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

			<!-- Narrower screens: the same links in a panel from the right, the
			     same panel as the docs' menu (overrides/partials/nav.html, styled
			     in docs/assets/stylesheets/geoquery.css, "Menu panel") -->
			<Button variant="ghost" size="icon" class="xl:hidden" aria-label="Menu" onclick={() => (menuOpen = true)}>
				<MenuIcon />
			</Button>
			<Sheet.Root bind:open={menuOpen}>
				<Sheet.Content side="right" class="w-72 max-w-[85vw] gap-0 border-l p-0">
					<div class="flex h-14 shrink-0 items-center border-b px-4">
						<Sheet.Title class="font-heading text-field font-bold text-foreground">Menu</Sheet.Title>
					</div>
					<Sheet.Description class="sr-only">GeoQuery's main pages</Sheet.Description>
					<nav aria-label="Main menu" class="overflow-y-auto py-2">
						<ul>
							{#each navLinks as link}
								<li>
									{#if link.href}
										<a
											href={link.href}
											target={link.external ? '_blank' : undefined}
											rel={link.external ? 'noopener noreferrer' : undefined}
											aria-current={current(link)}
											data-sveltekit-reload={link.docs ? '' : undefined}
											onclick={() => (menuOpen = false)}
											class="flex h-11 items-center px-4 font-ui text-sm font-bold text-foreground hover:bg-muted aria-[current=page]:underline aria-[current=page]:decoration-gold aria-[current=page]:decoration-2 aria-[current=page]:underline-offset-[6px]"
										>
											{link.label}{#if link.external}{@render externalMark()}{/if}
										</a>
									{:else}
										<button
											type="button"
											onclick={() => {
												menuOpen = false;
												link.onclick?.();
											}}
											class="flex h-11 w-full items-center px-4 font-ui text-sm font-bold text-foreground hover:bg-muted"
										>{link.label}</button>
									{/if}
								</li>
							{/each}
						</ul>
					</nav>
				</Sheet.Content>
			</Sheet.Root>
		</div>
	</div>
</header>
