// Check that the built openEO Web Editor opens on a running instance and shares its sign-in.
//
//   node openeo-editor/smoke-test.mjs <instance URL> <token id> <token secret>
//
// It signs in to the instance with a named token, opens /openeo/ in headless Chrome with that
// session's cookie and waits for the editor's user menu to show the token's user id; signed
// out, it waits for "Guest". The editor is signed in through hooks on its internals (config.js, geoservice.js),
// so this is what tells an upgrade that broke them. Chrome is `google-chrome` unless CHROME names
// another. Needs Node.js 22, for its WebSocket.
import { spawn } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const [base, tokenId, secret] = process.argv.slice(2);
if (!secret) {
	console.error('Usage: node openeo-editor/smoke-test.mjs <instance URL> <token id> <token secret>');
	process.exit(2);
}
const TIMEOUT_MS = 60_000;

async function sessionCookie() {
	const response = await fetch(`${base}/sign-in`, {
		method: 'POST',
		body: new URLSearchParams({ token: secret }),
		headers: { Origin: new URL(base).origin },
		redirect: 'manual'
	});
	const cookie = response.headers.getSetCookie().find((value) => value.startsWith('geoservice_session='));
	if (!cookie) {
		throw new Error(`Signing in answered ${response.status} without a session cookie`);
	}
	return cookie.split(';')[0].split('=')[1];
}

function stopChrome(chrome) {
	process.kill(-chrome.pid, 'SIGKILL');
}

async function startChrome(profile) {
	const chrome = spawn(
		process.env.CHROME || 'google-chrome',
		['--headless=new', '--no-sandbox', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'],
		// Its own process group, so stopping it also stops the helpers that write to the profile.
		{ stdio: 'ignore', detached: true }
	);
	const started = Date.now();
	while (Date.now() - started < TIMEOUT_MS) {
		try {
			const [port, path] = readFileSync(join(profile, 'DevToolsActivePort'), 'utf8').trim().split('\n');
			return { chrome, endpoint: `ws://127.0.0.1:${port}${path}` };
		} catch {
			await new Promise((resolve) => setTimeout(resolve, 200));
		}
	}
	stopChrome(chrome);
	throw new Error('Chrome did not start');
}

// One DevTools session on one page, over the browser's socket.
async function openPage(endpoint) {
	const socket = new WebSocket(endpoint);
	await new Promise((resolve, reject) => {
		socket.onopen = resolve;
		socket.onerror = reject;
	});
	let next = 0;
	const pending = new Map();
	socket.onmessage = (message) => {
		const { id, result, error } = JSON.parse(message.data);
		if (pending.has(id)) {
			const { resolve, reject } = pending.get(id);
			pending.delete(id);
			error ? reject(new Error(error.message)) : resolve(result);
		}
	};
	const call = (method, params = {}, sessionId = undefined) =>
		new Promise((resolve, reject) => {
			const id = ++next;
			pending.set(id, { resolve, reject });
			socket.send(JSON.stringify({ id, method, params, sessionId }));
		});
	const { targetId } = await call('Target.createTarget', { url: 'about:blank' });
	const { sessionId } = await call('Target.attachToTarget', { targetId, flatten: true });
	return { socket, send: (method, params) => call(method, params, sessionId) };
}

async function userMenuName(page, cookie) {
	await page.send('Network.enable');
	await page.send('Network.clearBrowserCookies');
	if (cookie) {
		await page.send('Network.setCookie', { name: 'geoservice_session', value: cookie, url: base });
	}
	await page.send('Page.navigate', { url: `${base}/openeo/` });
	return async (expected) => {
		const started = Date.now();
		let shown = null;
		while (Date.now() - started < TIMEOUT_MS) {
			const { result } = await page.send('Runtime.evaluate', {
				expression: "document.querySelector('#UserMenu .name')?.textContent.trim() ?? null",
				returnByValue: true
			});
			shown = result.value;
			if (shown === expected) {
				return;
			}
			await new Promise((resolve) => setTimeout(resolve, 500));
		}
		throw new Error(`The editor's user menu shows ${JSON.stringify(shown)}, not ${JSON.stringify(expected)}`);
	};
}

const profile = mkdtempSync(join(tmpdir(), 'openeo-editor-smoke-'));
const { chrome, endpoint } = await startChrome(profile);
try {
	const page = await openPage(endpoint);
	await (await userMenuName(page, await sessionCookie()))(`token:${tokenId}`);
	console.log(`Signed in: the editor shows token:${tokenId}`);
	await (await userMenuName(page, null))('Guest');
	console.log('Signed out: the editor shows Guest');
	page.socket.close();
} finally {
	// Chrome and its helpers write the profile until they exit.
	const exited = new Promise((resolve) => chrome.once('exit', resolve));
	stopChrome(chrome);
	await exited;
	rmSync(profile, { recursive: true, force: true, maxRetries: 5 });
}
