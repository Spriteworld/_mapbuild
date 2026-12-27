"""
Extras stage: compile maps that live outside the world's masters (test maps
and the like) against the world's compiled tilesets.

Configured by the `extras` block of mapbuild.json, paths relative to the
project root (the folder holding worlds/):

    "extras": { "masters": "src/maps/random/master", "output": "src/maps/random" }

Every *.json in `masters` is a hand-made Tiled map drawn with the raw source
tilesets (gen3_outside, gen3_inside, rse_inside, caves, …). For each one the
stage writes `output/<same name>.json`, a copy whose tiles point at the
world's compiled tilesets instead:

  * Each source tile is matched to a compiled tile (<name>_interactables,
    _outside, _inside, _dungeons) with identical pixels and identical tile
    properties (collision, animation, …).
  * Tiles with no match go into <name>_extras.png/.json, a tileset that only
    these maps use, so the world's own tilesets never grow for test content.

Each output map lists <name>_interactables at firstgid 1 (BaseItem draws
item sprites from it) and then only the compiled tilesets it uses.

Run it after the other stages: it reads the tilesets they compile, so it
must re-run whenever they change GIDs. `update_maps.py <world>` does that.
"""

import copy
import hashlib
import json
import os
import pathlib

from . import lib

FLIP_MASK = 0xE0000000
GID_MASK = 0x1FFFFFFF
TILE = 32
EXTRAS_COLUMNS = 16

# Compiled tilesets searched for a match, in preference order.
COMPILED = ('interactables', 'outside', 'inside', 'dungeons')


def _ts_name(kind):
    return lib.interactables_name() if kind == 'interactables' else f'{lib.NAME}_{kind}'


def _extras_name():
    return f'{lib.NAME}_extras'


def _project_root():
    return lib.WORLDS_DIR.parent


# ── Tile signatures ────────────────────────────────────────────────────────

def _pixels(img, columns, tid):
    """RGBA bytes of one tile, with fully transparent pixels zeroed so that
    invisible colour data doesn't break a match."""
    x, y = (tid % columns) * TILE, (tid // columns) * TILE
    tile = img.crop((x, y, x + TILE, y + TILE))
    alpha = tile.getchannel('A')
    clear = alpha.point(lambda a: 255 if a == 0 else 0)
    from PIL import Image
    tile.paste(Image.new('RGBA', tile.size, (0, 0, 0, 0)), mask=clear)
    return tile.tobytes()


def _props_index(ts_json):
    return {t['id']: t for t in ts_json.get('tiles', [])}


def _behaviour(entry):
    """Everything about a tile entry that changes how the engine treats it,
    as a hashable value: custom properties, collision shapes, animation
    timing. Animation frame ids are tileset-local, so only durations count."""
    if not entry:
        return ()
    props = tuple(sorted((p['name'], json.dumps(p.get('value'), sort_keys=True))
                         for p in entry.get('properties', [])))
    shapes = entry.get('objectgroup', {}).get('objects', [])
    shapes = json.dumps([{k: v for k, v in o.items() if k != 'id'} for o in shapes],
                        sort_keys=True)
    anim = tuple(f['duration'] for f in entry.get('animation', []))
    return props, shapes if shapes != '[]' else '', anim, entry.get('type', '')


def _signature(img, columns, tid, entry):
    return hashlib.md5(_pixels(img, columns, tid)).hexdigest(), _behaviour(entry)


# ── Sources ────────────────────────────────────────────────────────────────

class _Tileset:
    def __init__(self, name, json_path):
        from PIL import Image
        with open(json_path) as f:
            self.json = json.load(f)
        self.name = name
        self.columns = self.json['columns']
        self.count = self.json.get('tilecount', 0)
        self.entries = _props_index(self.json)
        self.img = Image.open(lib.tileset_png_path(self.json, name)).convert('RGBA')

    def signature(self, tid):
        return _signature(self.img, self.columns, tid, self.entries.get(tid))


_sources = {}


def _source(name):
    if name not in _sources:
        path = lib.resolve_tileset_json(name)
        if not path:
            raise SystemExit(f'ERROR: cannot resolve source tileset "{name}"')
        _sources[name] = _Tileset(name, path)
    return _sources[name]


def _catalogue(map_json, map_name):
    entries = []
    for ts in map_json.get('tilesets', []):
        if 'source' not in ts:
            raise SystemExit(f'ERROR: {map_name}: embedded tileset "{ts.get("name")}" '
                             'is not supported — use an external tileset')
        name = pathlib.PurePosixPath(ts['source'].replace('\\/', '/')).stem
        src = _source(name)
        entries.append((ts['firstgid'], src))
    entries.sort(key=lambda e: e[0], reverse=True)
    return entries


# ── Stage ─────────────────────────────────────────────────────────────────

class _Extras:
    """The <name>_extras tileset being assembled from unmatched tiles."""

    def __init__(self):
        self.tiles = {}          # (source name, tid) → extras tid
        self.order = []          # [(source, tid)] in extras-tid order

    def add(self, src, tid):
        key = (src.name, tid)
        if key in self.tiles:
            return self.tiles[key]
        etid = len(self.order)
        self.tiles[key] = etid
        self.order.append((src, tid))
        # Animation frames are ids in the same source tileset; they need
        # extras slots too.
        for frame in src.entries.get(tid, {}).get('animation', []):
            self.add(src, frame['tileid'])
        return etid

    def write(self):
        from PIL import Image
        json_path = lib.TILESET_DIR / f'{_extras_name()}.json'
        png_path = lib.TILESET_DIR / f'{_extras_name()}.png'
        if not self.order:
            for p in (json_path, png_path):
                if p.exists():
                    p.unlink()
                    print(f'Removed {p.name} (no unmatched tiles)')
            return
        rows = (len(self.order) + EXTRAS_COLUMNS - 1) // EXTRAS_COLUMNS
        lib.check_image_size(png_path.name, EXTRAS_COLUMNS * TILE, rows * TILE)
        img = Image.new('RGBA', (EXTRAS_COLUMNS * TILE, rows * TILE), (0, 0, 0, 0))
        tiles = []
        for etid, (src, tid) in enumerate(self.order):
            x, y = (tid % src.columns) * TILE, (tid // src.columns) * TILE
            img.paste(src.img.crop((x, y, x + TILE, y + TILE)),
                      ((etid % EXTRAS_COLUMNS) * TILE, (etid // EXTRAS_COLUMNS) * TILE))
            entry = src.entries.get(tid)
            if entry:
                entry = copy.deepcopy(entry)
                entry['id'] = etid
                for frame in entry.get('animation', []):
                    frame['tileid'] = self.tiles[(src.name, frame['tileid'])]
                tiles.append(entry)
        img.save(png_path)
        ts = lib.load_or_init_tileset(json_path, _extras_name(), png_path.name,
                                      columns=EXTRAS_COLUMNS)
        ts.update({
            'columns': EXTRAS_COLUMNS, 'image': png_path.name,
            'imagewidth': EXTRAS_COLUMNS * TILE, 'imageheight': rows * TILE,
            'tilecount': rows * EXTRAS_COLUMNS, 'tiles': tiles,
        })
        lib.write_tileset_json(json_path, ts)
        print(f'  {png_path.name}: {len(self.order)} tiles')


def _compiled_index():
    """signature → (kind, tid) over the world's compiled tilesets, first
    match in COMPILED order wins."""
    index, tilesets = {}, {}
    for kind in COMPILED:
        path = lib.TILESET_DIR / f'{_ts_name(kind)}.json'
        if not path.exists():
            continue
        ts = _Tileset(_ts_name(kind), path)
        tilesets[kind] = ts
        for tid in range(ts.count):
            index.setdefault(ts.signature(tid), (kind, tid))
    return index, tilesets


def _walk_layers(layers):
    for layer in layers:
        yield layer
        if layer.get('type') == 'group':
            yield from _walk_layers(layer.get('layers', []))


def _compile_map(master_path, out_path, index, tilesets, extras, cache):
    with open(master_path) as f:
        m = json.load(f)
    catalogue = _catalogue(m, master_path.name)

    def resolve(gid):
        """Raw master GID → (kind, tid) in the compiled/extras tilesets."""
        for firstgid, src in catalogue:
            if gid >= firstgid:
                tid = gid - firstgid
                break
        else:
            raise SystemExit(f'ERROR: {master_path.name}: GID {gid} has no tileset')
        if tid >= src.count:
            raise SystemExit(f'ERROR: {master_path.name}: GID {gid} is past the end of {src.name}')
        key = (src.name, tid)
        if key not in cache:
            hit = index.get(src.signature(tid))
            cache[key] = hit if hit else ('extras', extras.add(src, tid))
        return cache[key]

    # Pass 1: resolve every tile so we know which tilesets the map needs.
    tile_layers = [l for l in _walk_layers(m['layers']) if l.get('type') == 'tilelayer']
    tile_objects = [o for l in _walk_layers(m['layers']) if l.get('type') == 'objectgroup'
                    for o in l.get('objects', []) if 'gid' in o]
    used = {'interactables'}
    for layer in tile_layers:
        if 'chunks' in layer or 'encoding' in layer:
            raise SystemExit(f'ERROR: {master_path.name}: layer "{layer["name"]}" uses '
                             'chunks or encoded data — save it as an uncompressed CSV/JSON map')
        for g in layer['data']:
            if g & GID_MASK:
                used.add(resolve(g & GID_MASK)[0])
    for o in tile_objects:
        used.add(resolve(o['gid'] & GID_MASK)[0])

    # Firstgids: interactables at 1, then the rest in a fixed order.
    firstgids, next_gid, ts_entries = {}, 1, []
    rel = os.path.relpath(lib.TILESET_DIR, out_path.parent).replace(os.sep, '/')
    for kind in COMPILED + ('extras',):
        if kind not in used:
            continue
        name = _extras_name() if kind == 'extras' else _ts_name(kind)
        firstgids[kind] = next_gid
        ts_entries.append({'firstgid': next_gid, 'source': f'{rel}/{name}.json'})
        next_gid += tilesets[kind].count if kind in tilesets else 0
    # Extras is last, so its size doesn't affect anyone else's firstgid.

    def remap(g):
        if not g & GID_MASK:
            return g
        kind, tid = resolve(g & GID_MASK)
        return (g & FLIP_MASK) | (firstgids[kind] + tid)

    for layer in tile_layers:
        layer['data'] = [remap(g) for g in layer['data']]
    for o in tile_objects:
        o['gid'] = remap(o['gid'])
    m['tilesets'] = ts_entries

    with open(out_path, 'w') as f:
        json.dump(m, f, indent=2)
    print(f'  {out_path.name}: tilesets {", ".join(k for k in COMPILED + ("extras",) if k in used)}')


def run():
    cfg = lib.stage_config('extras')
    if not cfg:
        print('  no "extras" block in mapbuild.json — nothing to do')
        return
    masters_dir = _project_root() / cfg['masters']
    out_dir = _project_root() / cfg['output']
    masters = sorted(masters_dir.glob('*.json'))
    if not masters:
        print(f'  no maps in {masters_dir}')
        return

    index, tilesets = _compiled_index()
    if 'interactables' not in tilesets:
        raise SystemExit(f'ERROR: {lib.interactables_name()}.json missing — run the outdoor stage first')
    extras = _Extras()
    cache = {}
    out_dir.mkdir(parents=True, exist_ok=True)
    for master in masters:
        _compile_map(master, out_dir / master.name, index, tilesets, extras, cache)
    extras.write()
    matched = sum(1 for v in cache.values() if v[0] != 'extras')
    print(f'Extras: {len(cache)} distinct source tiles, {matched} matched to compiled '
          f'tilesets, {len(cache) - matched} in {_extras_name()}')
