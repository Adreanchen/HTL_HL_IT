import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.resolve(__dirname, "src");

export default defineConfig({
	plugins: [react()],
	resolve: {
		alias: {
			assets: path.join(srcDir, "assets"),
			constants: path.join(srcDir, "constants"),
			hooks: path.join(srcDir, "hooks"),
			pages: path.join(srcDir, "pages"),
			utils: path.join(srcDir, "utils"),
		},
	},
	server: {
		host: "0.0.0.0",
		port: Number(process.env.PORT || 3000),
	},
	build: {
		outDir: "dist",
		emptyOutDir: true,
	},
});
