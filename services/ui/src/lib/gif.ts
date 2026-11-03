/** A GIF in the viewer plays on a canvas so it can pause and carry on from the same frame. */
export const isGif = (url: string) => /\.gif$/i.test(url.split(/[?#]/)[0]);

/** Wait before the next frame in ms. `us`: the frame's duration in microseconds. Browsers show a
 * GIF frame that asks for 10 ms or less (or nothing) for 100 ms, so do the same. */
export function frameDelay(us: number | null | undefined): number {
  const ms = (us ?? 0) / 1000;
  return ms <= 10 ? 100 : ms;
}

export interface GifPlayer {
  play(): void;
  pause(): void;
  close(): void;
}

/** Plays the GIF at `url` on `canvas`, looping, frame by frame with WebCodecs. Null where the
 * browser has no ImageDecoder, cannot decode the file, or the GIF has a single frame. */
export async function gifPlayer(url: string, canvas: HTMLCanvasElement): Promise<GifPlayer | null> {
  if (typeof ImageDecoder === 'undefined') return null;
  let dec: ImageDecoder | undefined;
  try {
    const res = await fetch(url);
    if (!res.ok) return null;
    dec = new ImageDecoder({ data: await res.arrayBuffer(), type: 'image/gif' });
    await dec.tracks.ready;
    const count = dec.tracks.selectedTrack?.frameCount ?? 0;
    const ctx = canvas.getContext('2d');
    if (count < 2 || !ctx) {
      dec.close();
      return null;
    }
    const d = dec;

    let at = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let busy = false; // a frame is being decoded
    let paused = false;
    let closed = false;
    let drawn = false;
    const tick = async () => {
      timer = undefined;
      busy = true;
      try {
        const { image } = await d.decode({ frameIndex: at });
        if (!closed) {
          if (canvas.width !== image.displayWidth) canvas.width = image.displayWidth;
          if (canvas.height !== image.displayHeight) canvas.height = image.displayHeight;
          ctx.drawImage(image, 0, 0);
          drawn = true;
          at = (at + 1) % count;
          if (!paused) timer = setTimeout(tick, frameDelay(image.duration));
        }
        image.close();
      } catch {
        /* closed while decoding, or a broken frame: the canvas keeps the last one */
      }
      busy = false;
    };
    await tick();
    if (!drawn) {
      d.close();
      return null;
    }
    return {
      play() {
        if (!paused) return;
        paused = false;
        if (!busy && timer === undefined) void tick();
      },
      pause() {
        paused = true;
        clearTimeout(timer);
        timer = undefined;
      },
      close() {
        closed = true;
        clearTimeout(timer);
        d.close();
      },
    };
  } catch {
    dec?.close();
    return null;
  }
}
