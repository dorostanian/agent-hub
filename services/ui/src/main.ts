import { mount } from 'svelte';
import './app.css';
import App from './App.svelte';

// iOS ignores user-scalable=no: block pinch zoom here
for (const ev of ['gesturestart', 'gesturechange', 'gestureend']) {
  document.addEventListener(ev, (e) => e.preventDefault(), { passive: false });
}
document.addEventListener(
  'touchmove',
  (e) => {
    if (e.touches.length > 1) e.preventDefault();
  },
  { passive: false },
);

export default mount(App, { target: document.getElementById('app')! });
