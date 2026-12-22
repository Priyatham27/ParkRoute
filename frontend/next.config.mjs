const backend = new URL(process.env.BACKEND_URL?.trim() || "http://127.0.0.1:8000");
if (
  !["https:", "http:"].includes(backend.protocol) ||
  backend.pathname !== "/" ||
  backend.username ||
  backend.password ||
  backend.search ||
  backend.hash
) {
  throw new Error(
    "BACKEND_URL must be an HTTP(S) origin without credentials or an API path.",
  );
}

export default {
  ...(process.env.NEXT_DIST_DIR ? { distDir: process.env.NEXT_DIST_DIR } : {}),
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${backend.origin}/api/:path*`,
      },
    ];
  },
  devIndicators: false,
  experimental: { cpus: 2 },
};
