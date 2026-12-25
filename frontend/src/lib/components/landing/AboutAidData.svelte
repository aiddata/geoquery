<script lang="ts">
	import ArrowLink from './ArrowLink.svelte';
	import aiddataLogo from '#lib/assets/aiddata_logo.svg';
	import aiddataLogoWhite from '#lib/assets/aiddata_logo_white.png';
</script>

<section class="bg-band py-16 md:py-20" aria-labelledby="experts-heading">
	<div class="mx-auto flex max-w-6xl flex-col gap-10 px-6 md:flex-row md:items-center md:gap-14">
		<a
			href="https://www.aiddata.org/"
			target="_blank"
			rel="noopener noreferrer"
			class="shrink-0"
			aria-label="AidData (opens in a new tab)"
		>
			<img src={aiddataLogo} alt="" class="h-20 w-auto md:h-24 dark:hidden" />
			<img src={aiddataLogoWhite} alt="" class="hidden h-20 w-auto md:h-24 dark:block" />
		</a>
		<div class="max-w-3xl border-l-4 border-gold pl-6">
			<h2 id="experts-heading" class="text-h2">Built by data experts</h2>
			<p class="mt-4 text-standfirst">
				AidData, a research lab at William &amp; Mary, is a leader in development research. GeoQuery brings what we have
				learned from years of geospatial impact evaluations to researchers around the world, for free.
			</p>
			<div class="mt-6 flex flex-wrap gap-x-8 gap-y-3">
				<ArrowLink href="https://www.aiddata.org/" external>About AidData</ArrowLink>
				<ArrowLink href="/about/research/" docs>See research that uses GeoQuery</ArrowLink>
			</div>
		</div>
	</div>
</section>
