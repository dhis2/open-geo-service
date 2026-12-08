// Build the openEO Web Editor that GeoService serves at /openeo, into the package.
//
// `make build-openeo-editor` runs it (`node openeo-editor/build.mjs`), as the Docker image and the
// release do; the output is not kept in git. It needs Node.js 22 and tar, which macOS, Linux and
// Windows 10 or later have. The build adds GeoService's settings and colours through the editor's
// own config.js and theme.scss, and instance.js, geoservice.css and geoservice.js to its
// index.html; its components are not changed. To upgrade the editor, change VERSION and check
// /openeo signed in and signed out.
import { execFileSync } from 'node:child_process';
import { cpSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const VERSION = '0.16.0';
const REPO = 'https://github.com/Open-EO/openeo-web-editor';

const here = dirname(fileURLToPath(import.meta.url));
const root = dirname(here);
const out = join(root, 'open_geo_service', 'openeo', 'editor');
const work = mkdtempSync(join(tmpdir(), 'openeo-editor-'));

function replaceOnce(text, from, to) {
	if (!text.includes(from)) {
		throw new Error(`index.html no longer has ${from}: check the editor's page after the upgrade`);
	}
	return text.replace(from, to);
}

try {
	const archive = join(work, 'source.tar.gz');
	const response = await fetch(`${REPO}/archive/refs/tags/v${VERSION}.tar.gz`);
	if (!response.ok) {
		throw new Error(`Downloading the editor ${VERSION} answered ${response.status}`);
	}
	writeFileSync(archive, Buffer.from(await response.arrayBuffer()));
	execFileSync('tar', ['-xzf', 'source.tar.gz'], { cwd: work });
	const src = join(work, `openeo-web-editor-${VERSION}`);

	cpSync(join(here, 'config.js'), join(src, 'config.js'));
	cpSync(join(here, 'theme.scss'), join(src, 'theme.scss'));
	cpSync(join(here, 'geoservice.css'), join(src, 'public', 'geoservice.css'));
	cpSync(join(here, 'geoservice.js'), join(src, 'public', 'geoservice.js'));

	// instance.js sets this instance's address, name and extent before the bundle reads config.js.
	// GeoService's stylesheet and script go first in the body, so the stylesheet comes after the
	// editor's own in the head.
	const page = join(src, 'public', 'index.html');
	let html = readFileSync(page, 'utf8');
	html = replaceOnce(html, '<head>', '<head>\n\t\t<script src="./instance.js"></script>');
	html = replaceOnce(html, 'href="./logo.png"', 'href="./logo.svg"');
	html = html.replace('type="image/png" ', '');
	html = replaceOnce(
		html,
		'<body>',
		'<body>\n\t\t<link rel="stylesheet" href="./geoservice.css" />\n\t\t<script src="./geoservice.js"></script>'
	);
	writeFileSync(page, html);

	// The GeoService logo, white on the editor's header colour.
	const logo = readFileSync(join(root, 'open_geo_service', 'static', 'geoservice_logo.svg'), 'utf8')
		.replace('<svg ', '<svg xmlns="http://www.w3.org/2000/svg" ')
		.replaceAll('currentColor', '#ffffff');
	writeFileSync(join(src, 'public', 'logo.svg'), logo);
	rmSync(join(src, 'public', 'logo.png'));

	// npm is a script on Windows, which only a shell runs.
	const npm = { cwd: src, stdio: 'inherit', shell: process.platform === 'win32' };
	execFileSync('npm', ['ci', '--no-audit', '--no-fund'], npm);
	// A relative public path, so the same build works under any mount prefix (/nepal/openeo/). The
	// editor's build also fetches the spectral indices list from awesome-spectral-indices.
	execFileSync('npm', ['run', 'build'], { ...npm, stdio: ['inherit', 'ignore', 'inherit'], env: { ...process.env, CLIENT_URL: './' } });

	// Source maps and the bundle report are for the editor's developers, not for serving.
	const dist = join(src, 'dist');
	for (const entry of readdirSync(dist, { recursive: true })) {
		if (entry.endsWith('.map')) {
			rmSync(join(dist, entry));
		}
	}
	rmSync(join(dist, 'report.html'), { force: true });
	// Font Awesome as the editor loads it: solid icons, and brand icons for sharing.
	const icons = join(dist, 'fontawesome');
	const kept = new Set(['fontawesome.min.css', 'solid.min.css', 'brands.min.css', 'fa-solid-900.woff2', 'fa-brands-400.woff2']);
	for (const entry of readdirSync(icons, { recursive: true, withFileTypes: true })) {
		if (entry.isFile() && !kept.has(entry.name)) {
			rmSync(join(entry.parentPath, entry.name));
		}
	}

	rmSync(out, { recursive: true, force: true });
	cpSync(dist, out, { recursive: true });
	cpSync(join(src, 'LICENSE'), join(out, 'LICENSE'));
	writeFileSync(
		join(out, 'VERSION.txt'),
		`openEO Web Editor ${VERSION}, ${REPO}\nBuilt by openeo-editor/build.mjs. Apache License 2.0, see LICENSE.\n`
	);
	console.log(`Built the openEO Web Editor ${VERSION} into ${out}`);
} finally {
	rmSync(work, { recursive: true, force: true });
}
