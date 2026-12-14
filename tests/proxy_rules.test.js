const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const serverPath = path.join(__dirname, '..', 'web', 'server.js');
const source = fs.readFileSync(serverPath, 'utf8');
const start = source.indexOf('const ALWAYS_PROXY_PREFIXES');
const end = source.indexOf('app.prepare()');

if (start === -1 || end === -1) {
  throw new Error('Could not locate proxy rule block in web/server.js');
}

const sandbox = {
  module: { exports: {} },
};

vm.runInNewContext(
  `${source.slice(start, end)}
module.exports = { shouldProxyToBackend };`,
  sandbox,
  { filename: 'web/server.js' },
);

const { shouldProxyToBackend } = sandbox.module.exports;

function request(method, headers = {}) {
  return { method, headers };
}

assert.strictEqual(
  shouldProxyToBackend('/admin/users/1/documents', request('GET', { accept: 'text/x-component' }), { _rsc: 'abc' }),
  false,
  'Next RSC requests under /admin must stay in Next instead of being proxied to FastAPI',
);

assert.strictEqual(
  shouldProxyToBackend('/admin/users/1/activities', request('GET', { accept: 'application/json' }), {}),
  true,
  'ordinary backend /admin API fetches must still be proxied',
);

assert.strictEqual(
  shouldProxyToBackend('/documents', request('POST', { accept: 'application/json' }), {}),
  true,
  'document API requests must still be proxied',
);

console.log('proxy rules tests passed');
