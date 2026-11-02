/** Sub tabs of the Agent-hub settings scope, one section each. */
export const HUB_TABS = ['effort', 'peers', 'menu', 'voice', 'apps', 'secrets', 'pin', 'devices'] as const;
export type HubTab = (typeof HUB_TABS)[number];

const KEY = 'settings-hub-tab';

/** Tabs worth showing: assistant to assistant needs two or more hosts. */
export function visibleHubTabs(hostCount: number): HubTab[] {
  return HUB_TABS.filter((t) => t !== 'peers' || hostCount > 1);
}

/** The saved tab if it is still shown, else the first one. */
export function pickHubTab(saved: string | null, shown: readonly HubTab[]): HubTab {
  return shown.find((t) => t === saved) ?? shown[0] ?? 'effort';
}

export function loadHubTab(): string | null {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function saveHubTab(t: HubTab) {
  try {
    localStorage.setItem(KEY, t);
  } catch {
    /* private mode */
  }
}
