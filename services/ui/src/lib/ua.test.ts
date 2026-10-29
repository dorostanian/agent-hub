import assert from 'node:assert/strict';
import { test } from 'node:test';
import { uaShort } from './ua.ts';

test('uaShort names browser and platform', () => {
  const mac = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36';
  const iphone = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1';
  const edge = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36 Edg/141.0';
  assert.equal(uaShort(mac), 'Chrome · Mac');
  assert.equal(uaShort(iphone), 'Safari · iPhone');
  assert.equal(uaShort(edge), 'Edge · Windows');
  assert.equal(uaShort(''), 'Unknown device');
});
