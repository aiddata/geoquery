<script lang="ts">
	// The home page (GEO-197). The header comes from the root layout; each band
	// of the page is a component in lib/components/landing/, its words written
	// in place. The numbers in the two example answers are in
	// landing/examples.ts, and the Peru map's shapes in
	// static/landing/peru-pop-change.json. The figures load from the stats
	// snapshot. The colours (hero-bg, gold, band, div-1..5...) are layout.css
	// tokens, so both themes follow the rest of the site.
	import Seo from '#lib/components/layout/Seo.svelte';
	import Footer from '#lib/components/layout/Footer.svelte';
	import Hero from '#lib/components/landing/Hero.svelte';
	import HowItWorks from '#lib/components/landing/HowItWorks.svelte';
	import AgentSection from '#lib/components/landing/AgentSection.svelte';
	import AboutAidData from '#lib/components/landing/AboutAidData.svelte';
	import Datasets from '#lib/components/landing/Datasets.svelte';
	import Figures from '#lib/components/landing/Figures.svelte';
</script>

<Seo />

<Hero />
<HowItWorks />
<AgentSection />
<AboutAidData />
<Datasets />
<Figures />
<Footer />
