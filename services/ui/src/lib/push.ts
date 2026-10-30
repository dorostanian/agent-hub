import { api } from './api';

function makeId() {
  try {
    return crypto.randomUUID();
  } catch {
    return `d-${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`;
  }
}

export const deviceId = (() => {
  try {
    let id = localStorage.getItem('device');
    if (!id) localStorage.setItem('device', (id = makeId()));
    return id;
  } catch {
    return makeId();
  }
})();

export const pushSupported = () =>
  'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;

function b64ToBytes(b64: string) {
  const pad = '='.repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, '+').replace(/_/g, '/'));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

export async function enablePush() {
  const perm = await Notification.requestPermission();
  if (perm !== 'granted') throw new Error(`Notifications ${perm}`);
  const reg = await navigator.serviceWorker.ready;
  const { public_key } = await api.pushKey();
  const sub =
    (await reg.pushManager.getSubscription()) ??
    (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(public_key) }));
  await api.pushSubscribe({
    device_id: deviceId,
    subscription: sub.toJSON(),
    tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
    label: navigator.userAgent.slice(0, 180),
  });
}

/** On every app open: send the browser's current subscription again (the hub keeps only the last one it
 * was given, so a rotated one went nowhere), or drop the hub's copy when the browser has none. */
export async function resyncPush() {
  if (!pushSupported() || Notification.permission !== 'granted') return;
  const sub = await (await navigator.serviceWorker.ready).pushManager.getSubscription();
  if (!sub) return api.pushUnsubscribe(deviceId);
  await api.pushSubscribe({
    device_id: deviceId,
    subscription: sub.toJSON(),
    tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
    label: navigator.userAgent.slice(0, 180),
  });
}

export async function disablePush() {
  const reg = await navigator.serviceWorker.ready;
  await (await reg.pushManager.getSubscription())?.unsubscribe();
  await api.pushUnsubscribe(deviceId);
}
