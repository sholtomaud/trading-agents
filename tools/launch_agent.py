#!/usr/bin/env python3
"""Render deploy/com.trading-agents.plist, the launchd agent that runs `make up` at login.

    python3 tools/launch_agent.py --out ~/Library/LaunchAgents/com.trading-agents.plist

`make install-agent` runs this and loads the result with `launchctl bootstrap`. Standard
library only, so it runs with the Mac's own python3.
"""
import argparse, os, sys
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(ROOT, 'deploy', 'com.trading-agents.plist')


def render(template, repo, home, make='/usr/bin/make'):
    """Fill the template's @REPO@, @MAKE@ and @LOGS@ placeholders with XML-escaped absolute paths."""
    for name, value in (('repo', repo), ('home', home), ('make', make)):
        if not os.path.isabs(value):
            raise ValueError(f'{name} must be an absolute path, got {value!r}')
    values = {'@REPO@': repo, '@MAKE@': make, '@LOGS@': os.path.join(home, 'Library', 'Logs', 'trading-agents')}
    for key, value in values.items():
        template = template.replace(key, escape(value))
    return template


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--repo', default=ROOT, help='the checkout to run `make up` in (default: this one)')
    ap.add_argument('--home', default=os.path.expanduser('~'))
    ap.add_argument('--make', default='/usr/bin/make')
    ap.add_argument('--out', required=True, help='where to write the plist')
    a = ap.parse_args(argv)
    with open(TEMPLATE, encoding='utf-8') as f:
        text = render(f.read(), a.repo, a.home, a.make)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write(text)
    print(a.out)


if __name__ == '__main__':
    sys.exit(main())
