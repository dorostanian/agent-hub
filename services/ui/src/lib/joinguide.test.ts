import assert from 'node:assert/strict';
import { test } from 'node:test';
import { guessOs, installCommand, JOIN_OS, joinGuide, nodeName } from './joinguide.ts';

const HUB = 'https://hub.example.ts.net:8447';

test('guessOs reads navigator.platform', () => {
  assert.equal(guessOs('MacIntel'), 'mac');
  assert.equal(guessOs('Win32'), 'windows');
  assert.equal(guessOs('Linux x86_64'), 'linux');
  assert.equal(guessOs('Linux armv8l Android'), 'mac');
  assert.equal(guessOs('iPhone'), 'mac');
  assert.equal(guessOs(''), 'mac');
});

test('every variant fills in the hub URL and holds no secret or banned words', () => {
  for (const { id } of JOIN_OS) {
    const t = joinGuide(`${HUB}/`, id);
    assert.ok(t.includes(`HUB_URL=${HUB}.`), id);
    assert.ok(t.includes(`${HUB}/api/auth/status`), id);
    assert.ok(!t.includes(`${HUB}//`), id);
    assert.ok(t.includes('hub-token'), id);
    assert.ok(t.includes('task node:update'), id);
    assert.ok(t.includes('WHISPER_MODEL=') && t.includes('stt-default'), id);
    assert.doesNotMatch(t, /claude|—|gated/i, id);
    assert.doesNotMatch(t, /Bearer|TOKEN=|PASSWORD|API_KEY/, id);
  }
});

test('each OS gets its own service and schedule', () => {
  const mac = joinGuide(HUB, 'mac');
  const linux = joinGuide(HUB, 'linux');
  const win = joinGuide(HUB, 'windows');
  assert.match(mac, /launchctl bootstrap/);
  assert.match(mac, /\.\/install\.sh/);
  assert.doesNotMatch(mac, /systemctl|WSL/);
  assert.match(linux, /systemctl --user enable --now agent-hub-node/);
  assert.match(linux, /crontab -e/);
  assert.doesNotMatch(linux, /launchctl|WSL/);
  assert.match(win, /Native Windows is not supported/);
  assert.match(win, /wsl --install -d Ubuntu/);
  assert.match(win, /Register-ScheduledTask/);
  assert.match(win, /systemctl --user/);
  assert.doesNotMatch(win, /launchctl/);
});

test('steps are numbered in order', () => {
  const nums = [...joinGuide(HUB, 'windows').matchAll(/^(\d+)\. /gm)].map((m) => Number(m[1]));
  assert.deepEqual(nums, nums.map((_, i) => i + 1));
});

test('installCommand pipes the hub script to bash, with the name when given', () => {
  assert.equal(installCommand(`${HUB}/`, 'mac'), `curl -fsSL ${HUB}/install.sh | bash`);
  assert.equal(installCommand(HUB, 'linux', 'Studio 2!'), `curl -fsSL ${HUB}/install.sh | NODE_NAME=studio2 bash`);
  const win = installCommand(HUB, 'windows', 'pc');
  assert.match(win, /^wsl --install -d Ubuntu$/m);
  assert.ok(win.includes(`wsl -d Ubuntu -- bash -lc "curl -fsSL ${HUB}/install.sh | NODE_NAME=pc bash"`));
  assert.match(win, /Register-ScheduledTask/);
  for (const { id } of JOIN_OS) assert.doesNotMatch(installCommand(HUB, id, 'x'), /claude|—|gated|token/i);
});

test('nodeName keeps what the hub accepts', () => {
  assert.equal(nodeName('My-Mac_01'), 'my-mac_01');
  assert.equal(nodeName('a'.repeat(40)).length, 32);
  assert.equal(nodeName('<node-name>'), 'node-name');
});
