// The example answers on the home page (routes/+page.svelte, GEO-197). The
// words around them are in the section components; what's here are the
// numbers, read from production, so they can be refreshed in one place.

/** What the Copy prompt buttons copy: a first message for an AI assistant. */
export const MCP_PROMPT =
	"Help me connect to GeoQuery's MCP server at https://mcp.geoquery.org, and walk me through what I can do with GeoQuery.";

/**
 * The hero's example: change in mean nighttime radiance in Ghana's regions,
 * 2013 to 2021 (VIIRS v2.1, gB ADM1). The regions that grew the most; the
 * rest are counted, not listed.
 */
export const GHANA_LIGHTS = {
	question: 'Which regions of Ghana grew brighter at night between 2013 and 2021?',
	measure: 'Change in mean nighttime radiance, 2013 to 2021',
	rows: [
		{ name: 'Oti', pct: 940 },
		{ name: 'North East', pct: 677 },
		{ name: 'Upper West', pct: 602 },
		{ name: 'Upper East', pct: 553 },
		{ name: 'Bono East', pct: 467 }
	],
	/** Regions not listed */
	more: 11,
	data: 'Annual VIIRS Nighttime Lights v2.1, Earth Observation Group, Elvidge et al., CC BY 4.0',
	href: '/viz/explore?fc=11&po=147&col=viirs_ntl_annual_v21_avg_masked_2013.mean'
};

const PERU_FORMULA =
	'100 * ([worldpop_pop_count_1km_mosaic_2020.sum] - [worldpop_pop_count_1km_mosaic_2000.sum]) / [worldpop_pop_count_1km_mosaic_2000.sum]';

/**
 * The assistant section's example: population change in Peru's 196 provinces,
 * 2000 to 2020 (WorldPop, gB ADM2), drawn by AnswerMap.svelte. The shapes and
 * values are static/landing/peru-pop-change.json: GeoJSON whose features have
 * `name` and `pct` properties.
 */
export const PERU_POPULATION = {
	prompt: "Map how population changed across Peru's provinces between 2000 and 2020.",
	answer:
		"Here's a map of Peru's population change between 2000 and 2020, by province. Population grew in 166 of the 196 provinces and shrank in 30. Satipo grew the most (+208%), and Junín province shrank the most (−29%). Lima, the largest, grew 63%.",
	mapLabel:
		"Map of population change in Peru's 196 provinces, 2000 to 2020. Population grew in 166 provinces and shrank in 30.",
	dataUrl: '/landing/peru-pop-change.json',
	/** Class breaks (percent) between the five colours of the `div` ramp */
	breaks: [-10, 0, 10, 50],
	min: -29,
	max: 208,
	bounds: [
		[-81.33, -18.36],
		[-68.65, -0.03]
	] as [[number, number], [number, number]],
	data: 'WorldPop and CIESIN (2018), Global High Resolution Population Denominators Project',
	doi: '10.5258/SOTON/WP00647',
	license: 'CC BY 4.0',
	href:
		'/viz/explore?' +
		new URLSearchParams({
			fc: '583',
			po: '135',
			col: '~' + PERU_FORMULA,
			palette: 'BrBG',
			scheme: 'quantile',
			formula: PERU_FORMULA
		}).toString()
};

/** The boundary source both examples use */
export const GEOBOUNDARIES = {
	text: 'geoBoundaries v6, Runfola et al. (2020)',
	doi: '10.1371/journal.pone.0231866'
};

/** A signed percentage with a real minus sign: +940%, −29% */
export function signedPct(value: number): string {
	const n = Math.round(value);
	return `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n)}%`;
}
