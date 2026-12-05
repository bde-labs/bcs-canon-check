"""Offline canonical BCS fixture checking."""
import json
import re
from pathlib import Path
from typing import Any, NoReturn

PRIMITIVES = {'bool', 'u8', 'u16', 'u32', 'u64', 'u128', 'i8', 'i16', 'i32', 'i64', 'i128', 'string', 'bytes'}
EXPECTS = {'ok', 'eof', 'bool', 'uleb-overflow', 'uleb-noncanonical', 'max-length', 'enum-index', 'option-tag', 'utf8', 'map-order', 'depth', 'trailing'}
MAX_SEQUENCE_LENGTH = (1 << 31) - 1
MAX_CONTAINER_DEPTH = 500


class FixtureError(ValueError):
    """Invalid fixture or input."""


class DecodeError(Exception):
    def __init__(self, code: str, offset: int) -> None:
        self.code = code
        self.offset = offset


def _fail(message: str) -> NoReturn:
    raise FixtureError(message)


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            _fail('duplicate JSON key')
        result[key] = value
    return result


def _identifier(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r'[\x21-\x7e]+', value, re.ASCII) is not None


def decode_hex_allowlist(text: str) -> bytes:
    if not isinstance(text, str) or re.fullmatch(r'[0-9A-Fa-f \t\r\n]*', text, re.ASCII) is None:
        _fail('invalid hex')
    digits = text.translate(str.maketrans('', '', ' \t\r\n'))
    if len(digits) % 2:
        _fail('odd hex length')
    return bytes.fromhex(digits)


def _validate(fixture: Any) -> dict[str, Any]:
    if not isinstance(fixture, dict) or set(fixture) != {'types', 'cases'}:
        _fail('invalid fixture keys')
    types, cases = fixture['types'], fixture['cases']
    if not isinstance(types, dict) or not isinstance(cases, list):
        _fail('invalid types or cases')
    if any(not _identifier(name) or name in PRIMITIVES for name in types):
        _fail('invalid type name')
    stack = list(types.values())
    while stack:
        node = stack.pop()
        if isinstance(node, str):
            if node not in PRIMITIVES:
                _fail('unknown type')
            continue
        if not isinstance(node, dict) or len(node) != 1:
            _fail('invalid type schema')
        kind, arg = next(iter(node.items()))
        if kind == 'ref':
            if not isinstance(arg, str) or arg not in types:
                _fail('unknown reference')
        elif kind in ('option', 'vec'):
            stack.append(arg)
        elif kind == 'array':
            if not isinstance(arg, list) or len(arg) != 2 or type(arg[1]) is not int or not 0 <= arg[1] <= MAX_SEQUENCE_LENGTH:
                _fail('invalid array')
            stack.append(arg[0])
        elif kind in ('tuple', 'map'):
            if not isinstance(arg, list) or (kind == 'map' and len(arg) != 2):
                _fail('invalid compound type')
            stack.extend(arg)
        elif kind in ('struct', 'enum'):
            if not isinstance(arg, list):
                _fail('invalid fields or variants')
            names = set()
            for pair in arg:
                if not isinstance(pair, list) or len(pair) != 2 or not _identifier(pair[0]) or pair[0] in names:
                    _fail('invalid field or variant')
                names.add(pair[0])
                if kind == 'struct' or pair[1] is not None:
                    stack.append(pair[1])
        else:
            _fail('unknown compound type')
    edges = {}
    for name, node in types.items():
        edges[name] = []
        todo = [node]
        while todo:
            item = todo.pop()
            if not isinstance(item, dict):
                continue
            kind, arg = next(iter(item.items()))
            if kind == 'ref':
                edges[name].append(arg)
            elif kind == 'tuple':
                todo.extend(arg)
            elif kind == 'array' and arg[1] > 0:
                todo.append(arg[0])
    state = {}
    for name in types:
        if state.get(name):
            continue
        work = [(name, False)]
        while work:
            current, leave = work.pop()
            if leave:
                state[current] = 2
            elif state.get(current) == 1:
                _fail('unguarded cycle')
            elif not state.get(current):
                state[current] = 1
                work.append((current, True))
                work.extend((child, False) for child in edges[current] if state.get(child) != 2)
    ids = set()
    for case in cases:
        if not isinstance(case, dict) or set(case) != {'id', 'type', 'hex', 'expect'}:
            _fail('invalid case keys')
        if not _identifier(case['id']) or case['id'] in ids:
            _fail('invalid case id')
        ids.add(case['id'])
        if not isinstance(case['type'], str) or case['type'] not in PRIMITIVES | types.keys():
            _fail('unknown case type')
        if not isinstance(case['expect'], str) or case['expect'] not in EXPECTS:
            _fail('invalid expectation')
        decode_hex_allowlist(case['hex'])
    return fixture


def _parse_json(text: str) -> Any:
    """Parse containers iteratively and let json.loads validate scalar tokens."""
    decoder = json.JSONDecoder()
    stack: list[list[Any]] = []
    root: Any = None
    has_root = False
    pos = 0
    while True:
        while pos < len(text) and text[pos] in ' \t\r\n':
            pos += 1
        if stack and stack[-1][2] in ('comma', 'key_or_end', 'key', 'colon', 'value_or_end'):
            frame = stack[-1]
            state = frame[2]
            ch = text[pos:pos + 1]
            if state == 'comma':
                if ch == (']' if frame[0] == 'array' else '}'):
                    stack.pop()
                    pos += 1
                    continue
                if ch != ',':
                    _fail('invalid JSON')
                frame[2] = 'value' if frame[0] == 'array' else 'key'
                pos += 1
                continue
            if state in ('key_or_end', 'value_or_end') and ch == (']' if frame[0] == 'array' else '}'):
                stack.pop()
                pos += 1
                continue
            if state in ('key_or_end', 'key'):
                if ch != '"':
                    _fail('invalid JSON')
                key, end = decoder.raw_decode(text, pos)
                if key in frame[1]:
                    _fail('duplicate JSON key')
                frame[3] = key
                frame[2] = 'colon'
                pos = end
                continue
            if state == 'colon':
                if ch != ':':
                    _fail('invalid JSON')
                frame[2] = 'value'
                pos += 1
                continue
        if not stack and has_root:
            if pos != len(text):
                _fail('invalid JSON')
            return root
        if pos >= len(text):
            _fail('invalid JSON')
        ch = text[pos]
        if ch in '[{':
            value: Any = [] if ch == '[' else {}
            pos += 1
            new_frame = ['array' if ch == '[' else 'object', value,
                         'value_or_end' if ch == '[' else 'key_or_end', None]
        else:
            _, end = decoder.raw_decode(text, pos)
            value = json.loads(text[pos:end], object_pairs_hook=_pairs,
                               parse_constant=lambda value: _fail('invalid JSON constant'))
            pos = end
            new_frame = None
        if stack:
            frame = stack[-1]
            if frame[0] == 'array':
                frame[1].append(value)
            else:
                frame[1][frame[3]] = value
            frame[2] = 'comma'
        else:
            root = value
            has_root = True
        if new_frame is not None:
            stack.append(new_frame)


def load_fixture_from_text(text: str) -> dict[str, Any]:
    try:
        fixture = _parse_json(text)
        return _validate(fixture)
    except (ValueError, TypeError, RecursionError) as exc:
        if isinstance(exc, FixtureError):
            raise
        raise FixtureError('invalid JSON or fixture') from exc


def load_fixture_file(path: str | Path) -> dict[str, Any]:
    try:
        return load_fixture_from_text(Path(path).read_bytes().decode('utf-8'))
    except (OSError, UnicodeError, ValueError) as exc:
        if isinstance(exc, FixtureError):
            raise
        raise FixtureError('cannot read fixture') from exc


def parse_u32_from_uleb128(data: bytes, pos: int = 0) -> tuple[int, int]:
    start = pos
    value = 0
    for shift in (0, 7, 14, 21, 28):
        if pos >= len(data):
            raise DecodeError('eof', len(data))
        byte = data[pos]
        pos += 1
        digit = byte & 127
        value |= digit << shift
        if byte == digit:
            if shift and digit == 0:
                raise DecodeError('uleb-noncanonical', start)
            if value > 0xffffffff:
                raise DecodeError('uleb-overflow', start)
            return value, pos
    raise DecodeError('uleb-overflow', start)


def parse_length(data: bytes, pos: int = 0) -> tuple[int, int]:
    start = pos
    value, pos = parse_u32_from_uleb128(data, pos)
    if value > MAX_SEQUENCE_LENGTH:
        raise DecodeError('max-length', start)
    return value, pos


def decode_bcs(data: bytes, schema: Any, types: dict[str, Any] | None = None) -> tuple[str, int | None]:
    """Return (code, offset), with offset None on success."""
    types = types or {}
    pos, depth = 0, MAX_CONTAINER_DEPTH
    work = [('decode', schema)]
    try:
        while work:
            frame = work.pop()
            op = frame[0]
            if op == 'leave':
                depth += 1
            elif op == 'sequence':
                element, remaining, start = frame[1:]
                if start is not None and pos == start:
                    continue
                if remaining:
                    work.append(('sequence', element, remaining - 1, pos))
                    work.append(('decode', element))
            elif op == 'map':
                key, value, remaining, previous = frame[1:]
                if remaining:
                    work.append(('map_key', key, value, remaining, previous, pos))
                    work.append(('decode', key))
            elif op == 'map_key':
                key, value, remaining, previous, start = frame[1:]
                current = data[start:pos]
                if previous is not None and previous >= current:
                    raise DecodeError('map-order', start)
                work.append(('map', key, value, remaining - 1, current))
                work.append(('decode', value))
            else:
                node = frame[1]
                if isinstance(node, str):
                    if node in types:
                        work.append(('decode', types[node]))
                    elif node == 'bool':
                        if pos >= len(data):
                            raise DecodeError('eof', len(data))
                        if data[pos] > 1:
                            raise DecodeError('bool', pos)
                        pos += 1
                    elif node in ('bytes', 'string'):
                        length, pos = parse_length(data, pos)
                        if length > len(data) - pos:
                            raise DecodeError('eof', len(data))
                        if node == 'string':
                            try:
                                data[pos:pos + length].decode('utf-8')
                            except UnicodeDecodeError:
                                raise DecodeError('utf8', pos)
                        pos += length
                    else:
                        size = int(node[1:]) // 8
                        if size > len(data) - pos:
                            raise DecodeError('eof', len(data))
                        pos += size
                    continue
                kind, arg = next(iter(node.items()))
                if kind == 'ref':
                    work.append(('decode', types[arg]))
                elif kind == 'option':
                    if pos >= len(data):
                        raise DecodeError('eof', len(data))
                    tag = data[pos]
                    if tag > 1:
                        raise DecodeError('option-tag', pos)
                    pos += 1
                    if tag:
                        work.append(('decode', arg))
                elif kind in ('struct', 'enum'):
                    if depth == 0:
                        raise DecodeError('depth', pos)
                    depth -= 1
                    work.append(('leave',))
                    if kind == 'struct':
                        work.extend(('decode', pair[1]) for pair in reversed(arg))
                    else:
                        start = pos
                        index, pos = parse_u32_from_uleb128(data, pos)
                        if index >= len(arg):
                            raise DecodeError('enum-index', start)
                        if arg[index][1] is not None:
                            work.append(('decode', arg[index][1]))
                elif kind == 'tuple':
                    work.extend(('decode', item) for item in reversed(arg))
                elif kind in ('vec', 'array'):
                    if kind == 'vec':
                        length, pos = parse_length(data, pos)
                        element = arg
                    else:
                        element, length = arg
                    if length:
                        work.append(('sequence', element, length - 1, pos))
                        work.append(('decode', element))
                elif kind == 'map':
                    length, pos = parse_length(data, pos)
                    work.append(('map', arg[0], arg[1], length, None))
        if pos != len(data):
            raise DecodeError('trailing', pos)
        return 'ok', None
    except DecodeError as exc:
        return exc.code, exc.offset


def evaluate_fixture(fixture: dict[str, Any], filename: str = '') -> list[dict[str, Any]]:
    results = []
    for case in fixture['cases']:
        actual, offset = decode_bcs(decode_hex_allowlist(case['hex']), case['type'], fixture['types'])
        status = 'mismatch' if actual != case['expect'] else ('ok' if actual == 'ok' else 'rejected_as_expected')
        results.append({'file': filename, 'id': case['id'], 'type': case['type'], 'expect': case['expect'], 'actual': actual, 'offset': offset, 'status': status, 'severity': 'error' if status == 'mismatch' else 'info', 'result': 'ok' if actual == 'ok' else f'{actual} at byte {offset}'})
    return results


def summarize(cases: list[dict[str, Any]]) -> dict[str, int]:
    return {'total': len(cases), 'ok': sum(c['status'] == 'ok' for c in cases), 'rejected_as_expected': sum(c['status'] == 'rejected_as_expected' for c in cases), 'mismatches': sum(c['status'] == 'mismatch' for c in cases)}


def format_text(cases: list[dict[str, Any]]) -> str:
    lines = []
    for case in cases:
        line = f"{case['file']}:{case['id']} {case['result']}"
        if case['status'] == 'mismatch':
            line += f" [mismatch: expected {case['expect']}]"
        lines.append(line)
    s = summarize(cases)
    lines.append(f"summary: total={s['total']} ok={s['ok']} rejected_as_expected={s['rejected_as_expected']} mismatches={s['mismatches']}")
    return '\n'.join(lines) + '\n'


def format_json(cases: list[dict[str, Any]]) -> str:
    return json.dumps({'cases': cases, 'summary': summarize(cases)}, indent=2) + '\n'
