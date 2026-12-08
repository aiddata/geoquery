<script lang="ts">
	import aiddataLockup from '#lib/assets/aiddata_lockup_white.png';

	// The site footer: AidData's logo and the policy pages, on the hero's dark
	// green. Shown on the home page; the request steps fill the window instead.
	const links = [
		{ label: 'About', href: '/about/' },
		{ label: 'Privacy', href: '/about/privacy/' },
		{ label: 'Terms', href: '/about/terms/' },
		{ label: 'Accessibility', href: '/about/accessibility/' }
	];
	const email = 'geo@aiddata.wm.edu';
</script>

<footer class="border-t-4 border-gold bg-hero-bg text-cream">
	<div class="flex justify-center px-6 py-16">
		<a href="https://www.aiddata.org/" target="_blank" rel="noopener noreferrer" aria-label="AidData (opens in a new tab)">
			<img src={aiddataLockup} alt="" class="h-14 w-auto md:h-20" />
		</a>
	</div>
	<div class="bg-footer-bg">
		<nav
			aria-label="Footer"
			class="mx-auto flex max-w-6xl flex-wrap justify-center gap-x-6 gap-y-2 px-6 py-6 text-sm text-silver [&_a]:hover:text-cream [&_a]:hover:underline"
		>
			{#each links as { label, href } (href)}
				<!-- Pages of the docs site: load them rather than route here -->
				<a {href} data-sveltekit-reload>{label}</a>
			{/each}
			<a href="mailto:{email}">{email}</a>
		</nav>
	</div>
</footer>
