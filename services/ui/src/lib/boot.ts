// The page load spinner (#boot in index.html) shows before the JS loads and stays until the
// first data is in: hosts, threads and the open tab's messages, or a lock screen to show.

/** Boot is over: the lock screen is up, or the unlocked app has its first data. */
export function bootDone(state: string, ready: boolean): boolean {
  return state !== 'checking' && (state !== 'open' || ready);
}

/** Remove the spinner (once; later calls do nothing). */
export function hideBoot(doc: Pick<Document, 'getElementById'> = document) {
  doc.getElementById('boot')?.remove();
}
