import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from codex_smoke import assess, records_from_session, session_facts, SmokeAdapter, parse_events, run_once


class SmokeTests(unittest.TestCase):
    def fact(self, role=None, parent=None, model='m', effort='high'):
        return {'id': role or 'parent', 'role': role, 'parent_id': parent, 'contexts': [{'model': model, 'effort': effort}], 'completed': True, 'rules_observed': True}

    def test_matching_inheritance_passes_and_mismatch_fails(self):
        parent = self.fact()
        child = self.fact('fast-worker', 'parent', effort='medium')
        after = {'NOTES.md': hashlib.sha256(b'verified note\n').hexdigest()}
        self.assertEqual(assess('fast', [parent, child], {}, after, 'm', 0, '{"type":"turn.completed"}')['model'], 'PASS')
        child['contexts'][0]['model'] = 'other'
        self.assertEqual(assess('fast', [parent, child], {}, after, 'm', 0, '')['model'], 'FAIL')

    def test_unbound_child_is_not_a_parent_and_wrong_ancestry_fails(self):
        self.assertEqual(assess('direct', [self.fact(), self.fact(parent='parent')], {}, {}, 'm', 0, '')['routing'], 'FAIL')
        self.assertEqual(assess('deep', [self.fact(), self.fact('deep-reasoner', 'other')], {}, {}, 'm', 0, '')['routing'], 'FAIL')

    def test_missing_runtime_unknown_and_failure_not_pass(self):
        f = self.fact()
        f['contexts'] = []
        result = assess('qa', [f], {}, {}, 'm', 1, '')
        self.assertEqual(result['model'], 'UNKNOWN')
        self.assertEqual(result['execution'], 'INFRA_ERROR')
        self.assertEqual(result['task_quality'], 'UNKNOWN')

    def test_capture_exact_rules_and_multiple_tool_results(self):
        rows = [
            {'type': 'session_meta', 'payload': {'id': 'c', 'parent_thread_id': 'p', 'agent_role': 'qa-runner'}},
            {'type': 'response_item', 'payload': {'type': 'message', 'role': 'user', 'content': [{'text': '<INSTRUCTIONS>rules\n</INSTRUCTIONS>'}]}},
            {'type': 'response_item', 'payload': {'type': 'custom_tool_call_output', 'call_id': 'x', 'output': [{'exit_code': 0}, {'exit_code': 7}]}},
            {'type': 'event_msg', 'payload': {'type': 'task_complete'}},
            {'type': 'event_msg', 'payload': {'type': 'task_started'}},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'session.jsonl'
            path.write_text(''.join(json.dumps(r) + '\n' for r in rows))
            records = records_from_session(path, 'rules\n')
            facts = session_facts(records)
            self.assertEqual(facts['parent_id'], 'p')
            self.assertTrue(facts['rules_observed'])
            self.assertFalse(facts['completed'])
            self.assertEqual(facts['calls'][0]['payload']['output'], [{'exit_code': 0}, {'exit_code': 7}])

    def test_exact_content_contract(self):
        after = {'NOTES.md': hashlib.sha256(b'verified note\n').hexdigest()}
        result = assess('fast', [self.fact()], {}, after, 'm', 0, '')
        self.assertEqual(result['file_contract'], 'PASS')
        self.assertEqual(result['task_quality'], 'PASS')
        after['NOTES.md'] = hashlib.sha256(b'verified note.\n').hexdigest()
        self.assertEqual(assess('fast', [self.fact()], {}, after, 'm', 0, '')['file_contract'], 'FAIL')

    def test_malformed_events_preserve_valid_rows(self):
        text = '{"type":"turn.started"}\n[1]\n{broken\n{"type":"turn.completed","item":null}\n'
        events = parse_events(text)
        self.assertEqual([e['type'] for e in events], ['turn.started', 'evidence_anomaly', 'evidence_anomaly', 'turn.completed'])
        result = assess('deep', [self.fact()], {}, {}, 'm', 0, text)
        self.assertEqual(result['execution'], 'PASS')
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'session.jsonl'
            p.write_text(text)
            self.assertEqual(len(records_from_session(p)), 2)

    def test_timeout_preserves_partial_output(self):
        import os
        with tempfile.TemporaryDirectory() as directory:
            rc, stdout, stderr = run_once([sys.executable, '-u', '-c', 'import time;print("retained");time.sleep(20)'], '', dict(os.environ), directory, .3)
            self.assertEqual(rc, 124)
            self.assertIn('retained', stdout)
            self.assertIn('no retry', stderr)

    def test_no_session_has_no_behavioral_verdict(self):
        result = assess('direct', [], {}, {}, 'm', 1, '')
        self.assertEqual(result['execution'], 'INFRA_ERROR')
        for key in ['routing', 'model', 'file_contract', 'task_quality']:
            self.assertEqual(result[key], 'UNKNOWN')

    def test_version_scope(self):
        self.assertIsNotNone(SmokeAdapter.VERSION.search('codex-cli 0.164.0'))
        self.assertIsNone(SmokeAdapter.VERSION.search('codex-cli 0.164.1'))


if __name__ == '__main__':
    unittest.main()
