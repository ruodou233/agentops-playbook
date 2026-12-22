#!/usr/bin/env python3
"""Initialize optional four-part records for a complex artwork."""
import argparse
from pathlib import Path

FILES = (
    '01-DIRECTION.md',
    '02-EMOTION-TO-IMAGE.md',
    '03-ART-CODE-ROUTES.md',
    '04-PRODUCTION-DELIVERY.md',
)
TEMPLATE_DIR = Path(__file__).resolve().parents[1] / 'assets/templates/formal-dossier'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('target')
    target = Path(parser.parse_args().target).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        path = target / name
        if not path.exists():
            path.write_text((TEMPLATE_DIR / name).read_text(encoding='utf-8'), encoding='utf-8')
    print(f'Initialized optional artwork records at {target}')


if __name__ == '__main__':
    main()
