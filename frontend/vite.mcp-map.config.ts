import { resolve } from 'node:path';
import { defineConfig } from 'vite';
import { viteSingleFile } from 'vite-plugin-singlefile';

export default defineConfig({
	root: resolve(import.meta.dirname, 'mcp-map'),
	plugins: [viteSingleFile()],
	build: {
		emptyOutDir: false,
		outDir: resolve(import.meta.dirname, '../backend/mcp_server/apps/static'),
		rolldownOptions: { input: resolve(import.meta.dirname, 'mcp-map/map-v1.html') },
		target: 'es2022'
	},
	// `bun run dev:mcp-map`: a local stand-in for the chat client at
	// /dev/host.html, which serves the app from source and proxies /mcp to
	// the Compose `mcp` service. Run on the host, not in the frontend
	// container, which mounts only src/.
	server: {
		port: 5174,
		strictPort: true,
		proxy: {
			'/mcp': { target: process.env.MCP_URL ?? 'http://localhost:8001', changeOrigin: true }
		}
	}
});
