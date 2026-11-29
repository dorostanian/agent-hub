import type { SystemStats } from './system';
import type { Effort } from './effort';
import type { Capabilities, ConnectorAlert } from './hostinfo';
import type { MsgItem, WaitingItem } from './status';

export type Activity = { at: string | null; kind: 'text' | 'tool' | 'result'; text: string };

export type Agent = {
  id: string;
  type: string;
  description: string;
  depth: number | null;
  shape: string | null;
  finished: boolean;
  started_at: string | null;
  last_at: string | null;
  last_activity: string;
  kind?: 'scheduled' | 'work';
  /** reasoning effort of its newest request, read from the transcript */
  effort?: string | null;
  /** model of its newest reply (`claude-opus-5-5`), or the alias it was spawned with */
  model?: string | null;
  /** background shells it started that still run: it stays active (busy) while any do */
  shells?: number;
  tail: Activity[];
};

/** A background shell of the master session (dev server, tunnel, watcher): not work. */
export type Process = {
  id: string;
  kind?: 'process';
  description: string;
  command: string;
  started_at: string | null;
  running: boolean;
  /** once ended: completed, failed, killed, stopped, gone */
  status?: string;
  ended_at?: string | null;
};

export type AppLink = { name: string; url: string; icon: string };

export type Command = {
  name: string;
  description: string;
  icon: string;
  text: string;
  action: 'interrupt' | 'compact' | null;
  confirm: boolean;
  args: string | null;
  pinned: boolean;
};

export type Host = {
  name: string;
  display_name?: string | null; // set by renaming in the app; routing keeps `name`
  online: boolean;
  last_seen: string | null;
  master_state: string;
  status_html: string;
  status_at: string | null;
  status_waiting?: WaitingItem[];
  activity?: {
    now?: string;
    kind?: 'scheduled' | 'work';
    last?: { text: string; at: string | null; kind?: 'scheduled' | 'work' };
  };
  agents: {
    session?: string | null;
    active?: Agent[];
    finished?: Agent[];
    /** background shells/tasks counted in the CLI footer (named or not) */
    background?: number;
    /** background shells named from the transcript: running first, then a few that ended */
    processes?: Process[];
    /** effort the main session used last */
    effort?: string | null;
  };
  description?: string;
  commands: Command[];
  prefs: { voice_replies?: boolean };
  /** muted on every device: no push, toast or sound */
  muted?: boolean;
  /** what the node reports for settings; null = older node */
  capabilities?: Capabilities | null;
  /** this assistant's reasoning effort (and Codex, Claude or Copilot models) */
  effort?: Effort;
  /** model and effort the main session actually runs (null when the node cannot tell) */
  main_run?: { model?: string | null; effort?: string | null };
  /** CPU and memory of the node's machine (null until the node sends it) */
  system?: SystemStats | null;
  /** connectors the last check found failing or could not check (top bar warning) */
  connector_alerts?: ConnectorAlert[];
  unread: number;
  last_read_id: number;
  /** open action messages (hub-notify --action) for the "Needs you" bell */
  actions?: Msg[];
};

export type FormField = {
  name: string;
  label?: string;
  type?: 'text' | 'textarea' | 'number' | 'select' | 'multiselect' | 'date' | 'toggle';
  options?: string[];
  required?: boolean;
  default?: unknown;
  placeholder?: string;
};

export type FormSpec = { title?: string; submit?: string; fields: FormField[] };

/** A file on a message: served at `url`, downloaded under its original `name`. */
export type MsgFile = { url: string; name: string; size: number; type: string };

export type Msg = {
  id: number;
  host: string;
  direction: 'in' | 'out';
  kind: string;
  text: string;
  html: string;
  reply_to: number | null;
  buttons: string[][] | null;
  form: FormSpec | null;
  select: { options: string[]; multi?: boolean } | null;
  answer: { type: string; value: unknown } | null;
  /** per-item decisions (hub-notify --items), each answered on its own */
  items?: MsgItem[] | null;
  reactions: string[];
  audio_url: string | null;
  images?: string[] | null;
  /** attachments (hub-notify --file, or the composer's file button) */
  files?: MsgFile[] | null;
  user: string | null;
  /** kind "peer": the other assistant, and the shared #p id */
  peer?: string | null;
  peer_ref?: number | null;
  created_at: string;
  /** read receipts on the user's messages: the node got it, the agent CLI took it */
  delivered_at?: string | null;
  seen_at?: string | null;
  /** hub-notify --action: shown in the bell until done or past `due` (ISO) */
  action?: boolean;
  due?: string | null;
  done_at?: string | null;
  /** the topic it belongs to inside the host's chat (a message with no topic yet is in the Inbox) */
  thread_id?: number | null;
  /** hub-progress: the worker (subagent description) that wrote this line */
  worker?: string | null;
  pending?: boolean;
  failed?: boolean;
};

/** A topic inside a host's chat, with its latest activity (ids are null while it is empty). */
/** Threads the hub found on one topic, with a suggested common name (merge dialog). */
export type ThreadGroup = { title: string; score: number; terms: string[]; ids: number[] };

export type Thread = {
  id: number;
  title: string;
  created_at: string;
  /** latest message's time, else the thread's creation */
  last_at: string;
  last_id: number | null;
  /** latest assistant message, for the unseen dot */
  last_out_id: number | null;
  count: number;
  /** the thread's key facts, shown above its messages, in order */
  pins?: Pin[];
  /** remaining work (tickets, fixes, next steps), in the thread's side panel */
  checklist?: ChecklistItem[];
  /** the assistant's short paragraph on the latest ~50 messages (hub-thread summary), and when */
  summary?: string;
  summary_at?: string | null;
  /** the host's Inbox: messages with no topic yet land here until the assistant files them */
  inbox?: boolean;
  /** silenced on every device: no push, toast or sound (messages and unread still show) */
  muted?: boolean;
};

/** One of a thread's pins. */
export type Pin = {
  id: number;
  title: string;
  /** the source, edited as is: light markdown (**bold**, `code`, [text](url)) or message HTML */
  text: string;
  /** `text` rendered and sanitized by the hub, like a message */
  html: string;
  /** who last wrote it */
  by: 'user' | 'assistant';
  /** the message it was pinned from */
  message_id: number | null;
  created_at: string;
  updated_at: string;
};

export type ChecklistStatus = 'open' | 'working' | 'done' | 'dismissed';

/** One to-do of a thread's checklist. */
export type ChecklistItem = {
  id: number;
  text: string;
  /** open; working: the user tapped Work on this, the assistant ticks it when finished;
   * dismissed: put aside, restorable */
  status: ChecklistStatus;
  /** status is done (older hubs send only this) */
  done: boolean;
  /** an open item flagged as waiting on something: the reason (null: not flagged) */
  blocked?: string | null;
  /** human: needs the user (asking someone, an approval, a merge, a payment, a login, a
   * decision); robot: an agent can do it alone (older hubs: none, read as robot) */
  kind?: 'human' | 'robot' | null;
  /** who added it */
  by: 'user' | 'assistant';
  /** the message it came from */
  message_id: number | null;
  created_at: string;
  /** when it was ticked, null while open */
  done_at: string | null;
};

/** The open tab of a host's chat: everything or one thread. */
export type View = 'all' | number;

export type PushEvent = 'message' | 'question' | 'agent' | 'alert';

export type PushSettings = {
  enabled: boolean;
  events: PushEvent[];
  muted_until: string | null;
  quiet_start: string | null;
  quiet_end: string | null;
};
