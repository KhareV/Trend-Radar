"""Allowlisted typed AST validation, bounded before recursion or evaluation."""
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from app.serving.service import ServingError

REGISTRY = json.loads((Path(__file__).resolve().parents[3] / 'shared/p08_screen_fields.json').read_text())
FIELDS = REGISTRY['fields']
LIMITS = REGISTRY['limits']


def invalid(code='INVALID_SCREEN'):
    raise ServingError(code)


def canonical(value):
    """Sorted UTF-8 JSON with ECMAScript-compatible finite-number spelling."""
    if value is None:
        return 'null'
    if type(value) is bool:
        return 'true' if value else 'false'
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return '[' + ','.join(canonical(child) for child in value) + ']'
    if isinstance(value, dict):
        return '{' + ','.join(canonical(key) + ':' + canonical(value[key]) for key in sorted(value)) + '}'
    if type(value) in (int, float):
        try:
            number = float(value)
        except OverflowError as exc:
            raise ValueError('nonfinite number') from exc
        if not isfinite(number):
            raise ValueError('nonfinite number')
        if number == 0:
            return '0'
        raw = repr(number).lower()
        if 1e-6 <= abs(number) < 1e21:
            return format(Decimal(raw), 'f').rstrip('0').rstrip('.') if '.' in format(Decimal(raw), 'f') else format(Decimal(raw), 'f')
        mantissa, exponent = raw.split('e') if 'e' in raw else (raw, '0')
        mantissa = mantissa.removesuffix('.0')
        exponent = int(exponent)
        return mantissa + 'e' + ('+' if exponent >= 0 else '-') + str(abs(exponent))
    raise ValueError('unsupported JSON value')


def validate(raw):
    if not isinstance(raw, dict):
        invalid()
    # Iterative shape/size guard before deep-copy or recursive serialization.
    stack = [(raw, 0)]
    seen = 0
    while stack:
        value, depth = stack.pop()
        seen += 1
        if seen > 10000 or depth > 32:
            invalid('SCREEN_LIMIT_EXCEEDED')
        if isinstance(value, dict):
            stack.extend((child, depth + 1) for child in value.values())
        elif isinstance(value, list):
            stack.extend((child, depth + 1) for child in value)
        elif isinstance(value, float) and not isfinite(value):
            invalid()
    try:
        if len(canonical(raw).encode()) > LIMITS['bytes']:
            invalid('SCREEN_LIMIT_EXCEEDED')
    except (ValueError, TypeError, UnicodeError):
        invalid()
    if set(raw) - {'version', 'root', 'sort', 'columns', 'limit', 'rank_scope'} or raw.get('version') != REGISTRY['screen_version'] or 'root' not in raw:
        invalid()
    screen = deepcopy(raw)
    for key, default in REGISTRY['defaults'].items():
        screen.setdefault(key, deepcopy(default))
    if type(screen['limit']) is not int or not 1 <= screen['limit'] <= LIMITS['limit'] or screen['rank_scope'] not in ('UNIVERSE', 'SECTOR'):
        invalid()
    columns, sorts = screen['columns'], screen['sort']
    if not isinstance(columns, list) or not 1 <= len(columns) <= LIMITS['columns'] or any(type(field) is not str or field not in FIELDS for field in columns) or len(set(columns)) != len(columns):
        invalid()
    if not isinstance(sorts, list) or not 1 <= len(sorts) <= LIMITS['sort']:
        invalid()
    sort_fields = []
    for sort in sorts:
        if not isinstance(sort, dict) or set(sort) != {'field','direction'} or type(sort['field']) is not str or sort['field'] not in FIELDS or sort['direction'] not in ('asc','desc'):
            invalid()
        sort_fields.append(sort['field'])
    if len(set(sort_fields)) != len(sort_fields):
        invalid()
    nodes = 0
    def scalar(value, descriptor):
        kind = descriptor['type']
        if kind == 'string':
            if (type(value) is not str or len(value.encode('utf-16-le')) // 2 > LIMITS['string_length']
                    or any(ord(character) < 32 for character in value)):
                invalid()
        elif kind == 'boolean':
            if type(value) is not bool:
                invalid()
        else:
            if type(value) not in (int, float):
                invalid()
            # Compare as the browser does: after IEEE 754 binary64 conversion.
            try:
                value = float(value)
            except OverflowError:
                invalid()
            if not isfinite(value) or not descriptor['bounds'][0] <= value <= descriptor['bounds'][1]:
                invalid()
        return value
    def visit(node, depth):
        nonlocal nodes
        nodes += 1
        if depth > LIMITS['depth'] or nodes > LIMITS['nodes']:
            invalid('SCREEN_LIMIT_EXCEEDED')
        if not isinstance(node, dict):
            invalid()
        if node.get('kind') == 'group':
            if set(node) != {'kind','op','children'} or node['op'] not in ('and','or','not') or not isinstance(node['children'],list) or not 1 <= len(node['children']) <= LIMITS['children'] or (node['op'] == 'not' and len(node['children']) != 1):
                invalid()
            for child in node['children']:
                visit(child, depth+1)
        elif node.get('kind') == 'predicate':
            if set(node) - {'kind','field','op','value','unit'} or not {'field','op'} <= set(node) or type(node['field']) is not str or node['field'] not in FIELDS:
                invalid()
            field = FIELDS[node['field']]
            if 'unit' in node and node['unit'] != field['unit']:
                invalid()
            if node['op'] not in field['operators']:
                invalid()
            if node['op'] in ('is_missing','is_valid'):
                if 'value' in node:
                    invalid()
            elif 'value' not in node:
                invalid()
            elif node['op'] in ('in','between'):
                values=node['value']
                if not isinstance(values,list) or not 1 <= len(values) <= LIMITS['in_values'] or (node['op']=='between' and len(values)!=2):
                    invalid()
                node['value']=[scalar(value, field) for value in values]
                if node['op']=='between' and node['value'][0]>node['value'][1]:
                    invalid()
            else:
                node['value']=scalar(node['value'], field)
        else:
            invalid()
    visit(screen['root'],1)
    return screen, nodes


def rule_hash(screen):
    return sha256(canonical(screen).encode()).hexdigest()
