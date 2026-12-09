// The two carousels on the home page's "Building on a decade of research with
// GeoQuery" (Figures.svelte): who the data comes from, and who uses it.
//
// Names set as wordmarks, for now (GEO-208): logos need each organization's
// permission, and some (NASA's insignia, ESA's logo) have rules of their own.
// A \n in a name is where its wordmark breaks onto a second line, so long
// names take less of the row; screen readers read it as a space. To show a
// logo, put its file in static/landing/logos/ and set `logo` to its path; the
// carousel shows it in place of the name, with the name as its alt text.

export interface Organization {
	name: string;
	/** Path under static/, e.g. '/landing/logos/worldpop.svg'. Only with permission. */
	logo?: string;
}

/** Providers of the datasets in the production catalog (checked 2026-12-09). */
export const PROVIDERS: Organization[] = [
	{ name: 'NASA' },
	{ name: 'European Space\nAgency' },
	{ name: 'European Commission\nJoint Research Centre' },
	{ name: 'WorldPop' },
	{ name: 'CIESIN\nColumbia University' },
	{ name: 'Oak Ridge National\nLaboratory' },
	{ name: 'ACLED' },
	{ name: 'Uppsala Conflict\nData Program' },
	{ name: 'Peace Research\nInstitute Oslo' },
	{ name: 'Malaria Atlas\nProject' },
	{ name: 'UNEP-WCMC' },
	{ name: 'IUCN' },
	{ name: 'Earth Observation Group\nColorado School of Mines' },
	{ name: 'Climatic Research\nUnit' },
	{ name: 'GEBCO' },
	{ name: 'geoBoundaries' },
	{ name: 'Global Wind\nAtlas' },
	{ name: 'Global Solar\nAtlas' },
	{ name: 'CGIAR' },
	{ name: 'LandMark' }
];

/**
 * Organizations whose staff have used GeoQuery, by the email domains on
 * requests (GeoQuery 1.0 and 2.0, read 2026-12-09). Universities only as
 * named groups within them, not as a whole. Placeholder list until it's
 * agreed who can be named.
 */
export const USERS: Organization[] = [
	{ name: 'World Bank' },
	{ name: 'International\nMonetary Fund' },
	{ name: 'European\nCommission' },
	{ name: 'KfW Development\nBank' },
	{ name: 'Agence française\nde développement' },
	{ name: 'U.S. Department\nof State' },
	{ name: 'Food and Agriculture\nOrganization' },
	{ name: 'IFAD' },
	{ name: 'International Finance\nCorporation' },
	{ name: 'OECD' },
	{ name: 'UNDP' },
	{ name: 'GIZ' },
	{ name: 'Inter-American\nDevelopment Bank' },
	{ name: 'Green Climate\nFund' },
	{ name: 'Global Environment\nFacility' },
	{ name: 'World Resources\nInstitute' },
	{ name: 'Brookings\nInstitution' }
];
