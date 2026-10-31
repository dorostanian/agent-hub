// PIN lock: is this device unlocked? The hub answers 401 to every data request without a
// session (expired after 24 h without use, locked, or signed out elsewhere); any 401 brings
// the lock screen back. The session and device cookies are HttpOnly, so the app only ever asks
// the hub. A new device enters the PIN once and then waits ('approval') until a trusted device
// approves it; it asks /api/auth/status until then, which also hands it its session.

export type AuthState = 'checking' | 'offline' | 'setup' | 'locked' | 'approval' | 'open';
export type Approval = { id: number; state: 'pending' | 'denied' | 'expired'; expires_at: string | null };
/** A device or node waiting for approval, as shown to trusted devices. */
export type AccessRequest = {
  id: number;
  kind: 'device' | 'node';
  name: string;
  origin: string;
  status: string;
  created_at: string;
  expires_at: string;
};

export const auth = $state({
  state: 'checking' as AuthState,
  /** PIN attempts from this device are blocked until this time (ms epoch, 0 = allowed) */
  blockedUntil: 0,
  /** this device's own approval request, while auth.state is 'approval' */
  approval: null as Approval | null,
});

type Status = { pin_set: boolean; unlocked: boolean; retry_after: number; approval: Approval | null };

function apply(s: Status) {
  auth.blockedUntil = s.retry_after ? Date.now() + s.retry_after * 1000 : 0;
  const waited = auth.state === 'approval' && auth.approval?.state === 'pending';
  if (s.unlocked || !s.pin_set || (!s.approval && !waited)) {
    auth.approval = null;
    auth.state = s.unlocked ? 'open' : s.pin_set ? 'locked' : 'setup';
  } else {
    // a request that vanished while we waited ran out of time
    auth.approval = s.approval ?? { id: auth.approval?.id ?? 0, state: 'expired', expires_at: null };
    auth.state = 'approval';
  }
}

/** Back from the approval screen to the PIN pad. */
export function leaveApproval() {
  auth.approval = null;
  auth.state = 'locked';
}

let checking: Promise<void> | null = null;
export function checkAuth(): Promise<void> {
  checking ??= (async () => {
    try {
      const r = await fetch('/api/auth/status');
      if (!r.ok) throw new Error(String(r.status));
      apply(await r.json());
    } catch {
      // hub not reachable: an open app keeps trying to reconnect, a fresh one waits here
      if (auth.state !== 'open') auth.state = 'offline';
    } finally {
      checking = null;
    }
  })();
  return checking;
}

/** Any 401 from the hub means this device is locked now. Covers every fetch in the app. */
export function watch401() {
  const orig = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const r = await orig(input, init);
    if (r.status === 401 && auth.state === 'open') {
      auth.state = 'locked';
      checkAuth();
    }
    return r;
  };
}

const post = (path: string, body?: unknown) =>
  fetch(path, {
    method: 'POST',
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

const minutes = (s: number) => (s >= 60 ? `${Math.ceil(s / 60)} min` : `${s} s`);

/** A PIN request; resolves to an error to show, or null when it worked. */
async function pinCall(path: string, body: unknown, unlocks: boolean): Promise<string | null> {
  let r: Response;
  try {
    r = await post(path, body);
  } catch {
    return 'Cannot reach the hub.';
  }
  const data = await r.json().catch(() => ({}));
  if (r.ok) {
    if (unlocks) apply(data);
    return null;
  }
  const d = data.detail ?? {};
  if (r.status === 403 || r.status === 429) {
    const wait = Number(d.retry_after) || 0;
    auth.blockedUntil = wait ? Date.now() + wait * 1000 : 0;
    if (d.error === 'too many devices waiting') return 'Too many devices are waiting for approval. Try again later.';
    if (r.status === 429) return 'Too many tries.';
    if (wait) return `Wrong PIN. Attempts paused for ${minutes(wait)}.`;
    const left = Number(d.tries_left) || 0;
    return left ? `Wrong PIN. ${left} ${left === 1 ? 'try' : 'tries'} left before a pause.` : 'Wrong PIN.';
  }
  if (r.status === 409) {
    await checkAuth();
    return typeof d === 'string' ? `${d[0].toUpperCase()}${d.slice(1)}.` : 'Try again.';
  }
  return `Error ${r.status}.`;
}

export const setupPin = (pin: string) => pinCall('/api/auth/setup', { pin }, true);
export const unlock = (pin: string) => pinCall('/api/auth/unlock', { pin }, true);
export const changePin = (current: string, pin: string) =>
  pinCall('/api/auth/change', { current, pin }, false);

/** End this device's session. */
export async function lockNow() {
  await post('/api/auth/lock').catch(() => {});
  auth.state = 'locked';
}

/** End every device's session, this one too. */
export async function signOutAll() {
  const r = await post('/api/auth/signout-all');
  if (!r.ok && r.status !== 401) throw new Error(`${r.status} ${(await r.text()).slice(0, 200)}`);
  auth.state = 'locked';
}
