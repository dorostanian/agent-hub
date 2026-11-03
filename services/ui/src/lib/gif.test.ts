import assert from 'node:assert/strict';
import { test } from 'node:test';
import { frameDelay, gifPlayer, isGif } from './gif.ts';

test('isGif goes by the stored extension', () => {
  assert.ok(isGif('/media/ab12.gif'));
  assert.ok(isGif('/media/ab12.GIF?x=1'));
  for (const url of ['/media/ab12.png', '/media/ab12.gifx', '/media/ab12', '/media.gif/ab12.bin'])
    assert.ok(!isGif(url), url);
});

test('frameDelay: microseconds to ms, with the 100 ms browsers use for 10 ms or less', () => {
  assert.equal(frameDelay(40_000), 40);
  assert.equal(frameDelay(10_000), 100);
  assert.equal(frameDelay(0), 100);
  assert.equal(frameDelay(null), 100);
  assert.equal(frameDelay(undefined), 100);
});

test('gifPlayer gives up without WebCodecs, so the img plays', async () => {
  assert.equal(typeof ImageDecoder, 'undefined');
  assert.equal(await gifPlayer('/media/ab12.gif', {} as HTMLCanvasElement), null);
});
