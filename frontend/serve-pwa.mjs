// Serves the production build (with the service worker) and forwards API calls
// to FastAPI, reusing the rules of proxy.conf.json like `ng serve` does.
// Usage, from the frontend folder:  node serve-pwa.mjs
// Options (environment variables): PORT (default 8080), API_TARGET (overrides the proxy target)
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve('dist/frontend/browser');
const PORT = Number(process.env.PORT || 8080);

// ---------- Proxy rules (read from proxy.conf.json when present) ----------
let rules = [{ prefix: '/api', target: 'http://127.0.0.1:8000', rewrite: {} }];
let source = 'defaults';
for (const file of ['proxy.conf.json', 'src/proxy.conf.json']) {
  if (!fs.existsSync(file)) continue;
  const conf = JSON.parse(fs.readFileSync(file, 'utf8'));
  rules = Object.entries(conf).map(([key, e]) => ({
    prefix: key.replace(/\/\*+$/, ''),
    target: e.target,
    rewrite: e.pathRewrite || {},
  }));
  source = file;
  break;
}
for (const r of rules) {
  if (process.env.API_TARGET) r.target = process.env.API_TARGET;
  // Node may resolve "localhost" to IPv6 (::1) while uvicorn listens on 127.0.0.1
  r.target = r.target.replace('//localhost', '//127.0.0.1');
}

function proxy(req, res, rule) {
  let target = req.url;
  for (const [from, to] of Object.entries(rule.rewrite)) target = target.replace(new RegExp(from), to);
  const url = new URL(target, rule.target);
  const upstream = http.request(
    url,
    { method: req.method, headers: { ...req.headers, host: url.host } },
    (up) => {
      res.writeHead(up.statusCode, up.headers);
      up.pipe(res);
    },
  );
  upstream.on('error', (err) => {
    console.error(`API unreachable (${rule.target}): ${err.code || err.message}`);
    if (!res.headersSent) res.writeHead(502, { 'Content-Type': 'text/plain' });
    res.end('API unreachable: is FastAPI running?');
  });
  req.pipe(upstream);
}

// ---------- Static files with SPA fallback ----------
const TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.webmanifest': 'application/manifest+json',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
  '.woff': 'font/woff',
  '.txt': 'text/plain; charset=utf-8',
};

function sendFile(res, file) {
  res.writeHead(200, {
    'Content-Type': TYPES[path.extname(file).toLowerCase()] || 'application/octet-stream',
    'Cache-Control': 'no-cache', // only the service worker should cache
  });
  fs.createReadStream(file).pipe(res);
}

function serveStatic(req, res) {
  let pathname;
  try {
    pathname = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  } catch {
    res.writeHead(400).end();
    return;
  }
  const file = path.join(ROOT, pathname);
  if (!file.startsWith(ROOT)) {
    res.writeHead(403).end();
    return;
  }
  if (fs.existsSync(file) && fs.statSync(file).isFile()) return sendFile(res, file);
  // Unknown path without an extension = an Angular route (/saved, /admin/compare...)
  if (!path.extname(pathname)) return sendFile(res, path.join(ROOT, 'index.html'));
  res.writeHead(404, { 'Content-Type': 'text/plain' }).end('Not found');
}

// ---------- Server ----------
if (!fs.existsSync(path.join(ROOT, 'index.html'))) {
  console.error(`No build found in ${ROOT}. Run "npx ng build" first.`);
  process.exit(1);
}

http
  .createServer((req, res) => {
    const rule = rules.find((r) => req.url === r.prefix || req.url.startsWith(r.prefix + '/'));
    if (rule) return proxy(req, res, rule);
    serveStatic(req, res);
  })
  .listen(PORT, () => {
    console.log(`PWA build:  http://localhost:${PORT}`);
    for (const r of rules) console.log(`Proxy:      ${r.prefix} -> ${r.target}  (from ${source})`);
    console.log(fs.existsSync(path.join(ROOT, 'ngsw-worker.js'))
      ? 'Service worker: ngsw-worker.js found'
      : 'WARNING: ngsw-worker.js not in the build, the PWA is not set up');
  });
