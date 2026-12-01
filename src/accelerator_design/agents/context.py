"""Compact model context while preserving complete controller-owned evidence.

Tool logs, paths, environment/version dumps and evaluation settings stay in run
artifacts. Models receive the measurements and actionable diagnostics they need.
Historical tasks are explicit summaries rather than repeated full source/vectors.
"""
from __future__ import annotations

import json

from ..baselines.templates import legal_lanes

METRIC_KEYS = ('candidate_hash', 'config_hash', 'supplemental_hash', 'status',
               'latency', 'interval', 'resources', 'logic_depth', 'effective_delay',
               'arithmetic_cases', 'cell_types', 'error', 'cached')
ARCHITECTURE_KEYS = ('lanes', 'topology', 'pipelined', 'storage_mode', 'adder_type')
ATTEMPT_KEYS = ('number', 'candidate_hash', 'parent_hash', 'action', 'proposal',
                'feasible', 'selected', 'repairable', 'status', 'error', 'result', 'feedback', 'duplicate_of')


def compact(value, key=None):
    if isinstance(value, dict):
        allowed = METRIC_KEYS if key in ('best', 'metrics', 'result', 'evaluation') else ATTEMPT_KEYS if key == 'attempt' else None
        return {k: compact(v, k) for k, v in value.items() if allowed is None or k in allowed}
    if isinstance(value, list):
        if key == 'recent_attempts':
            return [compact(a, 'attempt') for a in value[-8:]]
        if key == 'tested_architectures':
            unique = {}
            for proposal in value:
                architecture = {k: proposal[k] for k in ARCHITECTURE_KEYS if k in proposal}
                unique.setdefault(json.dumps(architecture, sort_keys=True), architecture)
            return list(unique.values())
        return [compact(item) for item in value]
    if isinstance(value, str) and key in ('error', 'diagnosis', 'recommendation', 'interpretation', 'hypothesis', 'reason'):
        return value if len(value) <= 1000 else value[:1000] + ' [truncated; full text in run artifact]'
    return value


def historical_summary(message):
    """Limit old message size; current task data is never truncated here."""
    content = message['content']
    if message['role'] == 'user' and '\nDATA:\n' in content:
        instruction, serialized = content.split('\nDATA:\n', 1)
        try:
            payload = json.loads(serialized)
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            # The next task already supplies the incumbent and recent attempts.
            summary = {key: compact(payload[key], key) for key in (
                'candidate_hash', 'parent_hash', 'goal', 'metrics', 'feedback', 'selected') if key in payload}
            content = 'Previous task summary: ' + instruction[:250] + '\n' + json.dumps(summary, separators=(',', ':'))
    elif message['role'] == 'assistant':
        try:
            response = json.loads(content)
            if isinstance(response, dict) and 'cases' in response:
                response = {k: v for k, v in response.items() if k != 'cases'} | {'case_count': len(response['cases'])}
            content = json.dumps(compact(response), separators=(',', ':'))
        except (ValueError, TypeError):
            pass
    if len(content) > 2400:
        content = content[:2400] + ' [historical summary truncated]'
    return {'role': message['role'], 'content': content}


def role_payload(role, payload):
    """The models choose template parameters, so repeated full RTL is unnecessary.

    The immutable full source remains attached to the candidate and is evaluated
    by the real simulator. Tester inputs still go through the fixed reference.
    """
    data = compact(payload)
    indexed_choices = data.pop('architecture_choice_count', None) is not None
    length, target = data.get('length'), data.get('target_latency')
    if (role in ('orchestrator', 'designer', 'tester')
            and type(length) is int and type(target) is int):
        data['cycle_target_options'] = {
            'target_cycles': target,
            'unpipelined_lanes': [n for n in legal_lanes(length) if length // n <= target],
            'pipelined_lanes': [n for n in legal_lanes(length) if length // n + 1 <= target],
            'basis': 'Planning calculation from the trusted template contract, not a measurement. '
                     'Only these lane/pipeline combinations can meet the cycle ceiling. '
                     'Cell usage is unknown until synthesis; simulation still verifies correctness and cycles.',
        }
    untested = data.pop('untested_architectures', None)
    if untested is not None and role == 'orchestrator':
        # This role chooses an action and parent, not template parameters.
        data['untested_architecture_count'] = len(untested)
    if untested is not None and role == 'designer':
        data['untested_architectures'] = {
            'columns': (['choice'] if indexed_choices else []) + list(ARCHITECTURE_KEYS),
            'rows': [([index] if indexed_choices else []) + [p[k] for k in ARCHITECTURE_KEYS]
                     for index, p in enumerate(untested)],
            'meaning': 'Each row generates distinct, unevaluated RTL. Select one complete row. '
                       'Different parameter combinations can generate identical RTL.',
        }
    for field in ('parent_source', 'candidate_source'):
        data.pop(field, None)
    if role in ('designer', 'tester'):
        data['design_contract'] = {
            'implementation': 'trusted RTL template, not arbitrary generated code',
            'arithmetic': 'exact sum of N signed 8-bit products, signed 32-bit result',
            'protocol': 'capture idle start; reset cancels; ignore busy starts; one-cycle done',
            'cycle_latency': 'N / lanes + (1 if pipelined else 0). Pipelining adds a cycle; it may reduce logic depth, not cycle count.',
        }
    for key in ('best', 'metrics'):
        if isinstance(data.get(key), dict):
            for field in ('config_hash', 'supplemental_hash', 'cell_types'):
                data[key].pop(field, None)
    for attempt in data.get('recent_attempts', []):
        attempt.pop('action', None)
        if isinstance(attempt.get('proposal'), dict):
            attempt['proposal'] = {k: v for k, v in attempt['proposal'].items() if k in ARCHITECTURE_KEYS}
        if isinstance(attempt.get('result'), dict):
            for field in ('config_hash', 'supplemental_hash', 'cell_types', 'candidate_hash'):
                attempt['result'].pop(field, None)
    return data
