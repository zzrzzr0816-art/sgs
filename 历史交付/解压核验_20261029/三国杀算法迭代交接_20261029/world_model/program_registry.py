"""Exact reviewed skill bindings, separate from character installation.

PROGRAMS remains a definition library. Only a reviewed skill ID can select a
library key; names, prefixes and matching IR never authorize a new skill ID.
Source text is checked by the compiler. Compact runtimes retain their existing
shape and use the reviewed source binding via this registry and loader hashes.
"""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from types import MappingProxyType

REGISTRY_PATH = Path(__file__).with_name('program_bindings.json')
SCHEMA_VERSION = 'reviewed-program-registry/1.0'


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode('utf8')).hexdigest()


@lru_cache(maxsize=1)
def _parse(data):
    from .core import UnsupportedRule
    try:
        manifest = json.loads(data)
        if manifest['schema_version'] != SCHEMA_VERSION:
            raise ValueError('Unknown registry schema')
        rows = manifest['bindings']
        if not isinstance(rows, list):
            raise ValueError('Invalid binding list')
        fields = {'skill_id', 'name', 'template_id', 'general_id', 'source_text_sha256',
                  'program_key', 'program_sha256', 'template_execution_status_at_review'}
        result = {}
        for row in rows:
            if (not isinstance(row, dict) or set(row) != fields
                    or any(not isinstance(v, str) or not v for v in row.values())
                    or any(re.fullmatch('[0-9a-f]{64}', row[k]) is None
                           for k in ('source_text_sha256', 'program_sha256'))
                    or row['skill_id'] in result):
                raise ValueError('Invalid or duplicate reviewed skill binding')
            result[row['skill_id']] = MappingProxyType(dict(row))
        return MappingProxyType(result)
    except (KeyError, TypeError, ValueError) as error:
        raise UnsupportedRule('Invalid reviewed program registry') from error


def binding_for(skill_id):
    """Detached approved metadata; a record does not install a character."""
    from .core import UnsupportedRule
    record = _parse(REGISTRY_PATH.read_bytes()).get(skill_id)
    if record is None:
        raise UnsupportedRule('No reviewed program for exact skill ID: ' + str(skill_id))
    return dict(record)


def registry_fingerprint():
    """Changes to registry data invalidate capability snapshots, including cache."""
    data = REGISTRY_PATH.read_bytes()
    _parse(data)
    return hashlib.sha256(data).hexdigest()


def resolve_program(skill_id, name, *, template_id, general_id, executable_ir,
                    source_text=None):
    """Verify exact identity, optional source text and both reviewed IR hashes.

    Runtime callers have no source prose. Strict installation still checks ID,
    name, owner template/general, candidate IR and the selected library IR. The
    existing runtime loader independently checks the complete compiled hash.
    """
    from .core import UnsupportedRule
    from .standard_runtime import PROGRAMS
    record = binding_for(skill_id)
    if (name != record['name'] or template_id != record['template_id']
            or general_id != record['general_id']):
        raise UnsupportedRule('Reviewed skill identity mismatch: ' + str(skill_id))
    if source_text is not None:
        if (not isinstance(source_text, str)
                or hashlib.sha256(source_text.encode('utf8')).hexdigest() != record['source_text_sha256']):
            raise UnsupportedRule('Reviewed skill source mismatch: ' + skill_id)
    program = PROGRAMS.get(record['program_key'])
    if (program is None or _digest(program) != record['program_sha256']
            or _digest(executable_ir) != record['program_sha256']):
        raise UnsupportedRule('Reviewed skill program mismatch: ' + skill_id)
    return deepcopy(program)
