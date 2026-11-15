// Ready-to-paste setup text for a coding agent on a new machine, so it joins this hub as a node
// with its own assistant (Settings, Devices, +). It holds no secrets: the node makes its own token.

export type JoinOs = 'mac' | 'linux' | 'windows';

export const JOIN_OS: { id: JoinOs; label: string }[] = [
  { id: 'mac', label: 'macOS' },
  { id: 'linux', label: 'Linux' },
  { id: 'windows', label: 'Windows' },
];

export const REPO = 'git@github.com:dorostanian/agent-hub.git';
const DIR = '~/workspace/agent-hub';

/** The viewer's OS from navigator.platform ("MacIntel", "Win32", "Linux x86_64"), macOS otherwise. */
export function guessOs(platform: string): JoinOs {
  if (/^win/i.test(platform)) return 'windows';
  if (/linux|x11|bsd/i.test(platform) && !/android/i.test(platform)) return 'linux';
  return 'mac';
}

const intro = (hub: string, where: string) => `Set up ${where} as a new assistant node for my agent-hub at ${hub}, so its assistant shows up in the hub app and can talk to the other assistants.

First ask me for the node name (unique, lowercase, for example "studio") and a one-line description. Use them as <node-name> and <description> below.

While you work:
- No token, password or key is needed to join and none is in these steps. Never print, paste or commit a secret.
- Ask before anything you cannot undo.
- Report each step in one line.`;

const requirements: Record<'mac' | 'linux', string> = {
  mac: `Install what is missing: brew install git tmux go-task uv node (Node 22+). Tailscale app signed in to the same tailnet as the hub. The agent CLI installed and signed in.`,
  linux: `Install what is missing:
   sudo apt install -y git tmux python3 curl
   curl -LsSf https://astral.sh/uv/install.sh | sh
   sh -c "$(curl --location https://taskfile.dev/install.sh)" -- -d -b ~/.local/bin
   Node 22+ (nvm), the agent CLI installed and signed in.
   Tailscale: curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up (same tailnet as the hub).`,
};

const common = (hub: string) => [
  `Check the hub: curl -s -o /dev/null -w '%{http_code}\\n' ${hub}/api/auth/status prints 200. A 403 can mean this machine's Tailscale login is not in HUB_ALLOWED_LOGINS on the hub: tell me.`,
  `Clone: git clone ${REPO} ${DIR} (ask me for access if it fails).`,
  `Node config:
   cd ${DIR}/services/node && cp .env.example .env
   In .env set NODE_NAME=<node-name>, NODE_DESCRIPTION=<description>, HUB_URL=${hub}. Keep TMUX_TARGET at its default (it must match ASSISTANT_SESSION of the assistant).
   uv sync`,
];

const stt: Record<'mac' | 'linux', string> = {
  mac: `Speech to text for voice notes: brew install ffmpeg whisper-cpp (whisper-cli).
   Model: curl -L --create-dirs -o ~/.local/share/agent-hub/models/ggml-base.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin
   In services/node/.env set WHISPER_MODEL=<that file, full path> and WHISPER_BIN=<full path of whisper-cli>.
   Test: ffmpeg -f lavfi -i sine=frequency=440:duration=1 /tmp/t.wav && services/node/bin/stt-default /tmp/t.wav exits 0. Without this, voice notes show "transcription failed".`,
  linux: `Speech to text for voice notes: sudo apt install -y ffmpeg cmake g++ (dnf: ffmpeg-free cmake gcc-c++), then build whisper.cpp:
   git clone --depth 1 https://github.com/ggml-org/whisper.cpp ~/.local/share/agent-hub/whisper.cpp
   cd ~/.local/share/agent-hub/whisper.cpp && cmake -B build -DBUILD_SHARED_LIBS=OFF && cmake --build build -j --target whisper-cli
   Model: curl -L --create-dirs -o ~/.local/share/agent-hub/models/ggml-base.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin
   In services/node/.env set WHISPER_MODEL=<that file, full path> and WHISPER_BIN=<full path of whisper-cli>.
   Test: ffmpeg -f lavfi -i sine=frequency=440:duration=1 /tmp/t.wav && services/node/bin/stt-default /tmp/t.wav exits 0. Without this, voice notes show "transcription failed".`,
};

const service: Record<'mac' | 'linux', string> = {
  mac: `Run the node at login (launchd), from ${DIR}:
   sed -e "s#__REPO__#$PWD#g" -e "s#__HOME__#$HOME#g" -e "s#__UV__#$(command -v uv)#g" deploy/com.agent-hub.node.plist > ~/Library/LaunchAgents/com.agent-hub.node.plist
   launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.agent-hub.node.plist
   Log: ~/Library/Logs/agent-hub-node.log`,
  linux: `Run the node as a systemd user service (the repo ships launchd files only, so write this one):
   mkdir -p ~/.config/systemd/user
   ~/.config/systemd/user/agent-hub-node.service:
     [Unit]
     Description=agent-hub node
     [Service]
     WorkingDirectory=%h/workspace/agent-hub/services/node
     Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
     ExecStart=%h/.local/bin/uv run agent-hub-node
     Restart=always
     [Install]
     WantedBy=default.target
   systemctl --user daemon-reload && systemctl --user enable --now agent-hub-node
   loginctl enable-linger "$USER"   (keeps it running without a login)
   Log: journalctl --user -u agent-hub-node`,
};

const approve = `Approve the node. On first start it creates its own token in services/node/data/hub-token (mode 0600, never print it) and asks the hub for approval. Tell me to tap Approve on the "New assistant node <node-name>" card in the hub app (or run task device:approve on the hub machine); it waits 24 h. Then services/node/bin/hub-notify "test from <node-name>" shows up in the app.`;

const rules = `Assistant rules:
   cd ${DIR}/assistant && cp rules.local.example.md rules.local.md
   Fill it in with me (names, accounts, tools), no secrets in it. Optional: cp assistant.env.example assistant.env.
   Put ${DIR}/services/node/bin on the assistant's PATH.`;

const jobs: Record<'mac' | 'linux', string> = {
  mac: `Start the assistant: assistant/bin/assistant-session. It posts "online" in the app (tmux attach -t <session> to look, Ctrl-b d to leave). Then install the launchd jobs (session, compact, mail-watch, check-in, brief, caffeinate): cd ${DIR}/assistant && ./install.sh`,
  linux: `Start the assistant: assistant/bin/assistant-session. It posts "online" in the app (tmux attach -t <session> to look, Ctrl-b d to leave). The launchd jobs are macOS only, so add the same schedule with crontab -e:
   */5 * * * * ${DIR}/assistant/bin/assistant-session
   */5 * * * * ${DIR}/assistant/bin/assistant-compact
   30 * * * * ${DIR}/assistant/bin/assistant-prompt "[scheduled] mail-watch"
   0 11,14,17,20 * * * ${DIR}/assistant/bin/assistant-prompt "[scheduled] check-in"
   0 8 * * * ${DIR}/assistant/bin/assistant-prompt "[scheduled] morning brief"
   Job times set in the app only rewrite launchd jobs, so change them here.`,
};

const finish: Record<'mac' | 'linux', string> = {
  mac: `Check: services/node/bin/hub-hosts lists the other assistants. Later updates: task node:update in ${DIR} (pulls, tests, restarts the node).`,
  linux: `Check: services/node/bin/hub-hosts lists the other assistants. Later updates: task node:update in ${DIR} (pulls and tests); when it says node code changed, run systemctl --user restart agent-hub-node.`,
};

const windowsIntro = `Native Windows is not supported: the node drives the assistant through tmux and the scripts are bash. Run everything inside WSL 2 (Ubuntu):`;

const windowsPre = [
  `In PowerShell as administrator: wsl --install -d Ubuntu, restart Windows, open Ubuntu and create the Linux user. All steps below run inside Ubuntu unless they say PowerShell.`,
  `systemd in WSL (for the node service and cron): /etc/wsl.conf needs [boot] systemd=true (recent Ubuntu images have it). After a change: wsl --shutdown in PowerShell, then reopen Ubuntu.`,
  `Keep the checkout in the Linux file system (${DIR}), not under /mnt/c. Install Tailscale inside Ubuntu (next step) so the node reaches the hub from WSL.`,
];

const windowsPost = `Keep WSL running: it stops when no Windows process uses it, which stops the node and the assistant. In PowerShell (as your user, not admin):
   $a = New-ScheduledTaskAction -Execute "wsl.exe" -Argument "-d Ubuntu --exec sleep infinity"
   $s = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero)
   Register-ScheduledTask -TaskName "agent-hub WSL" -Action $a -Trigger (New-ScheduledTaskTrigger -AtLogOn) -Settings $s
   Start-ScheduledTask -TaskName "agent-hub WSL"`;

const done = `Tell me when <node-name> is online in the hub app, with what you set up and anything left open.`;

/** The full text for one OS, with the hub URL filled in. */
export function joinGuide(hub: string, os: JoinOs): string {
  hub = hub.replace(/\/+$/, '');
  const base: 'mac' | 'linux' = os === 'mac' ? 'mac' : 'linux';
  const steps = [
    ...(os === 'windows' ? windowsPre : []),
    requirements[base],
    ...common(hub),
    stt[base],
    service[base],
    approve,
    rules,
    jobs[base],
    finish[base],
    ...(os === 'windows' ? [windowsPost] : []),
    done,
  ];
  const where = os === 'windows' ? 'this Windows machine' : os === 'linux' ? 'this Linux machine' : 'this Mac';
  const head = intro(hub, where) + (os === 'windows' ? `\n\n${windowsIntro}` : '');
  return `${head}\n\nSteps:\n${steps.map((s, i) => `${i + 1}. ${s}`).join('\n')}\n`;
}

/** A node name the hub accepts (a-z, 0-9, _ and -, at most 32), from what was typed. */
export const nodeName = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, '')
    .slice(0, 32);

/** The one-liner that runs the hub's /install.sh; Windows gets the WSL 2 route in PowerShell.
 * Without a name the script asks for one. */
export function installCommand(hub: string, os: JoinOs, name = ''): string {
  hub = hub.replace(/\/+$/, '');
  const n = nodeName(name);
  const run = `curl -fsSL ${hub}/install.sh | ${n ? `NODE_NAME=${n} ` : ''}bash`;
  if (os !== 'windows') return run;
  return `# once, as administrator, then restart Windows and create the Linux user
wsl --install -d Ubuntu
# Tailscale inside WSL, same tailnet as the hub
wsl -d Ubuntu -- bash -lc "curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up"
wsl -d Ubuntu -- bash -lc "${run}"
# keep WSL (and the node) running after logon
$a = New-ScheduledTaskAction -Execute "wsl.exe" -Argument "-d Ubuntu --exec sleep infinity"
$s = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName "agent-hub WSL" -Action $a -Trigger (New-ScheduledTaskTrigger -AtLogOn) -Settings $s
Start-ScheduledTask -TaskName "agent-hub WSL"`;
}
