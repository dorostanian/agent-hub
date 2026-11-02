// Secrets an assistant holds on the hub: names and masked values only. Pure helpers, so they run
// under node --test.

export type SecretItem = { name: string; masked: string; updated_at: string | null };

/** Same rule as the hub: an env var style name. */
export const SECRET_NAME = /^[A-Z][A-Z0-9_]{0,63}$/;
export const MAX_SECRET_LENGTH = 4096;

export const validSecretName = (name: string) => SECRET_NAME.test(name);

/** Why a name and value cannot be saved, or '' when they can. */
export function secretProblem(name: string, value: string): string {
  if (!validSecretName(name)) return 'Use capitals, digits and _, e.g. GITHUB_TOKEN';
  if (!value.trim()) return 'Enter a value';
  if (value.length > MAX_SECRET_LENGTH) return `At most ${MAX_SECRET_LENGTH} characters`;
  return '';
}
