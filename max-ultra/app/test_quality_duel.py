import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import quality_duel as q
import ultra_agent as agent


class QualityDuelTests(unittest.TestCase):
    def report(self, correct=True, mode='adaptive', seed=9):
        protocol, cases = q.protocol(seed, 1, 128, 8192)
        health = {'status': 'ok', 'engine': 'basalt', 'upstream_model': 'qwen4', 'version': '6.3', 'context': 8192, 'instance_id': 'fixture'}
        hw = {'gpu': 'fixture', 'driver': 'fixture', 'ram_total_mib': 16384, 'vram_total_mib': 8192}
        return {'protocol': protocol, 'completed': True, 'mode': mode, 'label': 'fixture', 'health_before': health, 'health_after': copy.deepcopy(health), 'hardware': hw, 'hardware_after': copy.deepcopy(hw),
                'rows': [{'case': case[0], 'correct': correct, 'seconds': .0003, 'completion_tokens': 2, 'error': False} for case in cases]}

    def test_seed_and_families(self):
        p, a = q.protocol(123, 6, 2048, 8192)
        self.assertEqual(len(a), 48)
        self.assertEqual(len({x[0] for x in a}), 48)
        self.assertEqual(p, q.protocol(123, 6, 2048, 8192)[0])
        self.assertNotEqual(p['fixture_sha256'], q.protocol(124, 6, 2048, 8192)[0]['fixture_sha256'])
        self.assertEqual({x[0].split(':')[0] for x in a}, set(q.FAMILIES))

    def test_bounds(self):
        for seed, count, cap, context in [(-1, 1, 128, 8192), (1, 0, 128, 8192), (1, 17, 128, 8192), (1, 1, 2048, 1024), (True, 1, 128, 8192)]:
            with self.assertRaises(ValueError):
                q.protocol(seed, count, cap, context)

    def test_paired_quality_not_speed(self):
        a, b = self.report(), self.report(False, 'raw')
        result = q.paired(a, b)
        self.assertEqual((result['candidate_only_correct'], result['baseline_only_correct']), (8, 0))
        self.assertAlmostEqual(result['paired_exact_p'], 2/256)
        self.assertIsNone(result['same_correct_wall_speedup'])
        self.assertEqual(result['both_correct'], 0)

    def test_paired_common_tasks(self):
        a, b = self.report(), self.report(mode='raw')
        for row in b['rows']:
            row['seconds'] *= 2
        result = q.paired(a, b)
        self.assertEqual(result['same_correct_wall_speedup'], 2)
        self.assertEqual(result['same_correct_completion_tokens'], {'candidate': 16, 'baseline': 16})
        a['rows'][0]['completion_tokens'] = None
        self.assertIsNone(q.paired(a, b)['same_correct_completion_tokens']['candidate'])
        a['rows'][0].update(error=True, correct=False)
        self.assertIsNone(q.paired(a, b)['same_correct_wall_speedup'])

    def test_reject_incomplete_duplicate_and_invalid(self):
        for mutate in (lambda r: r['rows'].pop(), lambda r: r['rows'].append(r['rows'][0]), lambda r: r['rows'][0].update(seconds=0), lambda r: r['rows'][0].update(completion_tokens=True), lambda r: r['rows'][0].update(correct=1), lambda r: r['rows'][0].update(error=True), lambda r: r.update(completed=False), lambda r: r['protocol'].update(fixture_sha256='wrong')):
            a = self.report(); mutate(a)
            with self.assertRaises(ValueError):
                q.validate(a)

    def test_reject_changed_runtime_and_hardware(self):
        a = self.report(); a['health_after']['instance_id'] = 'changed'
        with self.assertRaises(ValueError): q.validate(a)
        a = self.report(); a['hardware_after']['driver'] = 'changed'
        with self.assertRaises(ValueError): q.validate(a)
        a, b = self.report(), self.report(seed=8)
        with self.assertRaises(ValueError): q.paired(a, b)

    def test_run_no_prompts_or_answers_saved(self):
        sample = self.report()
        def execute(port, mode, case, cap, token):
            return {'correct': True, 'seconds': .001, 'completion_tokens': 3, 'error': '', 'answer': 'private answer', 'prompt': case[1]}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'result.json'
            report = q.run(8090, 'test', 'adaptive', 9, 1, 128, path, request=lambda *a, **k: sample['health_before'], execute=execute, probe=lambda: sample['hardware'])
            self.assertEqual(len(q.validate(report)), 8)
            self.assertNotIn('private answer', path.read_text())
            self.assertNotIn('prompt', json.dumps(report['rows']))


class ToolCycleTests(unittest.TestCase):
    def invoke_result(self, ident, expression='6*7'):
        return {'choices': [{'message': {'content': None, 'tool_calls': [{'id': ident, 'function': {'name': 'calculate', 'arguments': json.dumps({'expression': expression})}}]}, 'finish_reason': 'tool_calls'}], 'usage': {'completion_tokens': 1}}

    def request(self):
        return {'messages': [{'role': 'user', 'content': 'вычисли 6*7'}], 'max_tokens': 100}

    def test_identical_pure_round_synthesizes(self):
        seen = []
        def invoke(r):
            seen.append(r.get('tool_choice'))
            if r.get('tool_choice') == 'none':
                return {'choices': [{'message': {'content': '42'}, 'finish_reason': 'stop'}], 'usage': {'completion_tokens': 1}}
            return self.invoke_result(str(len(seen)))
        with patch.object(agent, 'call_tool', wraps=agent.call_tool) as tool:
            result = agent.complete(self.request(), invoke)
        self.assertEqual(seen, ['auto', 'auto', 'none'])
        self.assertEqual(tool.call_count, 1)
        self.assertEqual(result['qwenmax']['rounds'], 3)

    def test_backend_ignores_synthesis(self):
        seen = []
        def invoke(r):
            seen.append(r.get('tool_choice')); return self.invoke_result(str(len(seen)))
        with self.assertRaises(ValueError): agent.complete(self.request(), invoke)
        self.assertEqual(seen, ['auto', 'auto', 'none'])

    def test_distinct_work_is_not_stopped_early(self):
        seen = []
        def invoke(r):
            seen.append(r.get('tool_choice'))
            if len(seen) == 4:
                return {'choices': [{'message': {'content': 'done'}, 'finish_reason': 'stop'}], 'usage': {'completion_tokens': 1}}
            return self.invoke_result(str(len(seen)), str(len(seen)))
        agent.complete(self.request(), invoke)
        self.assertEqual(seen, ['auto', 'auto', 'auto', 'none'])


if __name__ == '__main__':
    unittest.main()
