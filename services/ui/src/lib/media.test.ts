import assert from 'node:assert/strict';
import { test } from 'node:test';
import { FIT, MAX_SCALE, clampView, fileKind, pinch, toggleZoom, zoomAt } from './media.ts';

test('fileKind: images and PDFs open in the viewer, anything else downloads', () => {
  for (const ext of ['png', 'jpg', 'JPEG', 'gif', 'webp', 'svg', 'heic', 'heif', 'avif'])
    assert.equal(fileKind(`/media/ab12.${ext}`), 'image', ext);
  assert.equal(fileKind('/media/ab12.pdf'), 'pdf');
  assert.equal(fileKind('/media/ab12.pdf?x=1'), 'pdf');
  // an SVG stored before it was allowed, a page, a zip: download only
  for (const url of ['/media/ab12.bin', '/media/ab12.zip', '/media/ab12', '/media.png/ab12'])
    assert.equal(fileKind(url), 'file', url);
});

test('zoomAt keeps the point under the finger and stays between fit and MAX_SCALE', () => {
  const v = zoomAt(FIT, 2, 100, -50);
  assert.deepEqual(v, { scale: 2, x: -100, y: 50 });
  // the image point that was at (100, -50) is still there: x + scale * q
  assert.equal(v.x + v.scale * 100, 100);
  assert.equal(zoomAt(v, 100, 0, 0).scale, MAX_SCALE);
  assert.deepEqual(zoomAt(v, 0.1, 30, 30), FIT);
});

test('pinch follows the finger distance and the midpoint', () => {
  const v = pinch(FIT, [0, 0], 100, [20, 10], 200);
  assert.deepEqual(v, { scale: 2, x: 20, y: 10 });
  assert.deepEqual(pinch(v, [0, 0], 100, [5, 5], 40), FIT);
  assert.deepEqual(pinch(FIT, [0, 0], 0, [0, 0], 50), FIT);
});

test('toggleZoom: double tap zooms in, again goes back to fit', () => {
  const v = toggleZoom(FIT, 0, 0);
  assert.equal(v.scale, 2.5);
  assert.deepEqual(toggleZoom(v, 10, 10), FIT);
});

test('clampView stops panning past the image edges', () => {
  // 400x300 image at 2x in a 400x600 box: 200 px of slack left and right, none up or down
  assert.deepEqual(clampView({ scale: 2, x: 900, y: 80 }, 400, 300, 400, 600), { scale: 2, x: 200, y: 0 });
  assert.deepEqual(clampView({ scale: 2, x: -50, y: 0 }, 400, 300, 400, 600), { scale: 2, x: -50, y: 0 });
});
