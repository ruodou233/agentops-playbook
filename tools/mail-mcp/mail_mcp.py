#!/usr/bin/env python3
"""邮件 MCP 接口（stdio / JSON-RPC 2.0），给 DeepSeek Harness（dsh）、Claude Code、Codex 等 Agent 用。

只用标准库，系统自带的 python3 就能跑。账号和授权码读 ~/.config/agent-mail/credentials.json。单账号写一个对象；
多账号写 {"accounts": [{...}, {...}]}，第一个是默认账号，工具用可选参数 account（邮箱地址）选账号：

    {
      "address": "you@gmail.com",
      "app_password": "16 位应用专用密码",
      "display_name": "可选",
      "smtp_host": "smtp.gmail.com", "smtp_port": 465,
      "imap_host": "imap.gmail.com", "imap_port": 993
    }

除 address / app_password 外都有 Gmail 默认值，iCloud 等其他邮箱写明 host/port。收发都走 SSL，端口 465/993。

工具：
  mail_send     发信，支持 html 正文和本地附件
  mail_list     列某个文件夹最近的邮件（默认 INBOX）
  mail_read     读一封邮件全文（默认不标记已读）
  mail_search   按关键词搜标题 / 发件人 / 正文
  mail_folders  文件夹列表
  mail_accounts 已接入的账号
"""

import email
import imaplib
import json
import mimetypes
import os
import re
import smtplib
import ssl
import sys
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, parsedate_to_datetime

CONFIG_PATH = os.path.expanduser("~/.config/agent-mail/credentials.json")
DEFAULTS = {
    "display_name": "",
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 465,
    "imap_host": "imap.gmail.com",
    "imap_port": 993,
}
MAX_BODY = 8000          # 读信默认给多少字正文，省 token
LIST_FIELDS = ("uid", "from", "subject", "date", "snippet", "unread", "attachments")


# ---------------- 账号配置 ----------------

def _accounts():
    if not os.path.exists(CONFIG_PATH):
        raise RuntimeError(
            "邮箱未配置：%s 不存在。把邮箱地址和 SMTP/IMAP 授权码写进去（Gmail 用应用专用密码）。" % CONFIG_PATH)
    with open(CONFIG_PATH, encoding="utf-8") as f:
        data = json.load(f)
    return data["accounts"] if "accounts" in data else [data]


def _config(account=None):
    accounts = _accounts()
    raw = accounts[0]
    if account:
        found = [a for a in accounts if a.get("address", "").lower() == account.strip().lower()]
        if not found:
            raise RuntimeError("没有这个账号：%s。已接入：%s" % (account, ", ".join(a.get("address", "?") for a in accounts)))
        raw = found[0]
    cfg = dict(DEFAULTS, **raw)
    for key in ("address", "app_password"):
        if not cfg.get(key):
            raise RuntimeError("邮箱未配置：%s 的账号 %s 缺少 %s。" % (CONFIG_PATH, cfg.get("address", "?"), key))
    return cfg


def mail_accounts():
    accounts = _accounts()
    return {"accounts": [a.get("address") for a in accounts], "default": accounts[0].get("address")}


def _imap(cfg):
    conn = imaplib.IMAP4_SSL(cfg["imap_host"], int(cfg["imap_port"]),
                             ssl_context=ssl.create_default_context())
    conn.login(cfg["address"], cfg["app_password"])
    return conn


def _quote(folder):
    """IMAP 文件夹名带空格或中文时要加引号。"""
    return '"%s"' % folder if re.search(r'[\s"]', folder) else folder


def _decode(raw):
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw)))
    except Exception:  # noqa: BLE001 - 头部编码千奇百怪，坏了就原样返回
        return raw if isinstance(raw, str) else raw.decode("utf-8", "replace")


def _addr_list(raw):
    return [a for _, a in getaddresses([_decode(raw)]) if a]


# ---------------- 读信 ----------------

def _body_text(msg, limit):
    """优先 text/plain，没有就把 html 的标签去掉。"""
    plain, html = None, None
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        try:
            text = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:  # noqa: BLE001
            continue
        if ctype == "text/plain" and plain is None:
            plain = text
        elif ctype == "text/html" and html is None:
            html = text
    if plain is None and html is not None:
        plain = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", html, flags=re.I)
        plain = re.sub(r"<[^>]+>", " ", plain)
        plain = re.sub(r"&nbsp;", " ", plain)
        plain = re.sub(r"[ \t]+", " ", plain)
        plain = re.sub(r"\n\s*\n+", "\n\n", plain)
    text = (plain or "").strip()
    return text if len(text) <= limit else text[:limit] + "…（截断，全文 %d 字）" % len(text)


def _attachments(msg):
    out = []
    for part in msg.walk():
        name = part.get_filename()
        if name:
            out.append({"filename": _decode(name), "size": len(part.get_payload(decode=True) or b"")})
    return out


def _fetch(conn, uids, folder, peek=True):
    """按 uid 拉整封信。peek=True 时不把邮件标成已读。"""
    conn.select(_quote(folder), readonly=peek)
    out = []
    for uid in uids:
        typ, data = conn.uid("FETCH", uid, "(BODY.PEEK[])" if peek else "(RFC822)")
        if typ != "OK" or not data or not isinstance(data[0], tuple):
            continue
        msg = email.message_from_bytes(data[0][1])
        out.append((uid, msg))
    return out


def _summary(uid, msg, unread):
    snippet = _body_text(msg, 120).replace("\n", " ")
    item = {
        "uid": uid,
        "from": _decode(msg.get("From")),
        "subject": _decode(msg.get("Subject")),
        "date": _decode(msg.get("Date")),
        "snippet": snippet,
        "unread": unread,
    }
    att = _attachments(msg)
    if att:
        item["attachments"] = [a["filename"] for a in att]
    return item


def mail_list(folder="INBOX", limit=20, unread=False, since=None, account=None):
    cfg = _config(account)
    limit = max(1, min(int(limit or 20), 100))
    conn = _imap(cfg)
    try:
        typ, _ = conn.select(_quote(folder), readonly=True)
        if typ != "OK":
            raise RuntimeError("打不开文件夹 %s（用 mail_folders 看有哪些）" % folder)
        criteria = []
        if unread:
            criteria.append("UNSEEN")
        if since:
            criteria += ["SINCE", _imap_date(since)]
        typ, data = conn.uid("SEARCH", None, *(criteria or ["ALL"]))
        if typ != "OK":
            raise RuntimeError("搜索失败：%s" % data)
        uids = (data[0] or b"").split()
        picked = uids[-limit:][::-1]
        typ, flags = conn.uid("FETCH", b",".join(picked), "(FLAGS)") if picked else ("OK", [])
        unseen = set()
        for line in flags or []:
            if isinstance(line, tuple):
                line = line[0]
            line = line.decode("utf-8", "replace") if isinstance(line, bytes) else str(line)
            m = re.search(r"UID (\d+)", line)
            if m and "\\Seen" not in line:
                unseen.add(m.group(1))
        items = [_summary(uid.decode(), msg, uid.decode() in unseen)
                 for uid, msg in _fetch(conn, picked, folder)]
        return {"folder": folder, "total": len(uids), "returned": len(items), "messages": items}
    finally:
        _close(conn)


def mail_read(uid=None, folder="INBOX", mark_read=False, body_limit=MAX_BODY, account=None):
    if uid in (None, ""):
        raise ValueError("需要 uid（先 mail_list 拿 uid）")
    cfg = _config(account)
    conn = _imap(cfg)
    try:
        rows = _fetch(conn, [str(uid)], folder, peek=not mark_read)
        if not rows:
            raise RuntimeError("在 %s 里找不到 uid=%s" % (folder, uid))
        _, msg = rows[0]
        return {
            "uid": str(uid),
            "folder": folder,
            "from": _decode(msg.get("From")),
            "to": _addr_list(msg.get("To")),
            "cc": _addr_list(msg.get("Cc")),
            "subject": _decode(msg.get("Subject")),
            "date": _decode(msg.get("Date")),
            "attachments": _attachments(msg),
            "body": _body_text(msg, int(body_limit or MAX_BODY)),
        }
    finally:
        _close(conn)


def mail_search(q=None, folder="INBOX", limit=20, account=None):
    if not q:
        raise ValueError("需要 q（关键词）")
    cfg = _config(account)
    limit = max(1, min(int(limit or 20), 50))
    conn = _imap(cfg)
    try:
        conn.select(_quote(folder), readonly=True)
        # 标题、发件人、正文各搜一次，合并去重，UID 新的在前
        found = {}
        for field in ("SUBJECT", "FROM", "BODY"):
            # 非 ASCII 关键词要走 IMAP literal 传字节，直接拼进命令会被 imaplib 按 ASCII 编码而报错
            conn.literal = q.encode("utf-8")
            typ, data = conn.uid("SEARCH", "CHARSET", "UTF-8", field)
            if typ == "OK" and data and data[0]:
                for uid in data[0].split():
                    found[uid] = True
        uids = sorted(found, key=lambda b: int(b), reverse=True)[:limit]
        items = [_summary(uid.decode(), msg, True) for uid, msg in _fetch(conn, uids, folder)]
        return {"query": q, "folder": folder, "matches": len(found), "returned": len(items), "messages": items}
    finally:
        _close(conn)


def mail_folders(account=None):
    cfg = _config(account)
    conn = _imap(cfg)
    try:
        typ, data = conn.list()
        out = []
        for line in data or []:
            text = line.decode("utf-8", "replace") if isinstance(line, bytes) else str(line)
            m = re.match(r'\((?P<flags>[^)]*)\)\s+"(?P<delim>[^"]*)"\s+(?P<name>.*)$', text)
            if not m:
                continue
            out.append({"name": m.group("name").strip('"'), "flags": m.group("flags")})
        return {"folders": out}
    finally:
        _close(conn)


def _close(conn):
    try:
        conn.close()
    except Exception:  # noqa: BLE001
        pass
    try:
        conn.logout()
    except Exception:  # noqa: BLE001
        pass


def _imap_date(s):
    """'2026-11-01' → '01-Nov-2026'（IMAP 只认这个格式）。"""
    from datetime import datetime
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).strftime("%d-%b-%Y")
        except ValueError:
            continue
    raise ValueError("since 用 YYYY-MM-DD")


# ---------------- 发信 ----------------

def mail_send(to=None, subject=None, body="", cc=None, bcc=None, html=False, attachments=None, from_name=None, account=None):
    cfg = _config(account)
    to = [to] if isinstance(to, str) else list(to or [])
    if not to:
        raise ValueError("需要 to（收件人，可多个）")
    if subject is None:
        raise ValueError("需要 subject")

    msg = EmailMessage()
    msg["From"] = formataddr((from_name or cfg["display_name"], cfg["address"]))
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join([cc] if isinstance(cc, str) else cc)
    if bcc:
        msg["Bcc"] = ", ".join([bcc] if isinstance(bcc, str) else bcc)
    msg["Subject"] = subject
    if html:
        msg.set_content(re.sub(r"<[^>]+>", " ", body), subtype="plain")
        msg.add_alternative(body, subtype="html")
    else:
        msg.set_content(body)

    sent_files = []
    for path in attachments or []:
        path = os.path.expanduser(path)
        if not os.path.isfile(path):
            raise RuntimeError("附件不存在：%s" % path)
        ctype, _ = mimetypes.guess_type(path)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        with open(path, "rb") as f:
            msg.add_attachment(f.read(), maintype=maintype, subtype=subtype,
                               filename=os.path.basename(path))
        sent_files.append({"filename": os.path.basename(path), "size": os.path.getsize(path)})

    ctx = ssl.create_default_context()
    port = int(cfg["smtp_port"])
    if port == 465:
        server = smtplib.SMTP_SSL(cfg["smtp_host"], port, timeout=30, context=ctx)
    else:
        server = smtplib.SMTP(cfg["smtp_host"], port, timeout=30)
        server.starttls(context=ctx)
    try:
        server.login(cfg["address"], cfg["app_password"])
        server.send_message(msg)
    finally:
        try:
            server.quit()
        except Exception:  # noqa: BLE001
            pass

    return {"sent": True, "from": cfg["address"], "to": to,
            "cc": msg.get("Cc") or [], "subject": subject, "attachments": sent_files}


# ---------------- JSON-RPC ----------------

INSTRUCTIONS = """邮件收发。账号已配好，直接用，不需要问用户地址或密码。
发信前把收件人、主题、正文给用户看一眼再发（用户明确说"直接发"的除外）。
mail_list 返回的 uid 只在同一个账号的同一个文件夹内有意义。接了多个邮箱时用 account 参数（邮箱地址）选账号，不填用默认账号，mail_accounts 列出全部账号。附件路径用本机绝对路径。"""

ACCOUNT_PROP = {"type": "string", "description": "用哪个邮箱（地址），不填用默认账号"}

TOOLS = [
    ("mail_send", "发一封邮件，支持纯文本或 html 正文、本地附件。",
     {"type": "object",
      "properties": {
          "to": {"type": "array", "items": {"type": "string"}, "description": "收件人邮箱，可多个"},
          "subject": {"type": "string"},
          "body": {"type": "string", "description": "正文；html=true 时传 html"},
          "cc": {"type": "array", "items": {"type": "string"}},
          "bcc": {"type": "array", "items": {"type": "string"}},
          "html": {"type": "boolean", "description": "正文是 html", "default": False},
          "attachments": {"type": "array", "items": {"type": "string"},
                          "description": "本机文件绝对路径"},
          "from_name": {"type": "string", "description": "显示名，默认用配置里的"},
          "account": ACCOUNT_PROP},
      "required": ["to", "subject"]}),
    ("mail_list", "列某个文件夹最近的邮件（默认收件箱），新的在前。",
     {"type": "object",
      "properties": {
          "folder": {"type": "string", "default": "INBOX"},
          "limit": {"type": "integer", "default": 20},
          "unread": {"type": "boolean", "description": "只看未读", "default": False},
          "since": {"type": "string", "description": "YYYY-MM-DD"},
          "account": ACCOUNT_PROP},
      "required": []}),
    ("mail_read", "读一封邮件的正文和附件清单，默认不标记已读。",
     {"type": "object",
      "properties": {
          "uid": {"type": "string"},
          "folder": {"type": "string", "default": "INBOX"},
          "mark_read": {"type": "boolean", "default": False},
          "body_limit": {"type": "integer", "description": "正文最多多少字", "default": MAX_BODY},
          "account": ACCOUNT_PROP},
      "required": ["uid"]}),
    ("mail_search", "按关键词搜标题、发件人、正文。",
     {"type": "object",
      "properties": {
          "q": {"type": "string"},
          "folder": {"type": "string", "default": "INBOX"},
          "limit": {"type": "integer", "default": 20},
          "account": ACCOUNT_PROP},
      "required": ["q"]}),
    ("mail_folders", "列出所有文件夹（找归档、已发送、垃圾箱用）。",
     {"type": "object", "properties": {"account": ACCOUNT_PROP}, "required": []}),
    ("mail_accounts", "列出已接入的邮箱账号和默认账号。",
     {"type": "object", "properties": {}, "required": []}),
]

FUNCS = {
    "mail_send": mail_send,
    "mail_list": mail_list,
    "mail_read": mail_read,
    "mail_search": mail_search,
    "mail_folders": mail_folders,
    "mail_accounts": mail_accounts,
}


def respond(rid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": rid}
    if error is not None:
        msg["error"] = {"code": -32000, "message": str(error)}
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(req):
    rid, method, params = req.get("id"), req.get("method"), req.get("params") or {}
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion") or "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "agent-mail", "version": "0.1.0"},
                "instructions": INSTRUCTIONS}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": d, "inputSchema": s} for n, d, s in TOOLS]}
    if method == "tools/call":
        name = params.get("name")
        if name not in FUNCS:
            raise ValueError("没有这个工具：%s" % name)
        try:
            out = FUNCS[name](**(params.get("arguments") or {}))
        except Exception as e:  # 工具出错按 MCP 约定放进结果里，模型能看到原因
            return {"content": [{"type": "text", "text": "出错：%s" % e}], "isError": True}
        return {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, separators=(",", ":"))}]}
    if method == "ping":
        return {}
    raise ValueError("不支持的方法：%s" % method)


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        if req.get("id") is None:      # 通知不回
            continue
        try:
            respond(req["id"], handle(req))
        except Exception as e:         # noqa: BLE001
            respond(req["id"], error=e)


if __name__ == "__main__":
    main()
