/** Brauzer /api/* ga murojaat qiladi, Next uni backend'ga uzatadi (CORS kerak emas). */
const BACKEND = process.env.BACKEND_URL || "http://localhost:8000";

const nextConfig = {
  reactStrictMode: false,
  eslint: { ignoreDuringBuilds: true },
  experimental: { proxyTimeout: 300000 }, // AI javobi uzoq bo'lishi mumkin
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND}/api/:path*` }];
  },
};

export default nextConfig;
