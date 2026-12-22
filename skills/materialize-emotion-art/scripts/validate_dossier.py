#!/usr/bin/env python3
"""Check local resources cited by an artwork's Markdown records.

The script does not judge artistic quality, record length, or document layout.
"""
import argparse
import re
from urllib.parse import unquote
from pathlib import Path

IMAGE_LINK = re.compile(r'!\[[^]]*\]\(([^)]+)\)')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('target', help='Artwork directory containing any Markdown records')
    root = Path(parser.parse_args().target).expanduser().resolve()
    records = list(root.rglob('*.md'))
    if not records:
        print('No Markdown records; nothing to validate.')
        return
    errors = []
    checked = 0
    for record in records:
        for raw in IMAGE_LINK.findall(record.read_text(encoding='utf-8')):
            target = raw.strip()
            if target.startswith('<'):
                target = target.split('>', 1)[0][1:]
            else:
                target = re.split(r'\s+(?=[\"\'])', target, maxsplit=1)[0]
            target = unquote(target)
            if '://' in target or target.startswith('data:'):
                continue
            checked += 1
            asset = (record.parent / target).resolve()
            if not asset.is_file() or asset.stat().st_size == 0:
                errors.append(f'{record.relative_to(root)}: missing or empty image {target}')
    if errors:
        print('\n'.join(errors))
        raise SystemExit(1)
    print(f'Validated {checked} local image reference(s) across {len(records)} Markdown record(s).')


if __name__ == '__main__':
    main()
