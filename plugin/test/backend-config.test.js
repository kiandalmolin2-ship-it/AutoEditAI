'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { load } = require('../lib/backend-config');

test('reads backend.json', () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'ae-'));
  fs.writeFileSync(path.join(d, 'backend.json'), JSON.stringify({ python: 'C:/x/python.exe', app_dir: 'C:/x', port: 5000 }));
  const c = load(d);
  assert.strictEqual(c.python, 'C:/x/python.exe');
  assert.strictEqual(c.port, 5000);
});

test('falls back to dev layout', () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'ae-'));
  const c = load(path.join(d, 'plugin'));
  assert.strictEqual(c.app_dir, d);
  assert.strictEqual(c.port, 47615);
});

test('reads backend.json with UTF-8 BOM (Windows PowerShell 5.1)', () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'ae-'));
  fs.writeFileSync(path.join(d, 'backend.json'), '\uFEFF' + JSON.stringify({ python: 'C:/y/python.exe', port: 47615 }));
  assert.strictEqual(load(d).python, 'C:/y/python.exe');
});
