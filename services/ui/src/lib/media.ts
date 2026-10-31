/** How an attachment shows: in the viewer (image, PDF) or as a download chip. */
export type FileKind = 'image' | 'pdf' | 'file';

const IMAGE_EXT = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'heic', 'heif', 'avif']);

/** By the stored extension, which the hub picks (an older SVG kept as .bin stays a download). */
export function fileKind(url: string): FileKind {
  const ext = url.split(/[?#]/)[0].split('/').pop()?.split('.').pop()?.toLowerCase() ?? '';
  return IMAGE_EXT.has(ext) ? 'image' : ext === 'pdf' ? 'pdf' : 'file';
}

/** Zoom and pan of the viewer's image: x, y in px from the box center, scale 1 = fit. */
export type View = { scale: number; x: number; y: number };
export const FIT: View = { scale: 1, x: 0, y: 0 };
export const MAX_SCALE = 6;

/** Zoom by `factor`, keeping the point (px, py) (px from the box center) under the finger. */
export function zoomAt(v: View, factor: number, px: number, py: number): View {
  const scale = Math.min(MAX_SCALE, Math.max(1, v.scale * factor));
  if (scale === 1) return FIT;
  const k = scale / v.scale;
  return { scale, x: px - (px - v.x) * k, y: py - (py - v.y) * k };
}

/** Two-finger pinch from `v0`: the zoom follows the finger distance, the pan their midpoint. */
export function pinch(v0: View, mid0: [number, number], d0: number, mid: [number, number], d: number): View {
  const z = zoomAt(v0, d0 > 0 ? d / d0 : 1, mid0[0], mid0[1]);
  return z.scale === 1 ? FIT : { scale: z.scale, x: z.x + mid[0] - mid0[0], y: z.y + mid[1] - mid0[1] };
}

/** Double tap: zoom in on the point, or back to fit when zoomed. */
export function toggleZoom(v: View, px: number, py: number): View {
  return v.scale > 1 ? FIT : zoomAt(v, 2.5, px, py);
}

/** Keep the image covering the box: no panning past its edges (`w`, `h`: its size at fit). */
export function clampView(v: View, w: number, h: number, boxW: number, boxH: number): View {
  const mx = Math.max(0, (w * v.scale - boxW) / 2);
  const my = Math.max(0, (h * v.scale - boxH) / 2);
  return { scale: v.scale, x: Math.min(mx, Math.max(-mx, v.x)), y: Math.min(my, Math.max(-my, v.y)) };
}
