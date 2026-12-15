import { defineConfig } from "vite";

export default defineConfig({
  build: {
    outDir: "../../src/cad_for_ai/viewer/static",
    emptyOutDir: true,
    sourcemap: false,
    license: { fileName: "assets/licenses.txt" },
  },
  resolve: { dedupe: ["three", "react", "react-dom", "camera-controls"] },
});
