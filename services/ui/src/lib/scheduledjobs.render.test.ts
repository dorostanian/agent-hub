import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createServer } from 'vite';

// the right panel's Scheduled jobs list: run now and edit on jobs that allow it, a lock (no
// delete) on built-in jobs, edit, run now and delete on waiting hub-later prompts
const vite = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom', logLevel: 'error' });

test('scheduled jobs: actions per row', async () => {
  const { render } = await vite.ssrLoadModule('svelte/server');
  const { panel } = await vite.ssrLoadModule('/src/lib/settings.svelte.ts');
  const Jobs = (await vite.ssrLoadModule('/src/components/ScheduledJobs.svelte')).default;
  const jobs = [
    { job: 'checkin', label: 'com.agent-hub.assistant-checkin', loaded: true, runnable: true, times: ['11:00'], runs: 3 },
    { job: 'compact', label: 'com.agent-hub.assistant-compact', loaded: true, runnable: false, times: [], interval: 300 },
  ];
  const later = [{ id: 'l3', at: '2026-11-25T15:00:00+01:00', prompt: 'ping the accountant' }];
  panel.hosts.m = { host: 'm', capabilities: { job_schedule: true, later: true }, info: { schedules: { jobs, later } }, jobs: {} };
  const body = render(Jobs, { props: { host: 'm', startOpen: true } }).body;
  assert.equal(body.match(/data-job-run/g)?.length, 1);
  assert.equal(body.match(/data-job-edit/g)?.length, 1);
  assert.equal(body.match(/data-job-builtin/g)?.length, 2);
  assert.match(body, /aria-label="Edit l3"/);
  assert.match(body, /aria-label="Run l3 now"/);
  assert.match(body, /aria-label="Delete l3"/);
  // an older node: hub-later rows stay read-only
  panel.hosts.m.capabilities = { job_schedule: true };
  const old = render(Jobs, { props: { host: 'm', startOpen: true } }).body;
  assert.doesNotMatch(old, /data-later-delete/);
  await vite.close();
});
