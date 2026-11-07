// Root helper: the install command (run once with sudo on the host) and an argv shown as a
// shell line, quoted where needed, so the approval card shows exactly what runs as root.

export const installCommand = (key: string) => `task root-helper:install -- --key ${key}`;

const SAFE = /^[A-Za-z0-9_./:=@%+-]+$/;

export const argvText = (argv: string[]) =>
  argv.map((a) => (SAFE.test(a) ? a : `'${a.replaceAll("'", `'\\''`)}'`)).join(' ');
