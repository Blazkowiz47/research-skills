#!/usr/bin/env python3
"""Check a selected runtime or look up evidence of reusable implementations."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys

# Isolated mode omits the script directory. Never import from the caller's project.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from discovery_kb import Registry, Invalid, require  # noqa: E402
from runtime_info import inspect_runtime  # noqa: E402
from components import search  # noqa: E402


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode', required=True)
    runtime = commands.add_parser('runtime', help='inspect one project and its existing environment')
    runtime.add_argument('--project', type=Path, default=Path.cwd())
    runtime.add_argument('--tool', action='append', default=[], help='additional tool name on PATH')
    runtime.add_argument('--input', action='append', default=[], help='required project-relative file')
    runtime.add_argument('--expect', help='compare an earlier runtime fingerprint')
    find = commands.add_parser('find', help='locate component pointers in registered evidence')
    find.add_argument('query', help='short component name or keywords')
    find.add_argument('--from-project', help='limit to a registered source slug')
    find.add_argument('--limit', type=int, choices=range(1, 11), default=4)
    find.add_argument('--include-notes', action='store_true', help='also search notes on a catalog hit')
    for p in (runtime, find):
        p.add_argument('--json', action='store_true')
    return parser.parse_args(argv)


def human(r):
    lines = []
    if r['mode'] == 'runtime':
        lines.append(f"{r['node'] or 'unregistered'} · {r['project']} · {r['status']}")
        lines.append(f"Helper Python {r['host']['version']} · {r['host']['executable']}")
        if r['environment']:
            v = r['environment']
            lines.append(f"Project Python {v['version'] or 'unknown'} (metadata) · {v['executable']}")
        if r['pin'] or r['requires_python']:
            lines.append(f"Pin {r['pin'] or 'none'} · requires {r['requires_python'] or 'unspecified'}")
        if r['prefix']:
            lines.append(f"Project Python prefix {json.dumps(r['prefix'])} · {r['basis']}")
        if r['tools']:
            lines.append(' · '.join(f"{name}={path or 'unavailable'}" for name, path in r['tools'].items()))
        for name, path in r['inputs'].items():
            lines.append(f"{name} = {path or 'missing'}")
        lines.append(f"Checked {r['checked_at']} · {r['fingerprint']}")
    else:
        lines.append(f"{r['status']} · {r['node']} · {r['scope']}")
        for m in r['matches']:
            match = ' · partial' if m.get('match') == 'partial' else ''
            lines.append(f"{m['project']} · {m['name']} · {m['kind']} · {m['origin']} · {m['date'] or 'undated'}{match}")
            lines.append(f"  {m['evidence']}:{m['line']}")
            if m.get('registered_root'):
                lines.append(f"  Registered {m['source_node']} · {m['registered_root']} (unchecked)")
            if m.get('source'):
                lines.append(f"  Recorded source {m['source']} (unchecked)")
            if m.get('revision'):
                lines.append(f"  Recorded revision {m['revision']}")
            if m.get('assumptions'):
                lines.append(f"  {m['assumptions']}")
            if m.get('limits'):
                lines.append(f"  {m['limits']}")
            lines.append('  ' + m['availability'])
        lines.append(f"KB snapshot {r['sync_at'] or 'unknown'} · {r['files_read']} evidence files checked")
        if r['unavailable']:
            lines.append('Coverage gaps · ' + ', '.join(r['unavailable'][:8]))
    lines.extend(r['warnings'])
    return '\n'.join(lines)


def main(argv=None):
    args = parse(argv)
    result = dict(schema_version=1, mode=args.mode, warnings=[], node=None,
                  checked_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    try:
        try:
            kb = Registry(os.environ.get('KB_ROOT'), os.environ.get('KB_NODE_NAME'))
            result['node'] = kb.node
        except Invalid as exc:
            if args.mode == 'find':
                raise
            kb = None
            result['warnings'].append(f'Local inspection only. {exc}')
        if args.mode == 'runtime':
            require(len(args.tool) + len(args.input) <= 24, 'Select at most 24 tools and inputs')
            require(all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}', t) for t in args.tool),
                    'Supply executable names without paths or arguments')
            inspect_runtime(result, args, kb)
        else:
            search(result, args, kb)
        print(json.dumps(result, sort_keys=True) if args.json else human(result))
        return 1 if result['status'] in ('review', 'no_match') else 0
    except (Invalid, OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError) as exc:
        message = str(exc) if isinstance(exc, Invalid) else f'Cannot inspect selected metadata ({type(exc).__name__})'
        error = dict(schema_version=1, mode=args.mode, status='unavailable', error=message)
        print(json.dumps(error) if args.json else message, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
