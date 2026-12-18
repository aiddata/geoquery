/**
 * A local stand-in for the chat client, for developing the MCP map app.
 *
 * It does what Claude does when the model calls show_map: create an iframe
 * for the tool's ui:// resource, connect an AppBridge to it, send the tool's
 * arguments and then its result. The MCP server is reached through Vite's
 * /mcp proxy (see vite.mcp-map.config.ts), so the local server must allow
 * anonymous callers: start it with MCP_AUTH_DISABLED=true.
 *
 * Development only. Nothing here is built into map-v1.html.
 */
import { AppBridge, PostMessageTransport, getToolUiResourceUri } from '@modelcontextprotocol/ext-apps/app-bridge';
import type { McpUiDisplayMode, McpUiHostContext, McpUiStyles, McpUiTheme } from '@modelcontextprotocol/ext-apps/app-bridge';

type Json = Record<string, unknown>;
type ToolResult = {
	content?: { type: string; text?: string }[];
	structuredContent?: Json;
	_meta?: Json;
	isError?: boolean;
};
type Tool = { name: string; _meta?: Json; [key: string]: unknown };

const TOOL = 'show_map';
const STORAGE_KEY = 'mcp-map-dev-host';
const MAX_INLINE_HEIGHT = 720;

const PRESETS: Record<string, Json> = {
	'Ghana ADM2 · sum (260)': { boundaries: ['gB_v6_GHA_ADM2'], dataset: 'dev_synthetic', extract_type: 'sum' },
	'Afghanistan ADM2 · sum, Blues, equal': {
		boundaries: ['gB_v6_AFG_ADM2'], dataset: 'dev_synthetic', extract_type: 'sum', palette: 'Blues', classification: 'equal'
	},
	'Ethiopia ADM3 · sum (690)': { boundaries: ['gB_v6_ETH_ADM3'], dataset: 'dev_synthetic', extract_type: 'sum' },
	'Ghana ADM1 · mean + sum, one year': { boundaries: ['gB_v6_GHA_ADM1'], dataset: 'dev_synthetic', years: [2021] },
	'Two collections (Ghana ADM2 + Togo ADM2)': { boundaries: ['gB_v6_GHA_ADM2', 'gB_v6_TGO_ADM2'], dataset: 'dev_synthetic' },
	'Formula': { boundaries: ['gB_v6_GHA_ADM2'], dataset: 'dev_synthetic', formula: '[dev_synthetic_2022.sum] - [dev_synthetic_2020.sum]' },
	'No geometry (summary only)': { boundaries: ['gB_v6_GHA_ADM2'], dataset: 'dev_synthetic', include_geometry: false },
	'Error: dataset not processed': { boundaries: ['gB_v6_GHA_ADM1'], dataset: 'dev_synth_lights' }
};

// Roughly the shape of what a chat host sends. These are not Claude's real
// values; they are here so the app's use of host variables can be seen, and
// unticking "Send host style variables" shows the app's own fallbacks.
const STYLE_VARIABLES: Record<McpUiTheme, Partial<McpUiStyles>> = {
	light: {
		'--color-background-primary': '#ffffff',
		'--color-background-secondary': '#f5f4ef',
		'--color-text-primary': '#1f1e1b',
		'--color-text-secondary': '#6b6a64',
		'--color-border-primary': '#dedcd3',
		'--font-sans': 'ui-sans-serif, system-ui, sans-serif'
	} as Partial<McpUiStyles>,
	dark: {
		'--color-background-primary': '#30302e',
		'--color-background-secondary': '#262624',
		'--color-text-primary': '#f0efea',
		'--color-text-secondary': '#a6a49c',
		'--color-border-primary': '#45443f',
		'--font-sans': 'ui-sans-serif, system-ui, sans-serif'
	} as Partial<McpUiStyles>
};

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const wrap = $<HTMLDivElement>('frame-wrap');

const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '{}') as { args?: Json; result?: ToolResult; source?: string; theme?: McpUiTheme; width?: string; fullscreenSizing?: string };

let tool: Tool | null = null;
let args: Json | null = saved.args ?? null;
let result: ToolResult | null = saved.result ?? null;
let theme: McpUiTheme = saved.theme ?? 'light';
let displayMode: McpUiDisplayMode = 'inline';
let bridge: AppBridge | null = null;
let iframe: HTMLIFrameElement | null = null;
let initialized = false;
let detachMessageLog: (() => void) | null = null;

// --- MCP over HTTP -----------------------------------------------------------
// The server is stateless (run_mcp uses stateless_http), so each request
// stands alone and no initialize handshake or session id is needed.

let nextId = 1;
async function mcp<T = Json>(method: string, params: Json = {}): Promise<T> {
	const id = nextId++;
	const response = await fetch('/mcp', {
		method: 'POST',
		headers: { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' },
		body: JSON.stringify({ jsonrpc: '2.0', id, method, params })
	});
	if (response.status === 401) {
		throw new Error('The MCP server wants sign-in. Restart it with: MCP_AUTH_DISABLED=true docker compose up -d mcp');
	}
	if (!response.ok) throw new Error(`MCP ${method}: HTTP ${response.status} ${await response.text()}`);
	const body = await response.text();
	const messages = (response.headers.get('content-type') ?? '').includes('event-stream')
		? body.split('\n').filter((line) => line.startsWith('data:')).map((line) => JSON.parse(line.slice(5)))
		: [JSON.parse(body)];
	const reply = messages.find((message) => message.id === id);
	if (!reply) throw new Error(`MCP ${method}: no response`);
	if (reply.error) throw new Error(`MCP ${method}: ${reply.error.message}`);
	return reply.result as T;
}

// --- UI ----------------------------------------------------------------------

function log(kind: 'in' | 'out' | 'info' | 'err', text: string): void {
	const item = document.createElement('li');
	item.className = kind;
	item.textContent = `${kind === 'in' ? '← ' : kind === 'out' ? '→ ' : ''}${text}`;
	const list = $<HTMLOListElement>('log');
	list.append(item);
	item.scrollIntoView({ block: 'nearest' });
}

function status(text: string): void {
	$('status').textContent = text;
}

function persist(): void {
	localStorage.setItem(STORAGE_KEY, JSON.stringify({
		args, result, theme,
		source: sourceMode(),
		width: $<HTMLSelectElement>('width').value,
		fullscreenSizing: fullscreenSizing()
	}));
}

function sourceMode(): 'live' | 'resource' {
	return (document.querySelector<HTMLInputElement>('input[name=source]:checked')?.value ?? 'live') as 'live' | 'resource';
}

function describe(message: Json): string {
	const method = message.method as string | undefined;
	const size = JSON.stringify(message).length;
	const kb = size > 2048 ? ` (${(size / 1024).toFixed(0)} KB)` : '';
	if (method) return `${method}${kb}`;
	return `${'error' in message ? 'error' : 'result'} #${message.id}${kb}`;
}

function showModelText(toolResult: ToolResult | null): void {
	const text = toolResult?.content?.map((block) => block.text ?? `[${block.type}]`).join('\n') ?? '';
	$('model-text').textContent = text ? `What the model sees:\n\n${text}` : '';
}

// --- Host context --------------------------------------------------------------

function hostContext(): McpUiHostContext {
	const width = wrap.clientWidth || 720;
	return {
		theme,
		displayMode,
		availableDisplayModes: ['inline', 'fullscreen'],
		containerDimensions: displayMode !== 'fullscreen'
			? { width, maxHeight: MAX_INLINE_HEIGHT }
			: fullscreenSizing() === 'host'
				? { width: window.innerWidth, height: window.innerHeight }
				: fullscreenSizing() === 'app'
					? { width: window.innerWidth, maxHeight: window.innerHeight }
					: { width: window.innerWidth },
		platform: 'web',
		locale: navigator.language,
		timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
		deviceCapabilities: { touch: false, hover: true },
		styles: $<HTMLInputElement>('styles').checked ? { variables: STYLE_VARIABLES[theme] as McpUiStyles } : undefined,
		toolInfo: tool ? { tool: tool as never } : undefined
	};
}

function applyTheme(): void {
	document.documentElement.dataset.theme = theme;
	bridge?.setHostContext(hostContext());
}

/** How the host sizes the iframe in fullscreen. 'host' fills the viewport
 * and ignores the app's size reports. 'app' and 'app-nodims' keep sizing the
 * iframe from size-changed, capped at the viewport, as claude.ai appears to
 * (its fullscreen map grew only in width); they differ in whether
 * containerDimensions tells the app the height it may use. */
function fullscreenSizing(): 'host' | 'app' | 'app-nodims' {
	return $<HTMLSelectElement>('fullscreen-sizing').value as 'host' | 'app' | 'app-nodims';
}

function setDisplayMode(mode: McpUiDisplayMode): McpUiDisplayMode {
	displayMode = mode === 'fullscreen' ? 'fullscreen' : 'inline';
	const fill = displayMode === 'fullscreen' && fullscreenSizing() === 'host';
	wrap.classList.toggle('fullscreen', displayMode === 'fullscreen');
	wrap.classList.toggle('fill', fill);
	if (iframe && fill) iframe.style.height = '';
	bridge?.setHostContext(hostContext());
	return displayMode;
}

// --- The app ---------------------------------------------------------------------

function resultForApp(toolResult: ToolResult): ToolResult {
	if (!$<HTMLInputElement>('strip-meta').checked) return toolResult;
	const { _meta: _dropped, ...rest } = toolResult;
	return rest;
}

/** The CSP a host builds from the resource's declared domains. Approximate:
 * it follows the MCP Apps spec's model (nothing but what is declared), plus
 * blob: workers, which MapLibre in a single-file build depends on. */
function cspFor(csp: { connectDomains?: string[]; resourceDomains?: string[] } | undefined): string {
	const resources = (csp?.resourceDomains ?? []).join(' ');
	const connect = (csp?.connectDomains ?? []).join(' ');
	return [
		"default-src 'none'",
		`script-src 'unsafe-inline' blob: ${resources}`,
		`style-src 'unsafe-inline' ${resources}`,
		`img-src data: blob: ${resources}`,
		`font-src data: ${resources}`,
		`connect-src ${connect || "'none'"}`,
		'worker-src blob:',
		"frame-src 'none'",
		"object-src 'none'",
		"base-uri 'none'"
	].join('; ');
}

async function loadResourceHtml(): Promise<string> {
	const uri = tool ? getToolUiResourceUri(tool as never) : undefined;
	if (!uri) throw new Error(`${TOOL} declares no ui:// resource`);
	const read = await mcp<{ contents: { text?: string; _meta?: { ui?: { csp?: Json } } }[] }>('resources/read', { uri });
	const content = read.contents[0];
	if (!content?.text) throw new Error(`${uri} returned no HTML`);
	const policy = cspFor(content._meta?.ui?.csp as never);
	log('info', `${uri}: ${(content.text.length / 1024).toFixed(0)} KB, CSP: ${policy}`);
	const meta = `<meta http-equiv="Content-Security-Policy" content="${policy.replaceAll('"', '&quot;')}">`;
	return content.text.replace(/<head[^>]*>/i, (head) => `${head}${meta}`);
}

/** A fresh iframe and bridge, as a host does for each tool call. */
async function mount(): Promise<void> {
	detachMessageLog?.();
	await bridge?.close().catch(() => undefined);
	wrap.replaceChildren();
	initialized = false;

	const frame = document.createElement('iframe');
	frame.title = 'GeoQuery map';
	frame.sandbox.add('allow-scripts', 'allow-same-origin', 'allow-popups', 'allow-popups-to-escape-sandbox', 'allow-forms');
	wrap.append(frame);
	iframe = frame;

	const appBridge = new AppBridge(
		null,
		{ name: 'GeoQuery local host', version: '0.0.0' },
		{
			openLinks: {},
			serverTools: {},
			serverResources: {},
			logging: {},
			message: { text: {} },
			updateModelContext: { text: {} }
		},
		{ hostContext: hostContext() }
	);
	bridge = appBridge;

	appBridge.oninitialized = () => {
		initialized = true;
		log('info', `app initialised: ${JSON.stringify(appBridge.getAppVersion())}`);
		if (args) void appBridge.sendToolInput({ arguments: args });
		if (result) void appBridge.sendToolResult(resultForApp(result) as never);
	};
	appBridge.onsizechange = ({ height }) => {
		if (height == null) return;
		if (displayMode === 'inline') frame.style.height = `${Math.min(Math.ceil(height), MAX_INLINE_HEIGHT)}px`;
		else if (fullscreenSizing() !== 'host') frame.style.height = `${Math.min(Math.ceil(height), window.innerHeight)}px`;
	};
	appBridge.onrequestdisplaymode = async ({ mode }) => ({ mode: setDisplayMode(mode) });
	appBridge.onopenlink = async ({ url }) => {
		log('info', `openLink ${url}`);
		window.open(url, '_blank', 'noopener');
		return {};
	};
	appBridge.onloggingmessage = ({ level, data }) => log(level === 'error' ? 'err' : 'info', `app log [${level}] ${JSON.stringify(data)}`);
	appBridge.onmessage = async (params) => {
		log('info', `app → chat message: ${JSON.stringify(params.content)}`);
		return {};
	};
	appBridge.onupdatemodelcontext = async (params) => {
		log('info', `app → model context: ${JSON.stringify(params).slice(0, 400)}`);
		return {};
	};
	appBridge.oncalltool = async (params) => (await mcp('tools/call', params as Json)) as never;
	appBridge.onreadresource = async (params) => (await mcp('resources/read', params as Json)) as never;
	appBridge.onlistresources = async (params) => (await mcp('resources/list', (params ?? {}) as Json)) as never;

	const target = frame.contentWindow!;
	const transport = new PostMessageTransport(target, target);
	const send = transport.send.bind(transport);
	transport.send = (message, options) => {
		log('out', describe(message as Json));
		return send(message, options);
	};
	const onMessage = (event: MessageEvent) => {
		if (event.source === target && event.data?.jsonrpc) log('in', describe(event.data));
	};
	window.addEventListener('message', onMessage);
	detachMessageLog = () => window.removeEventListener('message', onMessage);

	// Connect before the document loads: the app sends ui/initialize as soon
	// as its script runs, and the iframe's WindowProxy survives navigation.
	await appBridge.connect(transport);

	if (sourceMode() === 'live') {
		frame.src = '/map-v1.html';
	} else {
		frame.srcdoc = await loadResourceHtml();
	}
}

async function callTool(): Promise<void> {
	let parsed: Json;
	try {
		parsed = JSON.parse($<HTMLTextAreaElement>('args').value || '{}');
	} catch (error) {
		status(`Arguments are not valid JSON: ${(error as Error).message}`);
		return;
	}
	args = parsed;
	result = null;
	showModelText(null);
	setDisplayMode('inline');
	await mount();
	status('Calling show_map…');
	const started = performance.now();
	try {
		const toolResult = await mcp<ToolResult>('tools/call', { name: TOOL, arguments: args });
		result = toolResult;
		persist();
		const seconds = ((performance.now() - started) / 1000).toFixed(2);
		const size = (JSON.stringify(toolResult).length / 1024).toFixed(0);
		status(`${toolResult.isError ? 'Tool error' : 'Done'} in ${seconds}s · ${size} KB`);
		showModelText(toolResult);
		if (initialized) await bridge?.sendToolResult(resultForApp(toolResult) as never);
	} catch (error) {
		status((error as Error).message);
		log('err', (error as Error).message);
	}
}

async function replay(): Promise<void> {
	if (!result) {
		status('Nothing to replay yet.');
		return;
	}
	setDisplayMode('inline');
	showModelText(result);
	await mount();
	status('Replayed the last result.');
}

// --- Wiring ----------------------------------------------------------------------

function init(): void {
	const presetSelect = $<HTMLSelectElement>('preset');
	presetSelect.append(new Option('(custom)', ''), ...Object.keys(PRESETS).map((name) => new Option(name, name)));
	presetSelect.addEventListener('change', () => {
		const preset = PRESETS[presetSelect.value];
		if (preset) $<HTMLTextAreaElement>('args').value = JSON.stringify(preset, null, 2);
	});
	$<HTMLTextAreaElement>('args').value = JSON.stringify(args ?? Object.values(PRESETS)[0], null, 2);

	if (saved.source) {
		const radio = document.querySelector<HTMLInputElement>(`input[name=source][value=${saved.source}]`);
		if (radio) radio.checked = true;
	}
	const themeSelect = $<HTMLSelectElement>('theme');
	themeSelect.value = theme;
	const widthSelect = $<HTMLSelectElement>('width');
	if (saved.width) widthSelect.value = saved.width;
	const applyWidth = () => {
		const width = Number(widthSelect.value);
		document.documentElement.style.setProperty('--chat-width', width ? `${width}px` : '100%');
		requestAnimationFrame(() => bridge?.setHostContext(hostContext()));
	};
	applyWidth();
	document.documentElement.dataset.theme = theme;

	$('call').addEventListener('click', () => void callTool());
	$('replay').addEventListener('click', () => void replay());
	$('clear-log').addEventListener('click', () => $('log').replaceChildren());
	themeSelect.addEventListener('change', () => {
		theme = themeSelect.value as McpUiTheme;
		applyTheme();
		persist();
	});
	widthSelect.addEventListener('change', () => {
		applyWidth();
		persist();
	});
	$('styles').addEventListener('change', () => bridge?.setHostContext(hostContext()));
	const sizingSelect = $<HTMLSelectElement>('fullscreen-sizing');
	if (saved.fullscreenSizing) sizingSelect.value = saved.fullscreenSizing;
	sizingSelect.addEventListener('change', () => {
		persist();
		if (displayMode === 'fullscreen') setDisplayMode('fullscreen');
	});
	$('strip-meta').addEventListener('change', () => void replay());
	$('fullscreen').addEventListener('click', () => setDisplayMode(displayMode === 'fullscreen' ? 'inline' : 'fullscreen'));
	document.addEventListener('keydown', (event) => {
		if (event.key === 'Escape' && displayMode === 'fullscreen') setDisplayMode('inline');
	});
	window.addEventListener('resize', () => bridge?.setHostContext(hostContext()));
	for (const radio of document.querySelectorAll<HTMLInputElement>('input[name=source]')) {
		radio.addEventListener('change', () => {
			persist();
			void replay();
		});
	}
}

async function start(): Promise<void> {
	init();
	try {
		const listed = await mcp<{ tools: Tool[] }>('tools/list');
		tool = listed.tools.find((candidate) => candidate.name === TOOL) ?? null;
		if (!tool) throw new Error(`The server has no ${TOOL} tool`);
		log('info', `connected; ${TOOL} → ${getToolUiResourceUri(tool as never)}`);
	} catch (error) {
		status((error as Error).message);
		log('err', (error as Error).message);
		return;
	}
	if (result) await replay();
	else await callTool();
}

void start();
