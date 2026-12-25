/**
 * Site status configuration.
 *
 * banner   — shows a slim notification bar at the top of every page, in the app
 *            and on the docs site (.github/scripts/status_banner.py reads it from
 *            here, so keep `banner`'s shape: plain quoted strings, link or null).
 * maintenance — redirects all routes to the /maintenance page.
 *
 * Edit this file to change messages or toggle either feature on/off.
 */

export const banner = {
	/** Set to true to display the status banner. */
	enabled: true,
	/** 'info' (dark green) | 'warning' (gold) | 'error' (red) */
	type: 'info' as 'info' | 'warning' | 'error',
	message: 'GeoQuery 2.0 is in beta: things may change as we test it, and some features are still being built.',
	/** Optional link after the message; set to null for none. */
	link: { label: 'Send us feedback', href: 'mailto:geo@aiddata.wm.edu' } as { label: string; href: string } | null,
};

export const maintenance = {
	/** Set to true to take the site offline and show the maintenance page. */
	enabled: false,
	heading: 'Down for Maintenance',
	message:
		'GeoQuery is temporarily unavailable while we perform scheduled maintenance. Please check back soon.',
	/** Optional — leave empty to hide. Example: "June 5, 2026 at 14:00 UTC" */
	estimatedReturn: '',
};
