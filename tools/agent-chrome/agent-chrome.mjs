#!/usr/bin/env node
// Agent 专用 Chrome：所有 Agent 共用的后台无界面 Chrome，带用户日常 Chrome 的登录态。
// 为什么：连日常 Chrome 的 9222（chrome://inspect 开关）每个新连接都弹「允许远程调试」，Chrome 不提供永久允许；
// 非默认 user-data-dir + 固定端口启动的 Chrome 不弹窗、不抢焦点，可以被任意多个 Agent 同时连。
// 登录态：每次冷启动把日常 Chrome 的 Cookies 快照合并进来（Chrome 自己用钥匙串解密，不弹窗）。
// 会把登录绑定到设备、被复制就可能登出原浏览器的站点（Google、LinkedIn）不从日常 Chrome 拷，
// 用 `agent-chrome login <url>` 在专用 Chrome 里登录一次，之后一直保留。
import { spawn, execFileSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const APP = '/Applications/Google Chrome.app';
const BINARY = `${APP}/Contents/MacOS/Google Chrome`;
const DAILY_COOKIES = path.join(os.homedir(), 'Library/Application Support/Google/Chrome/Default/Cookies');
const ROOT = process.env.AGENT_CHROME_HOME || path.join(os.homedir(), '.agent-chrome');
const PROFILE = path.join(ROOT, 'profile');
const PID_FILE = path.join(ROOT, 'chrome.pid');
const LOCK_DIR = path.join(ROOT, 'start.lock');
const LOG = path.join(ROOT, 'chrome.log');
const PORT = Number(process.env.AGENT_CHROME_PORT || 9223);
const IDLE_MIN = Number(process.env.AGENT_CHROME_IDLE_MIN || 20);
// 这些站点的 Cookie 由专用 Chrome 自己保管，不用日常 Chrome 的覆盖（SQL LIKE 条件）。
// 新榜、友望是 Agent 在专用 Chrome 里用电脑微信扫码登录的，日常 Chrome 里的旧 token 已失效，不能盖过来
// mp.weixin.qq.com 同理：公众号后台登录态是 Agent 在专用 Chrome 里扫码拿到的（日常 Chrome 只有访客 Cookie），
// 不单列的话冷启动会被日常 Chrome 的旧 Cookie 整表覆盖、登录态丢失。
const OWN_SITES = ["host_key LIKE '%.google.%'", "host_key LIKE 'google.%'", "host_key LIKE '%youtube.com'", "host_key LIKE '%linkedin.com'",
  "host_key LIKE '%newrank.cn'", "host_key LIKE '%youwant.cn'", "host_key LIKE '%mp.weixin.qq.com'",
  // 阿里云：控制台会话在专用 Chrome 里单独登录，日常 Chrome 那份常是过期会话
  "host_key LIKE '%aliyun.com'"].join(' OR ');
// status 用来判断「有没有登录 Cookie」，只看名字是否存在，不读值
const LOGIN_COOKIES = [
  ['B站', 'bilibili.com', ['SESSDATA']],
  ['抖音', 'douyin.com', ['sessionid']],
  ['小红书', 'xiaohongshu.com', ['web_session']],
  ['快手', 'kuaishou.com', ['kuaishou.live.web_st']],
  ['知乎', 'zhihu.com', ['z_c0']],
  ['微博', 'weibo.com', ['SUB']],
  ['X', 'x.com', ['auth_token']],
  ['GitHub', 'github.com', ['user_session']],
  ['飞书', 'feishu.cn', ['session']],
  ['新榜', 'newrank.cn', ['token']],
  ['公众号', 'mp.weixin.qq.com', ['slave_sid', 'bizuin']],
  ['BOSS直聘', 'zhipin.com', ['wt2']],
  ['Google', 'google.com', ['SID']],
  ['LinkedIn', 'linkedin.com', ['li_at']],
];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ep = `http://127.0.0.1:${PORT}`;

// 用 node:http 而不是 fetch：Node 26 的 fetch 连正在关闭的 Chrome 时会抛 setTypeOfService EINVAL 直接崩进程
function getJson(url, timeout = 1500) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout }, (res) => {
      let d = '';
      res.on('data', (c) => d += c);
      res.on('end', () => { try { resolve(res.statusCode === 200 ? JSON.parse(d) : null); } catch { resolve(null); } });
    });
    req.on('error', () => resolve(null));
    req.on('timeout', () => { req.destroy(); resolve(null); });
  });
}
const alive = () => getJson(`${ep}/json/version`);
const readPid = () => { try { return Number(fs.readFileSync(PID_FILE, 'utf8')) || null; } catch { return null; } };

function chromeUA() {
  let major = '156';
  try { major = fs.readFileSync(`${APP}/Contents/Info.plist`, 'utf8').match(/CFBundleShortVersionString<\/key>\s*<string>(\d+)/)[1]; } catch {}
  return `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${major}.0.0.0 Safari/537.36`;
}

// 日常 Chrome 的 Cookies 快照合并进专用 profile：日常有的站点用日常的；
// OWN_SITES 和日常里没有的站点保留专用 Chrome 自己的。只在专用 Chrome 没运行时调用。
function syncCookies() {
  if (!fs.existsSync(DAILY_COOKIES)) return '日常 Chrome 没有 Cookies 文件，跳过同步';
  const dst = path.join(PROFILE, 'Default/Cookies');
  fs.mkdirSync(path.dirname(dst), { recursive: true });
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-chrome-sync-'));
  try {
    const merged = path.join(tmp, 'Cookies');
    execFileSync('sqlite3', [`file:${DAILY_COOKIES}?mode=ro`, `.backup '${merged}'`], { stdio: 'ignore', timeout: 20_000 });
    execFileSync('sqlite3', [merged, `DELETE FROM cookies WHERE ${OWN_SITES};`]);
    if (fs.existsSync(dst)) {
      const ver = (f) => execFileSync('sqlite3', [f, "SELECT value FROM meta WHERE key='version';"]).toString().trim();
      if (ver(dst) === ver(merged)) {
        execFileSync('sqlite3', [merged,
          `ATTACH '${dst}' AS a; INSERT OR REPLACE INTO main.cookies SELECT * FROM a.cookies WHERE (${OWN_SITES.replaceAll('host_key', 'a.cookies.host_key')}) OR a.cookies.host_key NOT IN (SELECT DISTINCT host_key FROM main.cookies);`]);
      }
    }
    fs.rmSync(`${dst}-journal`, { force: true });
    fs.copyFileSync(merged, dst);
    // 会话 Cookie（expires_utc=0、is_persistent=0）在专用 Chrome 启动时会被丢掉，
    // 而阿里云、不少政务和银行站点的登录态全是会话 Cookie，日常 Chrome 一直开着所以能用、这边却总是未登录。
    // 改成一年后过期的持久 Cookie，值不动，仍由 Chrome 自己解密。
    execFileSync('sqlite3', [dst,
      `UPDATE cookies SET is_persistent=1, has_expires=1, expires_utc=(strftime('%s','now')+31536000+11644473600)*1000000 WHERE is_persistent=0 OR expires_utc=0;`]);
    const n = execFileSync('sqlite3', [dst, 'SELECT count(*) FROM cookies;']).toString().trim();
    return `已同步登录态（${n} 条 Cookie）`;
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

async function start({ quiet = false } = {}) {
  if (await alive()) { if (!quiet) console.log(`已在运行：${ep}`); return true; }
  fs.mkdirSync(ROOT, { recursive: true });
  // 多个 Agent 同时 start 时只让一个去启动，其余等它起来
  let owner = false;
  try { fs.mkdirSync(LOCK_DIR); owner = true; } catch {
    const age = Date.now() - fs.statSync(LOCK_DIR).mtimeMs;
    if (age > 60_000) { fs.rmSync(LOCK_DIR, { recursive: true, force: true }); return start({ quiet }); }
  }
  try {
    if (owner) {
      await stop({ quiet: true });
      console.log(syncCookies());
      const out = fs.openSync(LOG, 'a');
      const proc = spawn(BINARY, [
        '--headless=new',
        `--remote-debugging-port=${PORT}`,
        `--user-data-dir=${PROFILE}`,
        `--user-agent=${chromeUA()}`,
        '--disable-blink-features=AutomationControlled',
        // Chrome 158 起把 Cookie 加密密钥绑定到 user-data-dir，从日常 Chrome 拷来的 Cookie 解不开就整表删掉
        '--disable-features=KeychainKeyProviderUserDataDirProtection',
        '--no-first-run', '--no-default-browser-check', '--disable-sync', '--mute-audio',
        '--window-size=1440,900',
        'about:blank',
      ], { detached: true, stdio: ['ignore', out, out] });
      proc.unref();
      fs.writeFileSync(PID_FILE, String(proc.pid));
      spawn(process.execPath, [fileURLToPath(import.meta.url), '_watch'], { detached: true, stdio: ['ignore', out, out] }).unref();
    }
    for (let i = 0; i < 150; i++) {
      if (await alive()) { console.log(`已启动：${ep}（闲置 ${IDLE_MIN} 分钟自动关闭）`); return true; }
      await sleep(200);
    }
    console.error(`30 秒内没起来，日志：${LOG}`);
    return false;
  } finally {
    if (owner) fs.rmSync(LOCK_DIR, { recursive: true, force: true });
  }
}

async function stop({ quiet = false } = {}) {
  const pid = readPid();
  if (pid) { try { process.kill(-pid, 'SIGTERM'); } catch { try { process.kill(pid, 'SIGTERM'); } catch {} } }
  for (let i = 0; i < 50 && (await alive()); i++) await sleep(100);
  try { execFileSync('pkill', ['-f', `--user-data-dir=${PROFILE}`], { stdio: 'ignore' }); } catch {}
  fs.rmSync(PID_FILE, { force: true });
  if (!quiet) console.log('已关闭');
}

// 闲置判断：页面列表（id + url）连续 IDLE_MIN 分钟没变化就关掉 Chrome
async function watch() {
  let sig = null, since = Date.now();
  for (;;) {
    await sleep(60_000);
    const list = await getJson(`${ep}/json/list`, 5000);
    if (!list) return;
    const now = JSON.stringify(list.filter((t) => t.type === 'page').map((t) => t.id + t.url).sort());
    if (now !== sig) { sig = now; since = Date.now(); continue; }
    if (Date.now() - since >= IDLE_MIN * 60_000) { await stop({ quiet: true }); return; }
  }
}

async function login(urls) {
  await stop({ quiet: true });
  console.log(syncCookies());
  console.log('已打开专用 Chrome 窗口：登录完成后按 Cmd+Q 退出这个窗口即可。');
  console.log('登录成功的站点要让专用 Chrome 长期保住，得把它的域名加进本文件的 OWN_SITES，否则下次 start 会被日常 Chrome 的旧 Cookie 整表盖掉。');
  const proc = spawn(BINARY, [`--user-data-dir=${PROFILE}`, '--no-first-run', '--no-default-browser-check', ...urls], { stdio: 'ignore' });
  await new Promise((r) => proc.on('exit', r));
  console.log('登录窗口已关闭，下次 start 会带上这些登录。');
}

async function status() {
  const v = await alive();
  const pid = readPid();
  if (v) {
    const pages = ((await getJson(`${ep}/json/list`)) || []).filter((t) => t.type === 'page').length;
    let mem = '';
    try { mem = execFileSync('sh', ['-c', `ps -axo rss=,command= | grep -F -- '--user-data-dir=${PROFILE}' | grep -v grep | awk '{s+=$1} END {printf "%.0f", s/1024}'`]).toString(); } catch {}
    console.log(`运行中：${ep}  ${v.Browser}  标签页 ${pages}  内存约 ${mem}MB  pid ${pid ?? '?'}`);
  } else console.log('未运行（需要时 agent-chrome start，或直接用，web-access 会提示）');
  const db = path.join(PROFILE, 'Default/Cookies');
  if (!fs.existsSync(db)) { console.log('专用 profile 还没有登录态，先 agent-chrome start'); return; }
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-chrome-st-'));
  try {
    execFileSync('sqlite3', [`file:${db}?mode=ro`, `.backup '${tmp}/c'`], { stdio: 'ignore' });
    const rows = LOGIN_COOKIES.map(([label, host, names]) => {
      const q = `SELECT count(*) FROM cookies WHERE host_key LIKE '%${host}' AND name IN (${names.map((n) => `'${n}'`).join(',')});`;
      return `${Number(execFileSync('sqlite3', [`${tmp}/c`, q]).toString()) ? '✓' : '·'} ${label}`;
    });
    console.log(`登录 Cookie（✓ 有，· 无；有 Cookie 不保证没过期）：${rows.join('  ')}`);
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
}

const [cmd = 'status', ...rest] = process.argv.slice(2);
const cmds = {
  start: () => start(), stop: () => stop(), status, _watch: watch,
  restart: async () => { await stop({ quiet: true }); return start(); },
  login: () => login(rest.length ? rest : ['https://accounts.google.com/']),
};
if (!cmds[cmd]) {
  console.log(`用法：agent-chrome <start|stop|restart|status|login [url...]>
  start    后台启动（已在跑就直接返回），同步日常 Chrome 的登录态；CDP 地址 ${ep}
  restart  重新同步登录态并重启（日常 Chrome 里刚登录了新站点时用）
  login    打开有窗口的专用 Chrome 让用户登录（Google、LinkedIn 等不从日常 Chrome 拷的站点）
  status   运行状态和各站点登录 Cookie`);
  process.exit(2);
}
const ok = await cmds[cmd]();
process.exit(ok === false ? 1 : 0);
