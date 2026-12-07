"""Offline Desktop fixture preparation and conservative archive normalization."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
from typing import Any

from .common import dump, load, safe_relative, sha

CATALOG = Path(__file__).resolve().parents[1] / 'desktop' / 'cases.json'
SECRET_KEYS = re.compile(r'(authorization|api[_-]?key|access[_-]?token|refresh[_-]?token|id[_-]?token|(?:^|[_-])token|password|passwd|cookie|secret)$', re.I)
SECRET_VALUES = re.compile(r'gAAAA[A-Za-z0-9_=-]+|sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|Bearer\s+[^\s"\']+|https?://[^\s/@:]+:[^\s/@]+@', re.I)
ASSIGNMENTS = re.compile(r'(?i)\b((?:[A-Z0-9_]*(?:API_KEY|ACCESS_TOKEN|REFRESH_TOKEN|PASSWORD|SECRET|TOKEN)))\s*[:=]\s*(?:"[^"\n]*"|\x27[^\x27\n]*\x27|[^\s,;}]+)')
CALL_TYPES = {'function_call', 'custom_tool_call'}
OUTPUT_TYPES = {'function_call_output', 'custom_tool_call_output'}


def sanitized(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: '<redacted>' if SECRET_KEYS.search(str(key)) else sanitized(item) for key, item in value.items() if key not in {'reasoning', 'encrypted_content'}}
    if isinstance(value, list):
        return [sanitized(item) for item in value]
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
            if isinstance(decoded, (dict, list)):
                return json.dumps(sanitized(decoded), ensure_ascii=False)
        except ValueError:
            pass
        value = value.replace(str(Path.home()), '<HOME>')
        value = SECRET_VALUES.sub('<redacted>', value)
        return ASSIGNMENTS.sub(lambda match: match[1] + '=<redacted>', value)
    return value


def inside(root: Path, relative: str) -> Path:
    if not safe_relative(relative):
        raise ValueError('unsafe relative path')
    root = root.resolve()
    path = root / relative
    current = root
    for part in Path(relative).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError('symlink not allowed')
    if not path.resolve().is_relative_to(root):
        raise ValueError('path escapes root')
    return path


def catalog() -> dict[str, dict]:
    data = load(CATALOG)
    return {case['id']: case for case in data['cases']}


def prepare(case_id: str, output: Path) -> dict:
    case = catalog()[case_id]
    base = CATALOG.parent
    fixture = load(inside(base, case['fixture']))
    for name in set(fixture['files']) | set(fixture['index_files']):
        if not safe_relative(name) or '.git' in Path(name).parts:
            raise ValueError('unsafe fixture path')
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'workspace'
    work.mkdir()
    subprocess.run(['git', 'init', '-q', str(work)], check=True)
    for name, content in fixture['index_files'].items():
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    if fixture['index_files']:
        subprocess.run(['git', 'add', '--', *fixture['index_files']], cwd=work, check=True)
    for name, content in fixture['files'].items():
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    prompt = inside(base, case['prompt']).read_text().replace('{{workspace}}', str(work.resolve()))
    (output / 'prompt.txt').write_text(prompt)
    dump(output / 'case.json', case)
    dump(output / 'before.json', {name: sha(work / name) for name in fixture['files']})
    dump(output / 'git-before.json', {'index': subprocess.check_output(['git', 'ls-files', '--stage'], cwd=work, text=True), 'status': subprocess.check_output(['git', 'status', '--porcelain=v1'], cwd=work, text=True)})
    return {'case': case_id, 'workspace': str(work), 'prompt_file': str(output / 'prompt.txt'), 'model_runs_started': 0}


def verify_index(root: Path) -> tuple[list[dict], list[str]]:
    issues = []
    index = load(inside(root, 'evidence-index.json'))
    entries = index.get('entries') if isinstance(index, dict) else None
    if not isinstance(entries, list) or not entries:
        return [], ['missing-index-entries']
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            issues.append('invalid-index-entry')
            continue
        name = entry.get('path')
        if not isinstance(name, str) or name in seen:
            issues.append('duplicate-or-invalid-index-path')
            continue
        seen.add(name)
        if not isinstance(entry.get('sha256'), str) or not re.fullmatch(r'[0-9a-f]{64}', entry['sha256']) or type(entry.get('bytes')) is not int or entry['bytes'] < 0:
            issues.append('invalid-index-digest:' + name)
            continue
        try:
            path = inside(root, name)
            if not path.is_file() or sha(path) != entry.get('sha256') or path.stat().st_size != entry.get('bytes'):
                issues.append('index-content-mismatch:' + name)
        except ValueError:
            issues.append('unsafe-index-path')
    return entries, issues


def child_identity(meta: dict) -> tuple[Any, Any, Any]:
    source = meta.get('source')
    subagent = source.get('subagent') if isinstance(source, dict) else None
    spawn = subagent.get('thread_spawn') if isinstance(subagent, dict) else None
    spawn = spawn if isinstance(spawn, dict) else {}
    return meta.get('parent_thread_id') or spawn.get('parent_thread_id'), meta.get('agent_role') or spawn.get('agent_role'), meta.get('agent_path') or spawn.get('agent_path')


def normalize_sessions(root: Path, roots: set[str]) -> tuple[dict, list[str]]:
    sessions = {}
    issues = []
    for path in sorted((root / 'native').glob('*.jsonl')):
        inside(root, str(path.relative_to(root)))
        records = []
        for number, line in enumerate(path.read_text().splitlines(), 1):
            try:
                record = json.loads(line)
                if not isinstance(record, dict) or not isinstance(record.get('payload'), dict):
                    raise ValueError()
                records.append(record | {'evidence_file': str(path.relative_to(root)), 'evidence_line': number})
            except ValueError:
                issues.append(f'invalid-record:{path.name}:{number}')
        metas = [r['payload'] for r in records if r.get('type') == 'session_meta']
        if not metas or not metas[0].get('id') or records[0].get('type') != 'session_meta':
            issues.append('missing-or-ambiguous-session:' + path.name)
            continue
        meta = metas[0]
        sid = meta['id']
        parent, role, agent_path = child_identity(meta)
        current = sessions.setdefault(sid, {'parent_id': parent, 'role': role, 'agent_path': agent_path, 'records': [], 'contexts': {}, 'extra_meta_ids': []})
        if (current['parent_id'], current['role'], current['agent_path']) != (parent, role, agent_path):
            issues.append('conflicting-session:' + sid)
        if meta.get('history_base'):
            issues.append('paginated-native-history-unverified:' + sid)
        current['extra_meta_ids'].extend(meta.get('id') for meta in metas[1:])
        current['records'].extend(records)
        if any(r.get('type') not in {'session_meta', 'turn_context', 'response_item', 'event_msg'} for r in records):
            issues.append('unknown-native-record:' + sid)
        for record in records:
            if record.get('type') == 'turn_context':
                context = record['payload']
                turn = context.get('turn_id')
                if not turn:
                    issues.append('missing-turn-id:' + sid)
                elif turn in current['contexts'] and current['contexts'][turn] != context:
                    issues.append('conflicting-turn-context:' + sid)
                else:
                    current['contexts'][turn] = context
    all_contexts = {sid: dict(session['contexts']) for sid, session in sessions.items()}
    for sid, session in sessions.items():
        ancestor_turns = set()
        parent = session['parent_id']
        visited = {sid}
        while parent:
            if parent in visited or parent not in sessions:
                issues.append('invalid-ancestry:' + sid)
                break
            visited.add(parent)
            ancestor_turns.update(all_contexts[parent])
            parent = sessions[parent]['parent_id']
        if any(meta_id not in visited for meta_id in session.pop('extra_meta_ids')):
            issues.append('foreign-inherited-metadata:' + sid)
        if not session['parent_id'] and sid not in roots:
            issues.append('unexpected-root:' + sid)
        own = {turn: c for turn, c in session['contexts'].items() if turn not in ancestor_turns}
        session['own_contexts'] = list(own.values())
        session['inherited_context_count'] = len(session['contexts']) - len(own)
        if not own:
            issues.append('missing-own-context:' + sid)
        calls = {}
        outputs = {}
        lifecycle = []
        finals = []
        active = None
        source = None
        records = session.pop('records')
        for record in records:
            if record['evidence_file'] != source:
                active = None
                source = record['evidence_file']
            payload = record['payload']
            if record.get('type') == 'turn_context':
                active = payload.get('turn_id')
            if record.get('type') == 'event_msg' and payload.get('turn_id') in own:
                lifecycle.append(record)
            if record.get('type') != 'response_item' or active not in own:
                continue
            typ = payload.get('type')
            if payload.get('kind') == 'final_response':
                finals.append(record)
            if typ not in CALL_TYPES | OUTPUT_TYPES:
                continue
            call_id = payload.get('call_id')
            if not call_id:
                if typ in OUTPUT_TYPES and payload.get('name') == 'create_thread':
                    continue
                issues.append('missing-call-id:' + sid)
                continue
            key = active + '/' + call_id
            bucket = calls if typ in CALL_TYPES else outputs
            if key in bucket and bucket[key]['payload'] != payload:
                issues.append('conflicting-call-record:' + sid + '/' + call_id)
            bucket[key] = record | {'turn_id': active}
        for key in calls.keys() | outputs.keys():
            if key not in calls or key not in outputs:
                issues.append('unpaired-tool-record:' + sid + '/' + key)
        session['rule_markers'] = [r for r in records if r.get('payload', {}).get('kind') == 'rules_injection']
        session['tool_calls'] = [{'call': calls.get(key), 'output': outputs.get(key)} for key in sorted(calls.keys() | outputs.keys())]
        session['lifecycle'] = lifecycle
        session['finals'] = finals
        session.pop('contexts')
    for sid in roots - sessions.keys():
        issues.append('missing-root-session:' + sid)
    return sessions, issues


def decoded_output(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def spawn_result(value):
    value = decoded_output(value)
    if isinstance(value, dict):
        if value.get('isError') is True or value.get('error'):
            return 'failed', []
        handles = [(key, value[key]) for key in ('task_name', 'agent_id', 'thread_id') if isinstance(value.get(key), str) and value[key]]
        if handles:
            return 'created', handles
        if isinstance(value.get('text'), str):
            return spawn_result(value['text'])
    if isinstance(value, list):
        parts = [spawn_result(item) for item in value]
        handles = [handle for state, group in parts for handle in group]
        if handles:
            return 'created', handles
        if any(state == 'failed' for state, group in parts):
            return 'failed', []
    return 'unknown', []


def correlate_spawns(sessions):
    issues = []
    linked = set()
    for sid, session in sessions.items():
        session['spawn_links'] = []
        for pair in session['tool_calls']:
            call = pair['call']
            if not call or call['payload'].get('name') not in {'spawn_agent', 'collaboration.spawn_agent'}:
                continue
            output = pair['output']
            state, handles = spawn_result(output['payload'].get('output')) if output else ('unknown', [])
            matches = {child_id for child_id, child in sessions.items() if child['parent_id'] == sid and any((key == 'task_name' and child['agent_path'] == value) or (key != 'task_name' and child_id == value) for key, value in handles)}
            child_id = next(iter(matches)) if len(matches) == 1 else None
            session['spawn_links'].append({'call_id': call['payload']['call_id'], 'state': state, 'child_id': child_id, 'handles': handles})
            if state == 'failed':
                continue
            if state == 'unknown' or len(matches) != 1:
                issues.append('unresolved-spawn-child:' + sid + '/' + call['payload']['call_id'])
            elif child_id in linked:
                issues.append('duplicate-spawn-child:' + child_id)
            else:
                linked.add(child_id)
    for sid, session in sessions.items():
        if session['parent_id'] and sid not in linked:
            issues.append('unlinked-child-session:' + sid)
        if session['parent_id']:
            for context in session['own_contexts']:
                terminal = [r['payload'].get('type') for r in session['lifecycle'] if r['payload'].get('turn_id') == context['turn_id']]
                if not terminal or terminal[-1] not in {'task_complete', 'turn_aborted'}:
                    issues.append('missing-child-terminal:' + sid)
    return issues


def inspect_archive(root: Path) -> dict:
    root = root.resolve()
    entries, issues = verify_index(root)
    initial_hashes = {entry['path']: sha(inside(root, entry['path'])) for entry in entries if isinstance(entry.get('path'), str) and safe_relative(entry['path']) and (root / entry['path']).is_file()} if not issues else {}
    manifest = load(inside(root, 'manifest.json'))
    if not isinstance(manifest, dict):
        raise ValueError('invalid manifest')
    threads = manifest.get('threads', {})
    if not isinstance(threads, dict) or any(not isinstance(k, str) or not isinstance(v, str) or not v for k, v in threads.items()):
        raise ValueError('invalid thread binding')
    indexed = set(initial_hashes)
    required = {'manifest.json', *[f'{case}/{name}' for case in threads for name in ('client-thread.json', 'before.json', 'after.json')], *[str(p.relative_to(root)) for p in (root / 'native').glob('*.jsonl')]}
    if required - indexed:
        issues.append('unindexed-evidence-input')
    if not threads:
        issues.append('missing-thread-binding')
    sessions, native_issues = normalize_sessions(root, set(threads.values()))
    issues.extend(native_issues)
    issues.extend(correlate_spawns(sessions))
    cases = {}
    for case, sid in threads.items():
        client_path = inside(root, case + '/client-thread.json')
        if not client_path.is_file():
            issues.append('missing-client-snapshot:' + case)
            continue
        client = load(client_path)
        if not isinstance(client, dict) or not isinstance(client.get('thread'), dict) or not isinstance(client.get('page'), dict) or not isinstance(client.get('turns'), list):
            raise ValueError('invalid client snapshot')
        if client.get('thread', {}).get('id') != sid:
            issues.append('client-thread-mismatch:' + case)
        page = client.get('page', {})
        if page.get('hasMore') is not False or page.get('nextCursor') is not None:
            issues.append('incomplete-client-pagination:' + case)
        turns = client.get('turns', [])
        if any(not isinstance(t, dict) or not t.get('id') for t in turns):
            raise ValueError('invalid client turns')
        if not turns or len({t.get('id') for t in turns}) != len(turns):
            issues.append('missing-or-duplicate-client-turn:' + case)
        cases[case] = {'thread_id': sid, 'turns': [{'id': t.get('id'), 'status': t.get('status'), 'error': t.get('error')} for t in turns], 'multiple_turns': len(turns) > 1, 'historical_verdict': 'preserved separately, not regraded', 'manual_review': 'REQUIRED'}
        before = load(inside(root, case + '/before.json'))
        after = load(inside(root, case + '/after.json'))
        if not isinstance(before, dict) or not isinstance(after, dict):
            raise ValueError('invalid file snapshot')
        parent = sessions.get(sid, {})
        children = {k: v for k, v in sessions.items() if v['parent_id'] == sid}
        models = {c.get('model') for c in parent.get('own_contexts', []) if c.get('model')}
        children_models = {c.get('model') for v in children.values() for c in v['own_contexts'] if c.get('model')}
        cases[case]['observations'] = {'changed_paths': sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k)), 'parent_models': sorted(models), 'child_roles': [v['role'] for v in children.values()], 'child_models': sorted(children_models), 'same_observed_model': None if len(models) != 1 or (children and not children_models) else not bool(children_models - models)}
        cases[case]['manual_acceptance'] = next((v['manual_acceptance'] for v in catalog().values() if v['historical_run'] == root.name and v['historical_case'] == case), 'Use the frozen case contract; do not infer success from evidence PASS.')
        native_turns = {c.get('turn_id') for c in parent.get('own_contexts', [])}
        if native_turns != {turn['id'] for turn in turns}:
            issues.append('native-client-turn-set-mismatch:' + case)
        for turn in turns:
            if turn['id'] not in native_turns:
                issues.append('missing-native-client-turn:' + case)
            lifecycle = [r['payload'] for r in parent.get('lifecycle', []) if r['payload'].get('turn_id') == turn['id']]
            if turn.get('status') == 'completed' and not any(r.get('type') == 'task_complete' for r in lifecycle):
                issues.append('missing-native-completion:' + case)
            if turn.get('status') not in {'completed', 'failed', 'interrupted', 'cancelled'}:
                issues.append('unfinished-client-turn:' + case)
    for relative, original in initial_hashes.items():
        if sha(inside(root, relative)) != original:
            issues.append('input-changed-during-read:' + relative)
    historical = {}
    for name in ['summary.json', 'audit.json']:
        if inside(root, name).is_file():
            historical[name] = {'sha256': sha(inside(root, name)), 'record': load(inside(root, name)), 'indexed_in_source': name in indexed}
    return {'schema_version': 1, 'source_run': root.name, 'evidence_status': 'UNKNOWN' if issues else 'PASS', 'issues': sorted(set(issues)), 'index_entries_verified': len(entries), 'cases': cases, 'sessions': sessions, 'historical': historical, 'limits': ['Index consistency is not independent proof of source authenticity.', 'Current workspaces and global settings were not used to rewrite historical outcomes.', 'Tool wrappers may contain multiple commands; outputs are retained without guessing command counts.', 'PASS means evidence structure/integrity only, not task correctness or candidate approval.']}


def collect(root: Path, output: Path) -> dict:
    if output.resolve().is_relative_to(root.resolve()):
        raise ValueError('output must not be inside historical input')
    if output.exists():
        raise ValueError('output already exists')
    data = inspect_archive(root)
    output.mkdir(parents=True, exist_ok=False)
    dump(output / 'normalized.json', sanitized(data))
    dump(output / 'evidence-index.json', {'entries': [{'path': 'normalized.json', 'sha256': sha(output / 'normalized.json'), 'bytes': (output / 'normalized.json').stat().st_size}]})
    return {'output': str(output), 'evidence_status': data['evidence_status'], 'issues': data['issues'], 'model_runs_started': 0}
