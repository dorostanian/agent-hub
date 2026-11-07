import assert from 'node:assert/strict';
import { test } from 'node:test';
import { argvText, installCommand } from './roothelper.ts';

test('the install command carries the key', () => {
  assert.equal(installCommand('AbC+/='), 'task root-helper:install -- --key AbC+/=');
});

test('argv shows as a shell line, odd arguments quoted', () => {
  assert.equal(argvText(['/bin/launchctl', 'kickstart', '-k', 'system/com.tailscale.tailscaled']), '/bin/launchctl kickstart -k system/com.tailscale.tailscaled');
  assert.equal(argvText(['/bin/echo', 'a b', "it's", '']), `/bin/echo 'a b' 'it'\\''s' ''`);
});
