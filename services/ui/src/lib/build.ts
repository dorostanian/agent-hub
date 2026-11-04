/** The app bundle a page loads (`/assets/index-<hash>.js`), from its HTML or a script src; null in
 * dev (vite serves /src/main.ts) or when there is none. */
export function bundleOf(text: string | null | undefined): string | null {
  return text?.match(/\/assets\/index-[\w-]+\.js/)?.[0] ?? null;
}

/** The hub serves another build than this page runs: a reload gets the new one. */
export const isNewBuild = (running: string | null, html: string) => {
  const latest = bundleOf(html);
  return !!running && !!latest && running !== latest;
};
