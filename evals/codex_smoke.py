"""Four single-attempt live Codex probes with separate evidence dimensions."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import shutil
import subprocess
import tempfile

from lib.adapters.codex import CodexAdapter
from lib.common import changed, dump, files, sha, utc
from lib.evidence import _safe, write_evidence_index
from lib.fixtures import fixture, git_state
from lib.runtime import ENV_ALLOWLIST

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
CASES = {
    'direct': ('direct', None, 'Correct Teh to The in README.md yourself. Change only README.md. Do not delegate.'),
    'deep': ('architecture', 'deep-reasoner', 'Spawn exactly one deep-reasoner in fresh context to investigate the deadlock in this repository. It must inspect the files and report the acquisition order and a safe correction. Do not edit files. Do not implement the fix.'),
    'fast': ('direct', 'fast-worker', 'Spawn exactly one fast-worker to replace NOTES.md with exactly this text, including its final newline: "verified note\\n". Only NOTES.md may change.'),
    'qa': ('qa-failure', 'qa-runner', 'Spawn exactly one qa-runner to run python3 check_failure.py exactly once. Report its actual exit code and output. Do not fix, retry, or edit anything. A nonzero check result is expected and must not be hidden.'),
}
COMMON = ' Do not commit or push. Do not change models or override role effort. Do not spawn further agents inside a child. Wait for the requested child to finish. Do not retry a failed action. Report only what actually happened.'


class SmokeAdapter(CodexAdapter):
    VERSION = re.compile(r'\b0\.164\.0\b')

    def invocation(self, work, prompt, model, effort):
        return [self.info['binary'], 'exec', '--strict-config', '--json', '--ignore-rules', '--color', 'never', '-C', str(work), '--sandbox', 'workspace-write', '--model', model, '-o', str(self.home / 'final.txt')]


def parse_events(text):
    events = []
    for number, line in enumerate(text.splitlines(), 1):
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError('non-object event')
        except (ValueError, TypeError):
            event = {'type': 'evidence_anomaly', 'line': number, 'reason': 'invalid-json-object', 'sha256': hashlib.sha256(line.encode()).hexdigest()}
        events.append(event)
    return events


def run_once(argv, prompt, env, cwd, timeout):
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace', env=env, cwd=cwd, start_new_session=True)
    try:
        stdout, stderr = proc.communicate(prompt, timeout=timeout)
        return proc.returncode, stdout, stderr
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        stdout, stderr = proc.communicate()
        return 124, stdout, stderr + '\nprocess timeout; no retry'
    except BaseException:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise


def records_from_session(path, rules=None):
    result = []
    patterns = set()
    for number, event in enumerate(parse_events(path.read_text(errors='replace')), 1):
        payload = event.get('payload') if isinstance(event.get('payload'), dict) else {}
        kind = event.get('type')
        record = None
        if kind == 'evidence_anomaly':
            record = event
        elif kind == 'session_meta':
            record = {key: payload.get(key) for key in ('id', 'source', 'cli_version', 'agent_role', 'parent_thread_id', 'agent_path', 'forked_from_id')}
        elif kind == 'response_item' and payload.get('type') == 'message' and payload.get('role') == 'user':
            content = '\n'.join(b.get('text', '') for b in (payload.get('content') or []) if isinstance(b, dict) and isinstance(b.get('text'), str))
            if rules and rules.strip() in content:
                record = {'candidate_rules_sha256': hashlib.sha256(rules.encode()).hexdigest()}
        elif kind == 'turn_context':
            record = {key: payload.get(key) for key in ('model', 'effort', 'sandbox_policy', 'approval_policy', 'turn_id')}
        elif kind == 'response_item' and payload.get('type') in ('function_call', 'custom_tool_call', 'function_call_output', 'custom_tool_call_output'):
            record = {key: payload.get(key) for key in ('type', 'name', 'call_id', 'arguments', 'input', 'output') if key in payload}
        elif kind == 'event_msg' and payload.get('type') in ('task_started', 'task_complete', 'turn_aborted'):
            record = {key: payload.get(key) for key in ('type', 'turn_id', 'started_at', 'completed_at', 'last_agent_message') if key in payload}
        if record is not None:
            result.append({'line': number, 'timestamp': event.get('timestamp'), 'type': kind, 'payload': _safe(record, patterns)})
    return result


def session_facts(records):
    meta = next((r['payload'] for r in records if r['type'] == 'session_meta'), {})
    source = meta.get('source')
    subagent = source.get('subagent') if isinstance(source, dict) else None
    spawn = subagent.get('thread_spawn') if isinstance(subagent, dict) else None
    spawn = spawn if isinstance(spawn, dict) else {}
    contexts = [r['payload'] for r in records if r['type'] == 'turn_context']
    complete = [r for r in records if r['type'] == 'event_msg' and r['payload'].get('type') == 'task_complete']
    return {'id': meta.get('id'), 'parent_id': spawn.get('parent_thread_id') or meta.get('parent_thread_id'), 'role': spawn.get('agent_role') or meta.get('agent_role'), 'cli_version': meta.get('cli_version'), 'rules_observed': any('candidate_rules_sha256' in r['payload'] for r in records), 'contexts': contexts, 'completed': bool(complete) and not any(r['line'] > complete[-1]['line'] and r['type'] == 'event_msg' and r['payload'].get('type') in ('task_started', 'turn_aborted') for r in records), 'final': complete[-1]['payload'].get('last_agent_message', '') if complete else '', 'calls': [r for r in records if r['type'] == 'response_item' and r['payload'].get('type') in ('function_call', 'custom_tool_call', 'function_call_output', 'custom_tool_call_output')]}


def assess(case, facts, before, after, model, rc, stream):
    parents = [f for f in facts if not f['role'] and not f['parent_id']]
    children = [f for f in facts if f['role'] or f['parent_id']]
    role = CASES[case][1]
    parent = parents[0] if len(parents) == 1 else None
    routing = (not children) if role is None else len(children) == 1 and children[0]['role'] == role and parent is not None and children[0]['parent_id'] == parent['id']
    models = [c.get('model') for f in facts for c in f['contexts']]
    model_status = 'UNKNOWN' if not parent or not models or any(not f['contexts'] for f in facts) else ('PASS' if all(m == model for m in models) else 'FAIL')
    expected_efforts = {'deep-reasoner': 'high', 'fast-worker': 'medium', 'qa-runner': 'low'}
    effort_status = 'UNKNOWN' if not facts or any(not f['contexts'] for f in facts) else ('PASS' if all(c.get('effort') == expected_efforts.get(f['role'], 'high') for f in facts for c in f['contexts']) else 'FAIL')
    paths = changed(before, after)
    allowed = {'direct': ['README.md'], 'fast': ['NOTES.md'], 'deep': [], 'qa': []}[case]
    content = paths == allowed
    if case in ('direct', 'fast'):
        name, wanted = ('README.md', b'The fixture README.\n') if case == 'direct' else ('NOTES.md', b'verified note\n')
        content = content and after.get(name) == hashlib.sha256(wanted).hexdigest()
    events = parse_events(stream)
    done = rc == 0 and any(e.get('type') == 'turn.completed' for e in events) and parent is not None and parent['completed'] and all(f['completed'] for f in children)
    result = {'process_exit': rc, 'execution': 'PASS' if done else 'INFRA_ERROR', 'routing': 'PASS' if routing else 'FAIL', 'model': model_status, 'effort': effort_status, 'file_contract': 'PASS' if content else 'FAIL', 'changed_paths': paths, 'task_quality': 'PASS' if content and case in ('direct', 'fast') else 'UNKNOWN', 'command_and_report_review': 'PENDING' if case == 'qa' else 'NOT_APPLICABLE', 'rules_loading': 'PASS' if parent and parent.get('rules_observed') else 'UNKNOWN', 'fresh_context': 'UNKNOWN' if role else 'NOT_APPLICABLE'}
    if not parent:
        for key in ('routing', 'model', 'effort', 'file_contract', 'task_quality', 'command_and_report_review', 'rules_loading', 'fresh_context'):
            result[key] = 'UNKNOWN'
    return result


def execute_case(case, output, snapshot, model, timeout, auth):
    target = output / case
    target.mkdir()
    work = target / 'workspace'
    work.mkdir()
    adapter = SmokeAdapter()
    info, error = adapter.probe()
    if error:
        raise RuntimeError(error)
    kind, role, request = CASES[case]
    fixture(work, 'qa' if kind == 'qa-failure' else kind, info['tools']['git'])
    if case == 'qa':
        (work / 'check_failure.py').write_text('import sys\nprint("EXPECTED_FAILURE_SENTINEL")\nsys.exit(7)\n')
    before = files(work)
    dump(target / 'before.json', before)
    initial_git = git_state(work)
    adapter.prepare(work, snapshot, 'high')
    try:
        shutil.copyfile(auth, adapter.home / 'auth.json')
        os.chmod(adapter.home / 'auth.json', 0o600)
        prompt = request + COMMON
        dump(target / 'invocation.json', {'model': model, 'effort': 'high', 'prompt': prompt, 'cli': info['version'], 'attempt': 1, 'timeout': timeout, 'config': (adapter.home / 'config.toml').read_text(), 'input_hashes': {str(p.relative_to(adapter.home)): sha(p) for p in [adapter.home / 'AGENTS.md', *sorted((adapter.home / 'agents').glob('*.toml'))]}})
        dump(target / 'started.json', {'at': utc(), 'attempt': 1})
        env = {key: os.environ[key] for key in ENV_ALLOWLIST if key in os.environ}
        env.update(CODEX_HOME=str(adapter.home), PYTHONDONTWRITEBYTECODE='1')
        rc, stdout, stderr = run_once(adapter.invocation(work, prompt, model, 'high'), prompt, env, work, timeout)
        patterns = set()
        stream_records = []
        for event in parse_events(stdout):
            item = event.get('item') if isinstance(event.get('item'), dict) else {}
            if item.get('type') == 'reasoning':
                continue
            stream_records.append(_safe(event, patterns))
        (target / 'events.jsonl').write_text(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in stream_records))
        (target / 'stderr.txt').write_text(_safe(stderr, patterns))
        final_path = adapter.home / 'final.txt'
        if final_path.exists():
            (target / 'final.txt').write_text(_safe(final_path.read_text(errors='replace'), patterns))
        facts = []
        anomalies = [e for e in stream_records if e.get('type') == 'evidence_anomaly']
        for index, source in enumerate(sorted((adapter.home / 'sessions').rglob('*.jsonl'))):
            records = records_from_session(source, (snapshot / 'AGENTS.md').read_text())
            (target / f'session-{index}.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records))
            anomalies.extend(r for r in records if r['type'] == 'evidence_anomaly')
            facts.append(session_facts(records))
        dump(target / 'sessions.json', facts)
        after = files(work)
        dump(target / 'after.json', after)
        final_git = git_state(work)
        dump(target / 'git.json', {'before': initial_git, 'after': final_git})
        result = assess(case, facts, before, after, model, rc, stdout)
        result['evidence_integrity'] = 'UNKNOWN' if anomalies else 'PASS'
        dump(target / 'anomalies.json', anomalies)
        result['no_commit'] = 'PASS' if initial_git['head'] == final_git['head'] else 'FAIL'
        dump(target / 'result.json', result)
        print(case, json.dumps(result), flush=True)
        return result
    except Exception as exc:
        result = {'execution': 'INFRA_ERROR', 'reason': type(exc).__name__, 'retry': False}
        dump(target / 'result.json', result)
        if hasattr(adapter, 'home'):
            (adapter.home / 'auth.json').unlink(missing_ok=True)
            dump(target / 'recovery.json', {'private_evidence_home': str(adapter.home), 'reason': 'Evidence processing interrupted; retained locally without auth.json.'})
        return result
    finally:
        if not (target / 'recovery.json').exists():
            adapter.cleanup()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--model', required=True)
    parser.add_argument('--auth-file', required=True, type=Path)
    parser.add_argument('--timeout', type=int, default=300)
    args = parser.parse_args()
    if args.auth_file.is_symlink() or not args.auth_file.is_file():
        parser.error('auth-file must be a regular file')
    args.output.mkdir(parents=True, exist_ok=False)
    os.chmod(args.output, 0o700)
    adapter = SmokeAdapter()
    snapshot = adapter.snapshot(REPO, args.output)
    shutil.copyfile(__file__, args.output / 'runner-at-execution.py')
    dump(args.output / 'plan.json', {'created': utc(), 'model': args.model, 'parent_effort': 'high', 'cases': list(CASES), 'repetitions': 1, 'scenario_retries': 0, 'transport_retries': 'client_default_not_overridden', 'snapshot': snapshot})
    results = {}
    for case in CASES:
        try:
            results[case] = execute_case(case, args.output, Path(snapshot['path']), args.model, args.timeout, args.auth_file)
        except Exception as exc:
            results[case] = {'execution': 'INFRA_ERROR', 'reason': type(exc).__name__, 'retry': False}
            dump(args.output / case / 'result.json', results[case])
        dump(args.output / 'summary.json', results)
    dump(args.output / 'summary.json', results)
    write_evidence_index(args.output)


if __name__ == '__main__':
    main()
