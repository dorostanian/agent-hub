import assert from 'node:assert/strict';
import { test } from 'node:test';
import { layout } from './rich.ts';

test('plain lines become blocks, a single line stays one block', () => {
  assert.equal(layout('Hello <b>there</b>'), '<div class="ln">Hello <b>there</b></div>');
  assert.equal(layout('a\nb'), '<div class="ln">a</div><div class="ln">b</div>');
  assert.equal(layout('a<br>b<br/>c'), '<div class="ln">a</div><div class="ln">b</div><div class="ln">c</div>');
  assert.equal(layout(''), '');
});

test('blank lines become one gap, leading and trailing ones go', () => {
  assert.equal(layout('\na\n\n\nb\n'), '<div class="ln">a</div><div class="ln s3">b</div>');
});

test('numbered and bullet lines are list rows with a marker', () => {
  assert.equal(
    layout('Steps\n1. one\n2) two'),
    '<div class="ln">Steps</div>' +
      '<div class="li s2" style="--mk:2.3ch"><span class="mk">1. </span>one</div>' +
      '<div class="li s1" style="--mk:2.3ch"><span class="mk">2) </span>two</div>',
  );
  const out = layout('• a\n- b\n* c');
  assert.equal(out.match(/<span class="mk">• <\/span>/g)?.length, 3);
  assert.ok(out.startsWith('<div class="li" style="--mk:1.6ch"><span class="mk">• </span>a</div>'));
});

test('not a list: no space after the marker, or a number that is a value', () => {
  assert.equal(layout('-5% today'), '<div class="ln">-5% today</div>');
  assert.equal(layout('10.30 meeting'), '<div class="ln">10.30 meeting</div>');
  assert.equal(layout('•'), '<div class="ln">•</div>');
});

test('a marker inside a leading bold keeps the bold on the text', () => {
  assert.equal(
    layout('<b>1. Linear on dev:</b> no secrets'),
    '<div class="li" style="--mk:2.3ch"><span class="mk">1. </span><b>Linear on dev:</b> no secrets</div>',
  );
});

test('two-digit lists widen every marker of the list', () => {
  const lines = Array.from({ length: 10 }, (_, i) => `${i + 1}. x`).join('\n');
  const out = layout(lines);
  assert.equal(out.match(/--mk:3.3ch/g)?.length, 10);
});

test('nested bullets get a level', () => {
  const out = layout('• top\n  • inner');
  assert.ok(out.includes('<div class="li s1" style="--mk:1.6ch;--lv:1"><span class="mk">• </span>inner</div>'));
});

test('long items spread out, short ones stay tight', () => {
  const long = 'word '.repeat(25).trim();
  const out = layout(`1. ${long}\n2. short`);
  assert.ok(out.includes('<div class="li s2" style="--mk:2.3ch"><span class="mk">2. </span>short</div>'));
  assert.ok(layout('1. a\n2. b').includes('class="li s1"'));
});

test('blank lines between long steps keep the bigger gap', () => {
  const out = layout('1. a\n\n2. b');
  assert.ok(out.includes('<div class="li s3" style="--mk:2.3ch"><span class="mk">2. </span>b</div>'));
});

test('a short first line ending in ":" before a list is a lead title', () => {
  const out = layout('Linear OAuth app for dev, what to set:<br>1. one<br>Tell me when it is in.');
  assert.ok(out.startsWith('<div class="ln lead">Linear OAuth app for dev, what to set:</div><div class="li s2"'));
  assert.ok(out.endsWith('<div class="ln s2">Tell me when it is in.</div>'));
  const longLead = `${'x'.repeat(70)}:\n1. one`;
  assert.ok(layout(longLead).startsWith('<div class="ln">'));
});

test('an all-bold first line is a title with room below', () => {
  assert.equal(
    layout('📋 <b>Update</b>\nsome text'),
    '<div class="ln">📋 <b>Update</b></div><div class="ln s2">some text</div>',
  );
  // not a title: plain words outside the bold
  assert.equal(layout('Go <b>now</b>\nok'), '<div class="ln">Go <b>now</b></div><div class="ln">ok</div>');
});

test('inline tags spanning a line break are closed and reopened', () => {
  assert.equal(layout('x <b>a\nb</b> c'), '<div class="ln">x <b>a</b></div><div class="ln"><b>b</b> c</div>');
  assert.equal(layout('<a href="x">a<br>b</a>'), '<div class="ln"><a href="x">a</a></div><div class="ln"><a href="x">b</a></div>');
});

test('colored highlights stay inline: list markers are found, a split one reopens with its class', () => {
  const out = layout('• <span class="bad">failed</span> on <mark class="warn">2 hosts</mark>');
  assert.ok(out.includes('<span class="mk">• </span><span class="bad">failed</span> on <mark class="warn">2 hosts</mark></div>'));
  assert.equal(layout('<mark class="good">a\nb</mark>'), '<div class="ln"><mark class="good">a</mark></div><div class="ln"><mark class="good">b</mark></div>');
});

test('pre, table and blockquote stay whole, newlines inside are kept', () => {
  const pre = '<pre>line 1\n\nline 2</pre>';
  assert.equal(layout(`Run:\n${pre}\nthen check`), `<div class="ln">Run:</div>${pre}<div class="ln">then check</div>`);
  assert.equal(layout(`a\n\n${pre}`), `<div class="ln">a</div><pre class="s3">line 1\n\nline 2</pre>`);
  const q = '<blockquote>quoted\ntext</blockquote>';
  assert.equal(layout(`${q}\nreply`), `${q}<div class="ln">reply</div>`);
  const t = '<table><tr><td>1</td></tr></table>';
  const box = '<div class="tbl"><table><tr><td><span class="c">1</span></td></tr></table></div>';
  assert.equal(layout(`x${t}y`), `<div class="ln">x</div>${box}<div class="ln">y</div>`);
});

test('a table from a markdown pipe table (hub render) stays one block with its classes, in a scroll box', () => {
  const t =
    '<table><thead><tr><th>Setup</th><th>PnL</th><th class="l">Note</th></tr></thead>' +
    '<tbody><tr><td>E alone</td><td>71.0k</td><td class="l good">best</td></tr></tbody></table>';
  const box =
    '<div class="tbl"><table><thead><tr><th><span class="c">Setup</span></th><th><span class="c">PnL</span></th><th class="l"><span class="c">Note</span></th></tr></thead>' +
    '<tbody><tr><td><span class="c">E alone</span></td><td><span class="c">71.0k</span></td><td class="l good"><span class="c">best</span></td></tr></tbody></table></div>';
  assert.equal(layout(`📊 <b>Runs</b>${t}next`), `<div class="ln">📊 <b>Runs</b></div>${box.replace('class="tbl"', 'class="s2 tbl"')}<div class="ln">next</div>`);
  assert.equal(layout(`a\n\n${t}`), `<div class="ln">a</div>${box.replace('class="tbl"', 'class="s3 tbl"')}`);
  const out = layout(`1. Results:\n${t}\n2. Next`);
  assert.ok(out.includes(`<span class="mk">1. </span>Results:${box}</div>`));
});

test('a table cell with inline tags and a line break keeps them inside its span', () => {
  const t = '<table><tr><td class="l"><a href="https://x">query-service#35</a> fix: long\ntitle</td><td></td></tr></table>';
  assert.equal(
    layout(t),
    '<div class="tbl"><table><tr><td class="l"><span class="c"><a href="https://x">query-service#35</a> fix: long\ntitle</span></td><td><span class="c"></span></td></tr></table></div>',
  );
});

test('nested blockquotes stay one block', () => {
  const q = '<blockquote>a<blockquote>b\nc</blockquote>d</blockquote>';
  assert.equal(layout(q), q);
});

test('a block right under a list item belongs to that item', () => {
  const out = layout('1. Run:\n<pre>task test</pre>\n2. Deploy');
  assert.ok(out.includes('<span class="mk">1. </span>Run:<pre>task test</pre></div>'));
  assert.ok(out.includes('<span class="mk">2. </span>Deploy</div>'));
});

test('long inline code gets break points, short code, links and pre do not', () => {
  const out = layout('use <code>&lt;dev URL&gt;/api/portal/&lt;us|eu&gt;/v1/agent/apps</code>');
  assert.ok(out.includes('<code>&lt;dev URL&gt;/<wbr>api/<wbr>portal/<wbr>&lt;us|eu&gt;/<wbr>v1/<wbr>agent/<wbr>apps</code>'));
  assert.ok(layout('<code>v2.42.0</code>').includes('<code>v2.42.0</code>'));
  const url = '<code>https://example.com/a/very/long/path/here</code>';
  assert.ok(layout(url).includes(url));
  const pre = '<pre><code>mondrio-infra:secrets.agent_chat_linear_client_id</code></pre>';
  assert.equal(layout(pre), pre);
});

test('the screenshot message lays out as a lead, four loose steps and a closing line', () => {
  const html =
    'Linear OAuth app for dev, what to set:<br>1. In Linear: Settings → API → OAuth applications → new app. Scope: <b>read</b> (that\'s all the code asks for).<br>' +
    '2. Callback URL: <code>&lt;dev platform URL&gt;/api/v1/agent/apps/linear/callback</code>. If dev runs with a link region, use the portal path instead.<br>' +
    '3. Dev stack config: <code>pulumi config set --secret --stack mondrio-org/dev mondrio-infra:secrets.agent_chat_linear_client_id ...</code> and more.<br>' +
    '4. Deploy dev infra, then Connect Linear on the dev connected apps page.<br>Tell me when it\'s in. The demo build has already started.';
  const out = layout(html);
  assert.equal(out.match(/<div class="li s2"/g)?.length, 4);
  assert.ok(out.startsWith('<div class="ln lead">'));
  assert.ok(out.endsWith('<div class="ln s2">Tell me when it\'s in. The demo build has already started.</div>'));
});
