"""Structured role outputs; local validation remains authoritative.

Supported JSON Schema subset:
https://developers.openai.com/api/docs/guides/structured-outputs
"""
from __future__ import annotations

from ..baselines.templates import LEGAL_ADDER_TYPES, LEGAL_STORAGE_MODES, LEGAL_TOPOLOGIES, legal_lanes


def resolve_response_format(requested, model):
    if requested not in ('auto', 'json_object', 'json_schema'):
        raise ValueError('Unsupported response format')
    if requested != 'auto':
        return requested
    # Known base families only. Unknown models can explicitly opt in via CLI.
    supported = isinstance(model, str) and (
        model in ('gpt-4o', 'gpt-4o-mini', 'gpt-4.1', 'gpt-4.1-mini', 'gpt-4.1-nano')
        or model.startswith(('gpt-4o-mini-20', 'gpt-4.1-20', 'gpt-4.1-mini-20', 'gpt-4.1-nano-20'))
        or model.startswith('gpt-4o-20') and model[len('gpt-4o-'):] >= '2024-08-06')
    return 'json_schema' if supported else 'json_object'


def object_schema(properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}


def role_schema(role, length, *, action_options=None, architecture_count=None):
    text = {'type': 'string'}
    if role == 'designer':
        if architecture_count is not None:
            if type(architecture_count) is not int or architecture_count <= 0:
                raise ValueError('No untested architecture choices available')
            schema = object_schema({'choice': {'type': 'integer', 'enum': list(range(architecture_count))},
                                    'hypothesis': text})
        else:
            schema = object_schema({
                'lanes': {'type': 'integer', 'enum': legal_lanes(length)},
                'topology': {'type': 'string', 'enum': list(LEGAL_TOPOLOGIES)},
                'pipelined': {'type': 'boolean'},
                'storage_mode': {'type': 'string', 'enum': list(LEGAL_STORAGE_MODES)},
                'adder_type': {'type': 'string', 'enum': list(LEGAL_ADDER_TYPES)},
                'hypothesis': text})
    elif role == 'orchestrator':
        schema = object_schema({'action': {'type': 'string', 'enum': ['explore', 'repair', 'stop']},
                                'parent': {'type': ['string', 'null']}, 'reason': text})
        if action_options is not None:
            repair_parents = action_options['repair_parents']
            schema['properties']['parent']['enum'] = list(dict.fromkeys(
                [action_options['explore_parent'], *repair_parents, None]))
            if not repair_parents:
                schema['properties']['action']['enum'] = ['explore', 'stop']
    elif role == 'tester':
        vector = {'type': 'array', 'items': {'type': 'integer', 'minimum': -128, 'maximum': 127},
                  'minItems': length, 'maxItems': length}
        schema = object_schema({'cases': {'type': 'array', 'maxItems': 8,
                                          'items': object_schema({'a': vector, 'b': vector})}, 'diagnosis': text})
    elif role == 'diagnosis':
        schema = object_schema({'diagnosis': text, 'recommendation': text})
    elif role == 'benchmarker':
        schema = object_schema({'interpretation': text})
    else:
        raise ValueError('Unknown output role')
    return {'name': 'accelerator_' + role, 'strict': True, 'schema': schema}
