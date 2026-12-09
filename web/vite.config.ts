import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, proxy API calls to the FastAPI server.
const api = "http://localhost:8000";
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: Object.fromEntries(
      ["/auth", "/entries", "/users", "/groups", "/agents"].map((p) => [p, api]),
    ),
  },
});
