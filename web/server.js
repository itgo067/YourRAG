const { createServer } = require('http');
const { parse } = require('url');
const next = require('next');
const httpProxy = require('http-proxy');

const dev = process.env.NODE_ENV !== 'production';
const hostname = '0.0.0.0';
const port = 3000;

// Initialize Next.js app
const app = next({ dev, hostname, port });
const handle = app.getRequestHandler();

// Initialize Proxy
const proxy = httpProxy.createProxyServer();

// Internal backend URL. Do not use NEXT_PUBLIC_API_URL here: on Lazycat it is
// the public same-origin URL, which would proxy API requests back to this server.
const BACKEND_URL = process.env.BACKEND_URL || 'http://127.0.0.1:8000';

const ALWAYS_PROXY_PREFIXES = ['/api/', '/auth/', '/v1/'];
const BACKEND_PATH_PREFIXES = [
  '/activities',
  '/admin',
  '/codebase',
  '/credits',
  '/documents',
  '/groups',
  '/rag',
  '/redemption',
  '/search',
  '/stats',
  '/system',
  '/user',
];
const BACKEND_EXACT_PATHS = new Set(['/docs', '/healthz', '/openapi.json', '/redoc']);

function hasPathPrefix(pathname, prefix) {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

function isHtmlNavigation(req) {
  return req.method === 'GET' && (req.headers.accept || '').includes('text/html');
}

function isNextRscRequest(req, query = {}) {
  return req.method === 'GET' && (
    Object.prototype.hasOwnProperty.call(query, '_rsc') ||
    req.headers.rsc === '1' ||
    Object.prototype.hasOwnProperty.call(req.headers, 'next-router-state-tree')
  );
}

function shouldProxyToBackend(pathname, req, query = {}) {
  if (BACKEND_EXACT_PATHS.has(pathname)) return true;
  if (ALWAYS_PROXY_PREFIXES.some((prefix) => pathname.startsWith(prefix))) return true;
  if (!BACKEND_PATH_PREFIXES.some((prefix) => hasPathPrefix(pathname, prefix))) return false;
  if (isNextRscRequest(req, query)) return false;

  // Some API paths overlap frontend pages, e.g. /admin/users/:id/activities.
  // Keep browser page navigations in Next, but proxy fetch/API requests.
  return !isHtmlNavigation(req);
}

app.prepare().then(() => {
  createServer(async (req, res) => {
    try {
      const parsedUrl = parse(req.url, true);
      const { pathname } = parsedUrl;

      // Explicitly handle backend proxying. This keeps same-origin browser
      // requests working even if Next.js rewrites are static in standalone mode.
      if (shouldProxyToBackend(pathname, req, parsedUrl.query)) {
        proxy.web(req, res, { target: BACKEND_URL, changeOrigin: true }, (err) => {
          console.error('Proxy error:', err);
          res.statusCode = 502;
          res.end('Bad Gateway');
        });
      } else {
        // Let Next.js handle all other requests
        await handle(req, res, parsedUrl);
      }
    } catch (err) {
      console.error('Error occurred handling', req.url, err);
      res.statusCode = 500;
      res.end('internal server error');
    }
  })
    .once('error', (err) => {
      console.error(err);
      process.exit(1);
    })
    .listen(port, () => {
      console.log(`> Ready on http://${hostname}:${port}`);
      console.log(`> Proxying API requests to ${BACKEND_URL}`);
    });
});
