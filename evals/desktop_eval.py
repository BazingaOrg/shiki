"""Offline Desktop evaluation assets; never launches chats or model CLIs."""
import argparse
import json
from pathlib import Path

from lib.desktop import catalog, collect, inspect_archive, prepare, sanitized, verify_index


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list')
    prep = commands.add_parser('prepare')
    prep.add_argument('--case', required=True, choices=sorted(catalog()))
    prep.add_argument('--output', required=True, type=Path)
    export = commands.add_parser('collect')
    export.add_argument('--run', required=True, type=Path)
    export.add_argument('--output', required=True, type=Path)
    check = commands.add_parser('check')
    check.add_argument('--run', required=True, type=Path)
    verify = commands.add_parser('verify-index')
    verify.add_argument('--run', required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'list':
            result = {'cases': list(catalog()), 'model_runs_started': 0}
        elif args.command == 'prepare':
            result = prepare(args.case, args.output)
        elif args.command == 'collect':
            result = collect(args.run, args.output)
        elif args.command == 'verify-index':
            entries, issues = verify_index(args.run)
            result = {'entries': len(entries), 'evidence_status': 'UNKNOWN' if issues else 'PASS', 'issues': issues}
        else:
            data = inspect_archive(args.run)
            result = {key: data[key] for key in ('source_run', 'evidence_status', 'issues', 'cases', 'limits')}
        print(json.dumps(sanitized(result), ensure_ascii=False, indent=2))
        return int(result.get('evidence_status') == 'UNKNOWN')
    except (ValueError, OSError, KeyError) as exc:
        print(json.dumps({'evidence_status': 'UNKNOWN', 'error_type': type(exc).__name__, 'model_runs_started': 0}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
