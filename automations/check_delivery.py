"""本地只读预检。远端文档、本人消息和当日写入权由 daily-handoff.md 处理。"""
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
TZ = timezone(timedelta(hours=8))
DOC = re.compile(r'https://[\w.-]+\.feishu\.cn/docx/([a-zA-Z0-9]+)')
MESSAGE = re.compile(r'^<!--\s*message_id:\s*(om_[a-zA-Z0-9_-]+)\s*-->\s*$', re.M)
RECIPIENT = re.compile(r'^<!--\s*recipient:\s*(ou_[a-zA-Z0-9_-]+)\s*-->\s*$', re.M)


def read(path):
    return path.read_text() if path.is_file() else ''


def useful(body):
    text = re.sub(r'https?://\S+|<!--.*?-->', '', body, flags=re.S).strip(' \t\n*-#>')
    if re.match(r'(?:很|非常)?(?:抱歉|对不起|无法回答|无法提供|不能提供|拒绝回答|我无法|我不能|内容违规|I cannot|I can.t assist)', text, re.I):
        return False
    return len(text) >= 12 or bool(re.search(r'无(?:合格)?新增.{1,}查', text))


def dated(text, day):
    header = re.sub(r'\s+', '', text.partition('\n')[0]).replace('年', '-').replace('月', '-').replace('日', '')
    return re.findall(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)', header) == [day]


def news_state(reports, day):
    """本地孤立编号、旧稿、错日及多稿冲突均留待查证，不推断应重发。"""
    drafts = [r.strip() for r in reports if r.strip()]
    if not drafts:
        return '未见主稿，先查文档与私聊'
    if len(drafts) != 1:
        return '多稿，核对链接与本人私聊'
    text = drafts[0]
    if text.splitlines()[0].lstrip('# ').strip() != '每日资讯简报｜' + day:
        return '标题或日期不符，核查原件'
    body = text.partition('\n')[2]
    if not useful(re.sub(r'^.*feishu\.cn/docx/.*$', '', body, flags=re.M)):
        return '正文待补，另查私聊'
    docs = set(DOC.findall(text))
    receipts = set(MESSAGE.findall(text))
    recipients = set(RECIPIENT.findall(text))
    config = read(HERE / 'polymarket-watch/OPERATIONS.md')
    expected = set(re.findall(r'(?:向原收件人|向用户本人)\s+`?(ou_[a-zA-Z0-9_-]+)', config))
    expected.discard('ou_' + '0' * 32)
    if len(docs) == len(receipts) == len(expected) == 1 and recipients == expected:
        return '本地回执匹配，按本人私聊核实'
    if receipts or docs or recipients or 'delivery_uuid:' in text:
        return '发件线索待核，先查文档与本人私聊'
    return '本地有稿，先查文档与本人私聊'


def front_state(front, index, day):
    if not dated(front, day):
        return '前端原稿缺失或错日'
    sections = re.split(r'^## ', front, flags=re.M)[1:]
    if len(sections) < 4 or not all(useful(s.partition('\n')[2]) for s in sections):
        return '核查前端原稿'
    if not all(any(key in s.partition('\n')[0] for s in sections)
               for key in ('模型', '获奖', '不收')):
        return '核查前端原稿'
    if day in index:
        return '前端原稿与索引有记录'
    if '无新增' in front or '无合格新增' in front:
        return '前端核对无新增范围'
    return '核对前端索引'


def check(reports, front, rank, log, day=None, index=''):
    day = day or datetime.now(TZ).date().isoformat()
    parts = re.split(r'^### ', rank.partition('## 观察')[2], flags=re.M)[1:]
    observed = dated(rank, day) and all(
        any(k in part.partition('\n')[0] and useful(part.partition('\n')[2]) for part in parts)
        for k in ('口径', '教育母婴', 'AI科技', '今日小结'))
    collection = '日志匹配' if log and dated(rank, day) else '采集待核'
    return (news_state(reports, day), front_state(front, index, day),
            collection + ('，有观察' if observed else '，核查涨粉观察'))


def inspect_day(day, home, base):
    data = base / day
    # Optional state/delivery.local.json, e.g. {"front_dir":"Documents/frontend"}.
    # Paths are relative to the user's home directory unless absolute.
    settings = json.loads(read(HERE / 'state/delivery.local.json') or '{}')
    folder = home / settings.get('front_dir', 'Documents/frontend')
    root = home / 'Documents/涨粉榜'
    rank = root / day / 'report.md'
    try:
        summary = json.loads(read(root / ('run-' + day + '.log')).splitlines()[-1])
        ok = summary.get('report') == str(rank) and rank.is_file()
    except (IndexError, ValueError, AttributeError):
        ok = False
    reports = [read(p) for p in data.glob('run-*/report.md')]
    status = check(reports, read(folder / 'daily' / (day + '.md')), read(rank),
                   ok, day, read(folder / 'INDEX.md'))
    # 观察和正文是否已同步、前端是否要补，分别判断。
    pending = [m for r in reports for m in re.findall(r'<!--\s*待补[：:]\s*([^\n]*?)\s*-->', r)]
    return (*status, '日报待补记录：' + ('、'.join(pending) or '未标注，核对各方向'))


if __name__ == '__main__':
    today = datetime.now(TZ).date().isoformat()
    print(today, *inspect_day(today, Path.home(), HERE / 'state/polymarket-watch-data'), sep=' | ')
