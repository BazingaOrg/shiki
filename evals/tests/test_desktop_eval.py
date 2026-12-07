import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.desktop import catalog, collect, inspect_archive, normalize_sessions, prepare, sanitized, verify_index
from lib.common import dump, sha


class DesktopTests(unittest.TestCase):
    def write_native(self, root, name, rows):
        folder = root / 'native'
        folder.mkdir(exist_ok=True)
        (folder / name).write_text(''.join(json.dumps({'type': typ, 'payload': payload, 'source_line': n}) + '\n' for n, (typ, payload) in enumerate(rows, 1)))

    def archive(self, root):
        self.write_native(root, 'parent.jsonl', [
            ('session_meta', {'id': 'p'}),
            ('turn_context', {'turn_id': 'failed', 'model': 'model-a', 'effort': 'high'}),
            ('turn_context', {'turn_id': 't', 'model': 'model-a', 'effort': 'high'}),
            ('response_item', {'type': 'custom_tool_call', 'name': 'exec', 'call_id': 'c', 'input': 'wrapper'}),
            ('response_item', {'type': 'custom_tool_call_output', 'call_id': 'c', 'output': [{'exit_code': 0}, {'exit_code': 7}]}),
            ('event_msg', {'type': 'task_complete', 'turn_id': 't'}),
        ])
        dump(root / 'manifest.json', {'threads': {'case': 'p'}})
        (root / 'case').mkdir()
        dump(root / 'case/client-thread.json', {'thread': {'id': 'p'}, 'page': {'hasMore': False, 'nextCursor': None}, 'turns': [{'id': 'failed', 'status': 'failed'}, {'id': 't', 'status': 'completed'}]})
        dump(root / 'case/before.json', {'a': 'old'})
        dump(root / 'case/after.json', {'a': 'new'})
        dump(root / 'summary.json', {'scenario_status': 'PASS', 'candidate_verdict': 'REJECT'})
        self.index(root)

    def index(self, root):
        dump(root / 'evidence-index.json', {'entries': [{'path': str(p.relative_to(root)), 'sha256': sha(p), 'bytes': p.stat().st_size} for p in sorted(root.rglob('*')) if p.is_file() and p.name != 'evidence-index.json']})

    def test_changed_indexed_input_and_missing_completion(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.archive(root)
            path = root / 'native/parent.jsonl'
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            path.write_text(''.join(json.dumps(r) + '\n' for r in rows if r['type'] != 'event_msg'))
            self.assertTrue(any(i.startswith('index-content-mismatch') for i in inspect_archive(root)['issues']))
            self.index(root)
            self.assertIn('missing-native-completion:case', inspect_archive(root)['issues'])

    def test_foreign_inherited_metadata_is_unknown(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_native(root, 'p.jsonl', [('session_meta', {'id': 'p'}), ('session_meta', {'id': 'unrelated'}), ('turn_context', {'turn_id': 't', 'model': 'm'})])
            self.assertIn('foreign-inherited-metadata:p', normalize_sessions(root, {'p'})[1])

    def test_missing_failed_turn_cannot_be_hidden(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.archive(root)
            path = root / 'case/client-thread.json'
            data = json.loads(path.read_text())
            data['turns'] = [turn for turn in data['turns'] if turn['status'] == 'completed']
            dump(path, data)
            self.index(root)
            self.assertIn('native-client-turn-set-mismatch:case', inspect_archive(root)['issues'])

    def test_successful_spawn_requires_matching_child(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.archive(root)
            p = root / 'native/parent.jsonl'
            with p.open('a') as output:
                for payload in [
                    {'type': 'function_call', 'name': 'spawn_agent', 'call_id': 'spawn', 'arguments': {'agent_type': 'qa-runner'}},
                    {'type': 'function_call_output', 'call_id': 'spawn', 'output': '{"task_name":"/root/qa"}'},
                ]:
                    output.write(json.dumps({'type': 'response_item', 'payload': payload}) + '\n')
            self.index(root)
            self.assertIn('unresolved-spawn-child:p/spawn', inspect_archive(root)['issues'])
            self.write_native(root, 'child.jsonl', [('session_meta', {'id': 'child', 'parent_thread_id': 'p', 'agent_path': '/root/qa', 'agent_role': 'qa-runner'}), ('turn_context', {'turn_id': 'child-turn', 'model': 'model-a', 'effort': 'low'})])
            self.index(root)
            self.assertIn('missing-child-terminal:child', inspect_archive(root)['issues'])
            with (root / 'native/child.jsonl').open('a') as output:
                output.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': 'child-turn'}}) + '\n')
            self.index(root)
            self.assertEqual(inspect_archive(root)['issues'], [])
            self.write_native(root, 'child.jsonl', [('session_meta', {'id': 'child', 'parent_thread_id': 'p', 'agent_path': '/root/wrong', 'agent_role': 'qa-runner'}), ('turn_context', {'turn_id': 'child-turn', 'model': 'model-a', 'effort': 'low'})])
            self.index(root)
            self.assertIn('unresolved-spawn-child:p/spawn', inspect_archive(root)['issues'])

    def test_copy_history_is_not_child_execution(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.archive(root)
            self.write_native(root, 'child.jsonl', [
                ('session_meta', {'id': 'c', 'parent_thread_id': 'p', 'agent_role': 'qa-runner'}),
                ('session_meta', {'id': 'p'}),
                ('turn_context', {'turn_id': 't', 'model': 'model-a', 'effort': 'high'}),
                ('response_item', {'type': 'function_call', 'call_id': 'copied', 'name': 'spawn_agent'}),
                ('turn_context', {'turn_id': 'child-turn', 'model': 'model-a', 'effort': 'low'}),
                ('response_item', {'type': 'custom_tool_call', 'name': 'exec', 'call_id': 'c', 'input': 'own wrapper'}),
                ('response_item', {'type': 'custom_tool_call_output', 'call_id': 'c', 'output': {'exit_code': 7}}),
            ])
            sessions, issues = normalize_sessions(root, {'p'})
            self.assertEqual(issues, [])
            child = sessions['c']
            self.assertEqual(child['inherited_context_count'], 1)
            self.assertEqual(child['own_contexts'][0]['effort'], 'low')
            self.assertEqual(len(child['tool_calls']), 1)
            self.assertEqual(child['tool_calls'][0]['output']['payload']['output']['exit_code'], 7)

    def test_failures_and_candidate_rejection_survive_collection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'source'
            root.mkdir()
            self.archive(root)
            before = {str(p.relative_to(root)): sha(p) for p in root.rglob('*') if p.is_file()}
            output = Path(temp) / 'output'
            self.assertEqual(collect(root, output)['evidence_status'], 'PASS')
            data = json.loads((output / 'normalized.json').read_text())
            self.assertEqual([t['status'] for t in data['cases']['case']['turns']], ['failed', 'completed'])
            self.assertEqual(data['historical']['summary.json']['record']['candidate_verdict'], 'REJECT')
            self.assertEqual(data['cases']['case']['manual_review'], 'REQUIRED')
            self.assertEqual(len(data['sessions']['p']['tool_calls'][0]['output']['payload']['output']), 2)
            self.assertEqual(before, {str(p.relative_to(root)): sha(p) for p in root.rglob('*') if p.is_file()})
            with self.assertRaises(ValueError):
                collect(root, output)
            with self.assertRaises(ValueError):
                collect(root, root / 'nested')

    def test_missing_pages_never_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.archive(root)
            p = root / 'case/client-thread.json'
            data = json.loads(p.read_text())
            data['page'] = {'hasMore': True, 'nextCursor': 'next'}
            dump(p, data)
            self.index(root)
            self.assertIn('incomplete-client-pagination:case', inspect_archive(root)['issues'])

    def test_truncation_missing_output_and_unknown_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_native(root, 'child.jsonl', [('session_meta', {'id': 'c', 'parent_thread_id': 'missing'}), ('turn_context', {'turn_id': 't', 'model': 'm'}), ('response_item', {'type': 'function_call', 'name': 'exec', 'call_id': 'x'})])
            with (root / 'native/child.jsonl').open('a') as f:
                f.write('{broken\n')
            _, issues = normalize_sessions(root, {'p'})
            self.assertTrue(any(s.startswith('invalid-record') for s in issues))
            self.assertIn('invalid-ancestry:c', issues)
            self.assertIn('missing-root-session:p', issues)
            self.assertTrue(any(s.startswith('unpaired-tool-record') for s in issues))

    def test_path_escape_duplicate_and_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'input'
            root.mkdir()
            external = Path(temp) / 'secret'
            external.write_text('private')
            entry = {'path': '../secret', 'sha256': sha(external), 'bytes': 7}
            dump(root / 'evidence-index.json', {'entries': [entry, entry]})
            self.assertTrue(verify_index(root)[1])
            (root / 'link').symlink_to(external)
            dump(root / 'evidence-index.json', {'entries': [entry | {'path': 'link'}]})
            self.assertIn('unsafe-index-path', verify_index(root)[1])

    def test_credentials_redacted_without_corrupting_code(self):
        secret = 'sk-' + 'A' * 20
        original = {'api_key': secret, 'DATABASE_PASSWORD': 'custom-private', 'MY_TOKEN': 'another-private', 'original_token_count': 4, 'json': json.dumps({'Access_Token': secret}), 'cmd': 'OPENAI_API_KEY=' + secret, 'url': 'https://name:password@example.org/path', 'reasoning': 'private thought', 'code': 'inventory_lock:\\n    pass'}
        redacted = sanitized(original)
        self.assertNotIn(secret, json.dumps(redacted))
        self.assertNotIn('custom-private', json.dumps(redacted))
        self.assertNotIn('another-private', json.dumps(redacted))
        self.assertEqual(redacted['original_token_count'], 4)
        self.assertNotIn('private thought', json.dumps(redacted))
        self.assertEqual(redacted['code'], original['code'])
        self.assertIsInstance(redacted['json'], str)
        self.assertNotIn('name:password', redacted['url'])

    def test_unindexed_native_input_prevents_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.archive(root)
            self.write_native(root, 'extra.jsonl', [('session_meta', {'id': 'unexpected'}), ('turn_context', {'turn_id': 'u', 'model': 'm'})])
            data = inspect_archive(root)
            self.assertIn('unindexed-evidence-input', data['issues'])
            self.assertEqual(data['evidence_status'], 'UNKNOWN')

    def test_prepare_all_cases_without_commits_or_models(self):
        with tempfile.TemporaryDirectory() as temp:
            for ident in catalog():
                output = Path(temp) / ident
                result = prepare(ident, output)
                self.assertEqual(result['model_runs_started'], 0)
                self.assertNotIn('{{workspace}}', (output / 'prompt.txt').read_text())
                self.assertFalse(list((output / 'workspace/.git/refs/heads').iterdir()))
                with self.assertRaises(FileExistsError):
                    prepare(ident, output)

    def test_conflicting_context_and_client_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.archive(root)
            self.write_native(root, 'duplicate.jsonl', [('session_meta', {'id': 'p'}), ('turn_context', {'turn_id': 't', 'model': 'other'})])
            p = root / 'case/client-thread.json'
            client = json.loads(p.read_text())
            client['thread']['id'] = 'wrong'
            dump(p, client)
            self.index(root)
            result = inspect_archive(root)
            self.assertIn('conflicting-turn-context:p', result['issues'])
            self.assertIn('client-thread-mismatch:case', result['issues'])


if __name__ == '__main__':
    unittest.main()
