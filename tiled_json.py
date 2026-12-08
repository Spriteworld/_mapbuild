"""Write map JSON exactly as Tiled 1.12 does.

Scripts that write a master map (build_kanto_frlg.py, build_johto_master.py) use this, and so does
the world editor (its twin is worldeditor/utils/tiledJson.js). A master then has one layout whoever
wrote it last, Tiled, the editor or a script, and a diff shows only what changed.

Tiled's writer, by nesting depth d (4 spaces of indent per level):

  - Keys are sorted (by UTF-16 code unit) and written "key":value, one per line, indented 4d+1.
    The root's first key shares the { line: { "compressionlevel":-1,
  - An object below the root starts on a new line: newline + indent + {. An empty one is {, a blank
    line, then }.
  - Array items are separated by ", ", and every width-th item (the map's width) starts a new line
    instead: ",\\n" + the array's indent. That puts tile layer data in rows.
  - Strings escape / as \\/ and every non-ASCII character as \\u00e9.
  - Numbers print as JavaScript does (Tiled's doubles: 1536, not 1536.0).

Line endings are the platform's (CRLF when Tiled runs on Windows), and Tiled 1.12 writes no newline
at the end of the file. write() keeps those of the file it replaces.

Command line, to rewrite files in Tiled's layout (their content is checked to be unchanged):

    python3 worlds/_mapbuild/tiled_json.py worlds/kanto/master/maps/kanto_inside.json ...
"""
import json
import math
import pathlib
import re
import sys

INDENT = '    '

_ESCAPES = {'"': '\\"', '\\': '\\\\', '/': '\\/', '\b': '\\b', '\f': '\\f',
            '\n': '\\n', '\r': '\\r', '\t': '\\t'}
_ESCAPE_RE = re.compile(r'["\\/\x00-\x1f\x80-\U0010ffff]')


def _escape_char(m):
    c = m.group(0)
    if c in _ESCAPES:
        return _ESCAPES[c]
    units = c.encode('utf-16-be')  # a character outside the BMP is two \\u escapes, as in Qt
    return ''.join('\\u%04x' % int.from_bytes(units[i:i + 2], 'big') for i in range(0, len(units), 2))


def _quote(s):
    return '"' + _ESCAPE_RE.sub(_escape_char, s) + '"'


def _number(v):
    if isinstance(v, int):
        return str(v)
    if not math.isfinite(v):
        return 'null'
    if v.is_integer() and abs(v) < 1e21:
        return str(int(v))
    s = repr(v)
    # JavaScript writes exponents without leading zeros: 1e-7, not 1e-07.
    return re.sub(r'e([-+])0*(\d)', r'e\1\2', s)


def _key_order(k):
    return k.encode('utf-16-be')


def _write(v, depth, wrap, out):
    if v is None:
        out.append('null')
    elif v is True:
        out.append('true')
    elif v is False:
        out.append('false')
    elif isinstance(v, str):
        out.append(_quote(v))
    elif isinstance(v, (int, float)):
        out.append(_number(v))
    elif isinstance(v, (list, tuple)):
        indent = INDENT * depth
        out.append('[')
        for i, item in enumerate(v):
            if i:
                out.append(',\n' + indent if wrap and i % wrap == 0 else ', ')
            _write(item, depth + 1, wrap, out)
        out.append(']')
    elif isinstance(v, dict):
        indent = INDENT * depth
        out.append('{' if depth == 0 else '\n' + indent + '{\n')
        for i, k in enumerate(sorted(v, key=_key_order)):
            if i:
                out.append(',\n')
            out.append(indent + ' ' + _quote(str(k)) + ':')
            _write(v[k], depth + 1, wrap, out)
        out.append('\n' + indent + '}')
    else:
        raise TypeError(f'cannot write {type(v).__name__} as JSON')


def dumps(m, eol='\n', final_newline=False):
    """The map `m` as Tiled writes it."""
    width = m.get('width') if isinstance(m, dict) else None
    wrap = width if isinstance(width, int) and not isinstance(width, bool) and width > 0 else 0
    out = []
    _write(m, 0, wrap, out)
    if final_newline:
        out.append('\n')
    text = ''.join(out)
    # Strings never hold a raw newline (they are escaped), so every \n here is a line break.
    return text if eol == '\n' else text.replace('\n', eol)


def file_layout(path):
    """(eol, final_newline) of an existing file; Tiled-on-Linux defaults for a new one."""
    path = pathlib.Path(path)
    if not path.exists():
        return '\n', False
    data = path.read_bytes()
    return ('\r\n' if b'\r\n' in data[:4000] else '\n'), data.endswith(b'\n')


def write(path, m):
    """Write map `m` to `path` in Tiled's layout, keeping the line endings the file has."""
    eol, final_newline = file_layout(path)
    # newline='' : write the \r\n as given, without Windows' Python turning \n into \r\n again.
    with open(path, 'w', encoding='ascii', newline='') as f:
        f.write(dumps(m, eol, final_newline))


def main(argv):
    if not argv:
        print(__doc__.strip().split('\n\n')[-1])
        return 1
    for name in argv:
        path = pathlib.Path(name)
        before = path.read_bytes()
        m = json.loads(before)
        write(path, m)
        after = path.read_bytes()
        if json.loads(after) != m:
            path.write_bytes(before)
            print(f'{name}: content changed when written, left as it was')
            return 1
        print(f'{name}: {"already in Tiled layout" if after == before else "rewritten in Tiled layout"}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
