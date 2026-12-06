import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { viteSingleFile } from "vite-plugin-singlefile";

const generated = process.env.ARCHATLAS_GENERATED
  ? path.resolve(process.env.ARCHATLAS_GENERATED)
  : path.resolve("src/generated");
const outDir = process.env.ARCHATLAS_OUTDIR
  ? path.resolve(process.env.ARCHATLAS_OUTDIR)
  : path.resolve("dist");

/**
 * 单文件构建。生成物在临时目录，避免把模型写进这个源码树。
 */
export default defineConfig({
  base: "./",
  plugins: [react(), viteSingleFile()],
  resolve: {
    alias: {
      "@generated": generated,
    },
  },
  server: {
    fs: {
      allow: [generated, path.resolve(".")],
    },
  },
  build: {
    outDir,
    emptyOutDir: true,
    cssCodeSplit: false,
    assetsInlineLimit: 100000000,
    chunkSizeWarningLimit: 20000,
  },
});
