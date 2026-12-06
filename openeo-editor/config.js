// GeoService's settings for the openEO Web Editor. build.sh puts this file in place of the
// editor's own config.js, which is bundled at build time. What differs per instance (its
// address, name and extent) is read when the page loads from `window.geoserviceEditor`, which
// instance.js sets. The instance serves instance.js beside the editor, and index.html loads it
// before the bundle. instance.js also gives the credential the editor signs in with, if any.
import { OpenEO } from '@openeo/js-client';

const instance = window.geoserviceEditor || {};

// Signed in already: a person signed in to the instance's web interface, or no sign-in at all
// with authentication off. The editor counts itself signed in when its connection reports a
// credential, so the credential is set as soon as the editor listens for that report.
if (instance.credential) {
	const connect = OpenEO.connect.bind(OpenEO);
	OpenEO.connect = async (...args) => {
		const connection = await connect(...args);
		const on = connection.on.bind(connection);
		connection.on = (event, callback) => {
			on(event, callback);
			if (event === 'authProviderChanged' && !connection.isAuthenticated()) {
				connection.setAuthToken('session', '', instance.credential);
			}
		};
		return connection;
	};
}

export default {
	serverUrl: '',
	// The page title is "<serviceName> <appName>"; the header shows appName, the instance's name
	// from instance.js, and geoservice.css credits the editor beside it.
	serviceName: 'openEO editor ·',
	appName: 'GeoService',
	skipLogin: false,
	clientCredentials: true,
	// The editor's own address ends in a slash, so the OIDC redirect does too.
	redirectUrlAppendSlash: true,
	mapLocation: [0, 0],
	mapZoom: 2,
	// No place search: Nominatim is a third-party service, unreachable offline.
	geocoder: null,
	loginMessage: '',
	logo: './logo.svg',
	snotifyDefaults: {
		timeout: 10000,
		titleMaxLength: 30,
		bodyMaxLength: 200,
		showProgressBar: true,
		closeOnClick: true,
		pauseOnHover: true
	},
	supportedMapServices: ['xyz', 'wmts'],
	// Only copying a link: the editor's defaults also post to Bluesky, Mastodon and X.
	supportedBatchJobSharingServices: ['CopyUrl'],
	supportedWebServiceSharingServices: ['CopyUrl'],
	supportedWizards: [
		{
			component: 'SpectralIndices',
			title: 'Compute Spectral Indices',
			description: 'A spectral index is a mathematical equation that is applied on the various spectral bands of an image per pixel. It is often used to highlight vegetation, urban areas, snow, burn, soil, or water/drought/moisture stress. Provided by Awesome Spectral Indices (https://github.com/awesome-spectral-indices/awesome-spectral-indices).',
			requiredProcesses: ['reduce_dimension']
		}
	],
	basemaps: [
		{
			title: 'OpenStreetMap',
			url: 'https://{a-c}.tile.openstreetmap.org/{z}/{x}/{y}.png',
			attributions: '&#169; <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a> contributors.',
			maxZoom: 19
		}
	],
	importCommunityExamples: true,
	processNamespaces: [],
	oidcClientIds: {},
	showHttpWarning: true,
	dataRefreshInterval: 2,
	showExperimentalByDefault: false,
	showDeprecatedByDefault: false,
	pageLimit: 50,
	...instance
};
