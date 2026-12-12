// Reads backend.json written by the installer (python path, app dir, port).
'use strict';
const fs = require('fs');
const path = require('path');

const DEFAULTS = { python: '', app_dir: '', port: 47615, ffmpeg_dir: '' };

function load(dir) {
  const file = path.join(dir, 'backend.json');
  let cfg = Object.assign({}, DEFAULTS);
  try {
    cfg = Object.assign(cfg, JSON.parse(fs.readFileSync(file, 'utf-8').replace(/^\uFEFF/, '')));  // PowerShell 5.1 writes a BOM
  } catch (e) {
    // dev fallback: repository layout ../autoedit with a local venv
    const repo = path.resolve(dir, '..');
    const win = path.join(repo, '.venv', 'Scripts', 'python.exe');
    const nix = path.join(repo, '.venv', 'bin', 'python');
    cfg.app_dir = repo;
    cfg.python = fs.existsSync(win) ? win : nix;
  }
  cfg.port = Number(cfg.port) || DEFAULTS.port;
  return cfg;
}

module.exports = { load, DEFAULTS };
