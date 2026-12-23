"""只读已有产出。异常是复核线索，不能据此推断登录、重采或通知。"""
import json
from datetime import date, datetime, timedelta, timezone

from check_delivery import inspect_day

TZ = timezone(timedelta(hours=8))
INVALID = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError)


def history(day):
    for n in range(1, 8):
        yield (date.fromisoformat(day) - timedelta(days=n)).isoformat()


def ranking(path, day):
    data = json.loads(path.read_text())
    if data['date'] != day or not data['platforms']:
        raise ValueError('榜期或内容缺失')
    stats, boards = {}, set()
    for board in data['platforms']:
        entries = board.get('entries') or []
        name = board['name']
        boards.add((name, board.get('focus') or '', board.get('category') or '主榜'))
        counts = stats.setdefault(name, [0, 0, 0, 0])
        counts[0] += int(not entries or board.get('status') != 'ok'
                         or board.get('ranking_valid') is False or board.get('quality') == 'failed')
        counts[1] += len(entries)
        counts[2] += sum(bool(e.get('works')) for e in entries)
        counts[3] += int(bool(board.get('issues') or board.get('quality') in ('partial', 'ranking_only')
                              or any(e.get('error') for e in entries)))
    return stats, set(data.get('opts', {}).get('platforms', [])) - stats.keys(), boards


def rank_checks(root, day):
    current, missing, boards = ranking(root / day / 'data.json', day)
    prior, known = {}, set()
    for previous in history(day):
        try:
            stats, _, seen = ranking(root / previous / 'data.json', previous)
        except INVALID:
            continue
        if not prior:
            prior, baseline = stats, previous
        known.update(seen)
    notes = ['缺榜 ' + name for name in sorted(missing)]
    if not known:
        notes.append('缺近七日分榜基线')
    for key in sorted(known - boards):
        if key[0] not in missing:
            notes.append('近七日曾有、当期未见 ' + '/'.join(filter(None, key)))
    for name, (failed, total, works, issues) in current.items():
        old = prior.get(name)
        drop = old and (total < old[1] or works * old[1] < old[2] * total)
        if failed or issues or works < total or drop:
            note = f'{name} 有作品条目 {works}/{total}' if total else name
            if failed:
                note += f' 失败或空榜 {failed}'
            if issues:
                note += f' 含问题榜 {issues}'
            if old:
                note += f'（{baseline} {old[2]}/{old[1]}）'
            notes.append(note)
    return '涨粉各分榜合计（可重复，补查前） ' + ('、'.join(notes) or '未见异常')


def read_sources(path, day):
    data = json.loads(path.read_text())
    stamp = data.get('date') or data.get('observed_at')
    if not stamp:
        stamp = datetime.fromisoformat(data['generated_at'].replace('Z', '+00:00'))
        if stamp.tzinfo:
            stamp = stamp.astimezone(TZ)
        stamp = stamp.date().isoformat()
    sources = data['sources']
    if stamp != day or not sources:
        raise ValueError('日期或来源缺失')
    if isinstance(sources, list):
        sources = {row['name']: row for row in sources}
    if not isinstance(sources, dict):
        raise ValueError('来源格式错误')
    return data, sources


def source_checks(folder, day):
    for file in ('scan-meta.json', 'buzz-meta.json', 'mod-meta.json', 'appstore-changes.json'):
        paths = sorted(folder.glob('run-*/' + file))
        if not paths:
            yield file + ' 缺采集记录'
            continue
        path = paths[-1]
        try:
            data, sources = read_sources(path, day)
            known = set()
            for previous in history(day):
                earlier = sorted((folder.parent / previous).glob('run-*/' + file))
                if earlier:
                    try:
                        known.update(read_sources(earlier[-1], previous)[1])
                    except INVALID:
                        continue
            if not known:
                yield file + ' 缺近七日来源基线'
            elif known - sources.keys():
                absent = sorted(known - sources.keys())
                yield file + f' 近七日曾有、当期未见 {len(absent)} ' + ','.join(absent[:8])
            bad = []
            for key, row in sources.items():
                if isinstance(row, str):
                    ok = row == 'ok'
                else:
                    ok = (row.get('success', row.get('ok')) is True
                          and row.get('count', row.get('item_count', 1)) > 0
                          and row.get('games_succeeded', 0) >= row.get('games_queried', 0))
                if not ok:
                    bad.append(key)
            if bad or data.get('status') in ('partial', 'failed'):
                yield (f'{path.parent.name}/{file} 异常源 {len(bad)}/{len(sources)} ' + ','.join(bad[:8])
                       + (' 覆盖不全' if data.get('status') in ('partial', 'failed') else ''))
        except INVALID:
            yield file + ' 数据或日期待核'


def inspect_outputs(day, home, base):
    results = []
    try:
        results.append('交付预检 ' + '｜'.join(inspect_day(day, home, base))[:350])
    except INVALID:
        results.append('交付预检不可用')
    try:
        results.append(rank_checks(home / 'Documents/涨粉榜', day))
    except INVALID:
        results.append('涨粉 data.json 缺失、格式异常或日期不符')
    results.extend(source_checks(base / day, day))
    return results
