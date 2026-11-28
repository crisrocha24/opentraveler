// Build the review UI in mock mode into public/demo/app/. Skips if web/ is absent.
import { execSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const site = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const web = resolve(site, '..', 'web');
const dest = join(site, 'public', 'demo', 'app');
const status = join(site, 'src', 'data', 'demo.json');
mkdirSync(dirname(status), { recursive: true });

if (!existsSync(join(web, 'package.json'))) {
  console.log('demo: web/ not present, skipping');
  writeFileSync(status, JSON.stringify({ built: false, reason: 'web/ is not in this checkout yet' }));
  process.exit(0);
}
try {
  const env = { ...process.env, VITE_MOCK: '1' };
  if (!existsSync(join(web, 'node_modules'))) execSync('npm ci || npm install', { cwd: web, stdio: 'inherit', env, shell: true });
  execSync('npm run build -- --base=/opentraveler/demo/app/', { cwd: web, stdio: 'inherit', env, shell: true });
  rmSync(dest, { recursive: true, force: true });
  cpSync(join(web, 'dist'), dest, { recursive: true });
  writeFileSync(status, JSON.stringify({ built: true }));
  console.log('demo: built');
} catch (err) {
  console.log(`demo: build failed, skipping (${err.message})`);
  writeFileSync(status, JSON.stringify({ built: false, reason: 'the web build failed in this run' }));
}
