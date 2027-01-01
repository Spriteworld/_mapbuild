"""
Shared infrastructure for the map rebuild stages (outdoor / inside / dungeons).

Each stage reads a Tiled master map from `worlds/<world>/master/maps/`,
derives per-zone JSONs from the named regions on the master's `maps`
objectgroup, and feeds the engine's tileset PNGs from a set of source
tilesets. The plumbing for that loop — region extraction, layer wiring,
JSON skeletons, JS-index registration, GID-table I/O — is identical across
the three masters (<name>.json / <name>_inside.json / <name>_dungeons.json)
and lives here.

Call `configure(world)` before anything else: it points the path constants
below at `worlds/<world>/` and loads that world's `mapbuild.json`.

What stays per-stage:
  * The GID-assignment policy. The three masters share their split rules
    only loosely (outdoor splits gen3_outside between common + outside;
    inside inherits from outdoor and adds gen3_inside; dungeons inherits
    common+outside and adds cave_dungeon). Each stage defines its own
    `build_compact_gid_map`, `remap_data`, and PNG composer.
  * Animation handling. Only the outdoor master sources animated tiles.
"""

import json
import os
import pathlib
import re

# ── Path constants ──────────────────────────────────────────────────────────
# Set by configure(); module functions read them at call time.

# abspath, not resolve(): this folder is symlinked in as worlds/_mapbuild, and
# resolving would follow the link out to the standalone checkout, whose
# siblings aren't the worlds/ tree (_base, the world symlinks).
WORLDS_DIR  = pathlib.Path(os.path.abspath(__file__)).parent.parent   # worlds/
BASE_DIR    = WORLDS_DIR / '_base'                             # worlds/_base/
SHARED_TILESET_DIR = BASE_DIR / 'tileset'

WORLD            = None   # world folder name, e.g. 'kanto'
NAME             = None   # file-name stem of masters + tilesets, e.g. 'kanto'
PREFIX           = None   # scene-key prefix, e.g. 'Kanto'
CONFIG           = {}     # the world's mapbuild.json
WORLD_DIR        = None   # worlds/<world>/
MAPS_DIR         = None   # worlds/<world>/master/maps/   (masters + gid maps)
MASTER_TILES_DIR = None   # worlds/<world>/master/tiles/  (world-only source tilesets)
OUTPUT_DIR       = None   # worlds/<world>/maps/          (derived per-zone maps)
TILESET_DIR      = None   # worlds/<world>/tilesets/      (compiled tilesets)

CONFIG_NAME = 'mapbuild.json'


def config_path(world):
    return WORLDS_DIR / world / 'master' / 'maps' / CONFIG_NAME


def available_worlds():
    """World folders that carry a mapbuild.json."""
    return sorted(p.parent.parent.parent.name
                  for p in WORLDS_DIR.glob(f'*/master/maps/{CONFIG_NAME}'))


def configure(world):
    """Point every path constant at `worlds/<world>/` and load its config.

    mapbuild.json keys (all optional except `name` and `scenePrefix`):
      name          file-name stem: masters are <name>.json, <name>_inside.json,
                    <name>_dungeons.json; tilesets are <name>_outside etc.
      scenePrefix   prefixed onto every zone name to make its scene key
      outdoor       {offset: [x, y], nameToFile: {...}}
      inside        {nameToFile: {...}, nameToSceneKey: {...}}
      dungeons      {nameToFile: {...}, nameToSceneKey: {...}}
      extras        {masters: dir, output: dir} — hand-made maps (test maps)
                    compiled against this world's tilesets; paths relative
                    to the project root (see extras.py)
      postBuild     scripts (relative to master/maps/) run after the stages
    """
    global WORLD, NAME, PREFIX, CONFIG, WORLD_DIR, MAPS_DIR, MASTER_TILES_DIR, \
        OUTPUT_DIR, TILESET_DIR
    path = config_path(world)
    if not path.exists():
        raise FileNotFoundError(
            f'{path} not found — worlds with a map pipeline: '
            f'{", ".join(available_worlds()) or "none"}')
    with open(path) as f:
        CONFIG = json.load(f)
    WORLD            = world
    NAME             = CONFIG['name']
    PREFIX           = CONFIG['scenePrefix']
    WORLD_DIR        = WORLDS_DIR / world
    MAPS_DIR         = WORLD_DIR / 'master' / 'maps'
    MASTER_TILES_DIR = WORLD_DIR / 'master' / 'tiles'
    OUTPUT_DIR       = WORLD_DIR / 'maps'
    TILESET_DIR      = WORLD_DIR / 'tilesets'
    return CONFIG


def interactables_name():
    """Tileset name of the world's "common" tileset: <name>_interactables.

    It holds GIDs 1..common_count of every map in the world (item tiles plus
    gen3_outside tiles that interiors also use). Each world has its own, in
    TILESET_DIR, so rebuilding one world never renumbers another's tiles."""
    return f'{NAME}_interactables'


def interactables_json_path():
    return TILESET_DIR / f'{interactables_name()}.json'


def interactables_gen3_map_path():
    """gen3_outside GID → interactables GID for the item tiles; BaseItem
    reads it (registered via the world's index.js)."""
    return TILESET_DIR / f'gen3_to_{interactables_name()}.json'


def stage_config(stage):
    """The `outdoor` / `inside` / `dungeons` block of the world's config."""
    return CONFIG.get(stage, {})


def tileset_dirs():
    """Directories searched for source tilesets, in priority order."""
    return (TILESET_DIR, MASTER_TILES_DIR, SHARED_TILESET_DIR)


def resolve_tileset_json(name):
    """Find a tileset JSON by stem name, checking the world tilesets dir,
    then the world's master/tiles dir, then the shared _base tileset dir.
    Returns the path or None."""
    for d in tileset_dirs():
        path = d / f'{name}.json'
        if path.exists():
            return path
    return None


def tileset_png_path(ts_json, name=None):
    """Resolve a tileset JSON's 'image' field to an absolute PNG path.
    Tiled sometimes writes machine-specific absolute paths; fall back to
    the basename inside one of tileset_dirs().

    `name` is the tileset's filesystem stem (from the master map's source
    field) — used as final fallback when the image field doesn't match
    the actual filename."""
    raw = ts_json.get('image', '')
    basename = pathlib.PurePosixPath(raw).name
    for d in tileset_dirs():
        candidate = d / raw
        if candidate.exists():
            return candidate
        candidate = d / basename
        if candidate.exists():
            return candidate
    if name:
        for d in tileset_dirs():
            candidate = d / f'{name}.png'
            if candidate.exists():
                return candidate
    return TILESET_DIR / basename


# ── Layer scaffolding ──────────────────────────────────────────────────────

def make_layer(name, w, h, ge_char_layer=None):
    """Build a blank tilelayer dict. `ge_char_layer` adds the GridEngine
    `ge_charLayer` property when set."""
    layer = {
        'height': h, 'id': None, 'name': name,
        'opacity': 1, 'type': 'tilelayer',
        'visible': True, 'width': w, 'x': 0, 'y': 0,
        'data': [0] * (w * h),
    }
    if ge_char_layer:
        layer['properties'] = [
            {'name': 'ge_charLayer', 'type': 'string', 'value': ge_char_layer}
        ]
    return layer


def make_skeleton(w, h, layer_template, tilesets, *, scene_inside=False):
    """Build a minimal map JSON skeleton. `layer_template` is a list of
    `(name, ge_char_layer, is_objectgroup)` triples in render order. Each
    tilelayer entry produces a blank tilelayer; the single objectlayer
    entry produces a `playerSpawn` placeholder.

    `tilesets` is the per-spec tilesets array to embed. For new (skeleton)
    files this is a placeholder; the per-zone loop overwrites it on every
    run with the up-to-date `make_*_tilesets(common_count)` value.
    """
    layers = []
    for lid, (name, char_layer, is_obj) in enumerate(layer_template, start=1):
        if is_obj:
            spawn_y = (h - 2) * 32 if not scene_inside else (h // 2) * 32
            layers.append({
                'draworder': 'topdown', 'id': lid,
                'name': name, 'opacity': 1,
                'type': 'objectgroup', 'visible': True,
                'x': 0, 'y': 0,
                'objects': [{
                    'height': 32, 'id': 1, 'name': 'player',
                    'rotation': 0, 'type': 'playerSpawn',
                    'visible': True, 'width': 32,
                    'x': (w // 2) * 32, 'y': spawn_y,
                }],
            })
        else:
            layer = make_layer(name, w, h, char_layer)
            layer['id'] = lid
            layers.append(layer)
    skeleton = {
        'height': h, 'width': w,
        'tilewidth': 32, 'tileheight': 32,
        'orientation': 'orthogonal', 'renderorder': 'right-down',
        'tiledversion': '1.11.2', 'type': 'map', 'version': '1.10',
        'tilesets': tilesets,
        'layers': layers,
    }
    if scene_inside:
        skeleton.update({
            'infinite': False, 'compressionlevel': -1,
            'nextlayerid': len(layer_template) + 1,
            'nextobjectid': 2,
        })
    return skeleton


def sort_layers(layers, layer_order):
    """Re-order a layer list to match `layer_order` (list of names).
    Unknown layers go last — for a tile layer that means it renders above
    every character, so warn: it almost always means the script's
    LAYER_TEMPLATE is missing an entry (as `water` once was in the
    dungeon/inside scripts, hiding the surfing player under the water)."""
    for l in layers:
        if l['type'] == 'tilelayer' and l['name'] not in layer_order:
            print(f'  WARNING: tile layer "{l["name"]}" is not in LAYER_TEMPLATE; '
                  f'it will be drawn above everything — add it to the template')
    def key(l):
        try:
            return layer_order.index(l['name'])
        except ValueError:
            return len(layer_order)
    layers.sort(key=key)


def sync_layer_properties(layers, layer_char):
    """Ensure every tilelayer has the correct `ge_charLayer` property per
    `layer_char` ({layer_name: char_layer_value}). Call this after editing
    layer membership so character-layer tags stay aligned with the spec."""
    for layer in layers:
        if layer['type'] != 'tilelayer':
            continue
        char_layer = layer_char.get(layer['name'])
        props = [p for p in layer.get('properties', []) if p['name'] != 'ge_charLayer']
        if char_layer:
            props.append({'name': 'ge_charLayer', 'type': 'string', 'value': char_layer})
        layer['properties'] = props


# ── Master-file inspection ──────────────────────────────────────────────────

def load_master(path):
    """Read a Tiled master JSON and return (data, tilelayers_dict, interactions_objects, maps_layer, placeables_objects, scripts_objects)."""
    with open(path) as f:
        master = json.load(f)
    animate_water_layer(master, path)
    tilelayers = {l['name']: l for l in master['layers'] if l['type'] == 'tilelayer'}
    inter = next((l for l in master['layers']
                  if l['type'] == 'objectgroup' and l['name'] == 'interactions'), None)
    inter_objs = inter['objects'] if inter else []
    placeable = next((l for l in master['layers']
                      if l['type'] == 'objectgroup' and l['name'] == 'placeables'), None)
    placeable_objs = placeable['objects'] if placeable else []
    scripts = next((l for l in master['layers']
                    if l['type'] == 'objectgroup' and l['name'] == 'scripts'), None)
    scripts_objs = scripts['objects'] if scripts else []
    maps_layer = next((l for l in master['layers']
                       if l['name'] == 'maps' and l['type'] == 'objectgroup'), None)
    return master, tilelayers, inter_objs, maps_layer, placeable_objs, scripts_objs


# ── Animated water ──────────────────────────────────────────────────────────

_GID_FLAGS = 0xE0000000   # Tiled flip/rotate bits on a gid


def _tileset_tiles(ts_entry, master_path):
    """Return the per-tile list of a master tileset entry (embedded or external)."""
    if 'source' not in ts_entry:
        return ts_entry.get('tiles', [])
    # normpath, not resolve(): the world folder is a symlink, and `..` must climb
    # the path as written (worlds/<world>/…), not the link's target.
    src = pathlib.Path(os.path.normpath(os.path.abspath(
        pathlib.Path(master_path).parent / ts_entry['source'])))
    if not src.exists():
        return []
    with open(src) as f:
        return json.load(f).get('tiles', [])


def animate_water_layer(master, master_path):
    """Replace still animation frames in the master's `water` layer with the
    animated tile that plays them, in place. Returns the number replaced.

    Water painted with one frame of an animation (e.g. gen3_outside 4130, a
    frame of the animated 4129) looks right in Tiled but never animates in
    game. Only the `water` layer is touched: floor/edge tiles that reuse a
    frame on purpose are left alone. A frame shared by several animations is
    ambiguous and also left alone."""
    water = next((l for l in master['layers']
                  if l['type'] == 'tilelayer' and l['name'] == 'water'), None)
    if water is None:
        return 0
    frame_to_anim = {}
    ambiguous = set()
    for ts in master.get('tilesets', []):
        fg = ts['firstgid']
        tiles = _tileset_tiles(ts, master_path)
        animated = {t['id'] for t in tiles if t.get('animation')}
        for t in tiles:
            for fr in t.get('animation') or []:
                fid = fr['tileid']
                if fid == t['id'] or fid in animated:
                    continue
                gid = fg + fid
                if frame_to_anim.get(gid, fg + t['id']) != fg + t['id']:
                    ambiguous.add(gid)
                frame_to_anim[gid] = fg + t['id']
    for gid in ambiguous:
        frame_to_anim.pop(gid, None)
    if not frame_to_anim:
        return 0
    replaced = 0
    data = water['data']
    for i, raw in enumerate(data):
        anim = frame_to_anim.get(raw & ~_GID_FLAGS)
        if anim is not None:
            data[i] = anim | (raw & _GID_FLAGS)
            replaced += 1
    if replaced:
        print(f'  water layer: {replaced} still animation frame(s) swapped for their '
              f'animated tile — repaint them in the master to silence this')
    return replaced


def discover_firstgids(master, source_substrings):
    """Return {key: firstgid} by scanning master's tilesets array for sources
    whose `source` field contains the substring `key`. Tiled renumbers
    firstgids whenever tilesets are added/removed, so always discover
    rather than hardcode.

    `source_substrings` is a list of substrings to match, in priority order
    — each tileset is matched against the first substring that doesn't
    overlap with another substring already matched. (E.g. for `gen3_inside`
    we want to skip `gen3_outside` matches.)
    """
    found = {}
    for ts in master.get('tilesets', []):
        src = ts.get('source', '')
        for needle in source_substrings:
            if needle in src and needle not in found:
                # Don't double-match a substring whose chars overlap a longer one.
                # Example: gen3_inside vs gen3_outside — both contain "gen3_".
                # So we require an exact word-ish match by checking the next char.
                # Simpler: prefer the first source-substring whose match is
                # uniquely identifiable.
                if any(needle in other and other != needle and other in src
                       for other in source_substrings):
                    continue
                found[needle] = ts['firstgid']
                break
    return found


# ── Polygon helpers ────────────────────────────────────────────────────────

def _point_in_polygon(px, py, polygon):
    """Ray-casting point-in-polygon test.  `polygon` is a list of (x, y)
    tuples forming a closed ring (last→first edge is implicit)."""
    n = len(polygon)
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if ((yi > py) != (yj > py)) and \
           (px < (xj - xi) * (py - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def _polygon_bbox(polygon):
    """Return (min_x, min_y, max_x, max_y) for a list of (x, y) tuples."""
    xs = [p[0] for p in polygon]
    ys = [p[1] for p in polygon]
    return min(xs), min(ys), max(xs), max(ys)


def _zone_geometry(obj):
    """Derive pixel-space bounding box and optional polygon from a Tiled
    maps-layer object.  Handles rectangles, polygons, and polylines.

    Returns (x, y, width, height, polygon_or_None).
    `polygon` (when present) is a list of (px, py) tuples in absolute
    pixel coordinates forming a closed ring."""
    poly_pts = obj.get('polygon') or obj.get('polyline')
    if poly_pts:
        abs_pts = [(obj['x'] + p['x'], obj['y'] + p['y']) for p in poly_pts]
        bx0, by0, bx1, by1 = _polygon_bbox(abs_pts)
        return bx0, by0, bx1 - bx0, by1 - by0, abs_pts
    return obj['x'], obj['y'], obj['width'], obj['height'], None


# ── Tile-data extraction ────────────────────────────────────────────────────

def extract_region(data, src_w, src_h, ox, oy, dst_w, dst_h,
                   polygon=None, tw=32, th=32):
    """Extract a `dst_w`×`dst_h` rectangular region from a flat tile-data
    array of size `src_w`×`src_h` starting at tile origin `(ox, oy)`.
    Out-of-bounds reads return 0 (empty tile).

    If `polygon` is provided (list of absolute pixel (x,y) tuples), tiles
    whose center falls outside the polygon are zeroed out."""
    out = []
    for row in range(dst_h):
        for col in range(dst_w):
            sx, sy = ox + col, oy + row
            if 0 <= sx < src_w and 0 <= sy < src_h:
                tile = data[sy * src_w + sx]
            else:
                tile = 0
            if tile and polygon:
                cx = (ox + col) * tw + tw / 2
                cy = (oy + row) * th + th / 2
                if not _point_in_polygon(cx, cy, polygon):
                    tile = 0
            out.append(tile)
    return out


def build_props_index(tileset_json, source=None):
    """Return {tile_id (0-based): props_list} from a tileset JSON.

    Given the tileset's stem name as `source`, the tiles that the world's masters place only above
    the ground layer lose their ge_collide properties (see top_only_tiles)."""
    index = {tile['id']: tile['properties']
             for tile in tileset_json.get('tiles', [])
             if 'properties' in tile}
    if source is not None:
        top_only = top_only_tiles()
        for tid, props in index.items():
            if (source, tid) in top_only:
                index[tid] = [p for p in props if not p['name'].startswith('ge_collide')]
    return index


# ── Tiles above the ground layer ────────────────────────────────────────────

# Layers drawn over a character walking on the 'ground' char layer. grid-engine checks a
# character's collisions only up to its own char layer, so ge_collide here blocks nobody; the
# game's own all-layer checks (surfing, trainer sight) would still see it.
ABOVE_GROUND_LAYERS = ('middle', 'top', 'sky')

_top_only = {}


def top_only_tiles():
    """{(source tileset stem, 0-based tile id)} of the tiles that this world's masters place only
    on ABOVE_GROUND_LAYERS: roof edges, treetops, the tops of signs and furniture. The build drops
    their ge_collide properties, so a top-layer tile never collides. A tile also placed lower down
    (a floor or wall tile reused overhead) keeps its collision everywhere."""
    if NAME in _top_only:
        return _top_only[NAME]
    above, below = set(), set()
    for suffix in ('', '_inside', '_dungeons'):
        path = MAPS_DIR / f'{NAME}{suffix}.json'
        if not path.exists():
            continue
        with open(path) as f:
            master = json.load(f)
        ranges = []
        for ts in master.get('tilesets', []):
            stem = pathlib.PurePosixPath(ts.get('source', '')).stem
            ts_path = resolve_tileset_json(stem)
            if ts_path:
                with open(ts_path) as f:
                    ranges.append((ts['firstgid'], json.load(f).get('tilecount', 0), stem))
        ranges.sort(reverse=True)
        for layer in master['layers']:
            if layer['type'] != 'tilelayer':
                continue
            bucket = above if layer['name'] in ABOVE_GROUND_LAYERS else below
            for gid in set(layer['data']):
                gid &= ~_GID_FLAGS
                if not gid:
                    continue
                for first, count, stem in ranges:
                    if first <= gid < first + count:
                        bucket.add((stem, gid - first))
                        break
    _top_only[NAME] = above - below
    return _top_only[NAME]


# ── Filename / scene-key conventions ───────────────────────────────────────

def name_to_filename(name, overrides=None, *, expand_floor_suffix=False):
    """
    Derive a JSON filename from a CamelCase map name.
    `overrides` is a {camelCaseName: filename} dict for non-standard cases
    (e.g. PalletTown → pallet.json instead of pallet_town.json).
    `expand_floor_suffix` rewrites a trailing `F<digit>` to `Floor<digit>`
    for readability — used by the inside spec.
    """
    overrides = overrides or {}
    if name in overrides:
        return overrides[name]
    if expand_floor_suffix:
        name = re.sub(r'F(\d+)$', lambda m: f'Floor{m.group(1)}', name)
    snake = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', '_', name).lower()
    return snake + '.json'


# ── Per-zone wiring ─────────────────────────────────────────────────────────

def merge_interactions(master_objs, master_px_x, master_px_y, px_w, px_h,
                       polygon=None):
    """Filter master's interaction objects to those whose center falls inside
    the zone's pixel bounds (and optional polygon), returning the objects with
    localised x/y and fresh sequential ids.
    Returns (objects_list, next_object_id).

    If `polygon` is provided (list of absolute pixel (x,y) tuples) the
    point-in-polygon test replaces the rectangular bounds check."""
    objects = []
    next_id = 0
    for obj in master_objs:
        cx = obj['x'] + obj.get('width',  0) / 2
        cy = obj['y'] + obj.get('height', 0) / 2
        if polygon:
            if not _point_in_polygon(cx, cy, polygon):
                continue
        else:
            if not (master_px_x <= cx < master_px_x + px_w and
                    master_px_y <= cy < master_px_y + px_h):
                continue
        next_id += 1
        objects.append({
            **obj,
            'x':  obj['x'] - master_px_x,
            'y':  obj['y'] - master_px_y,
            'id': next_id,
        })
    return objects, next_id + 1


def get_or_create_interaction_layer(route_layers):
    """Return the 'interactions' objectgroup, appending one to `route_layers`
    if it doesn't exist."""
    inter = next((l for l in route_layers if l['type'] == 'objectgroup'), None)
    if inter is None:
        max_lid = max((l.get('id') or 0 for l in route_layers), default=0) + 1
        inter = {
            'draworder': 'topdown', 'id': max_lid,
            'name': 'interactions', 'opacity': 1,
            'type': 'objectgroup', 'visible': True,
            'x': 0, 'y': 0, 'objects': [],
        }
        route_layers.append(inter)
    return inter


def resize_route(route, dst_w, dst_h):
    """Resize all tilelayers on `route` to `dst_w`×`dst_h`, blanking the
    data arrays. No-op when dimensions already match."""
    if route['width'] == dst_w and route['height'] == dst_h:
        return False
    print(f'  resizing {route["width"]}x{route["height"]} -> {dst_w}x{dst_h}')
    route['width']  = dst_w
    route['height'] = dst_h
    for layer in route['layers']:
        if layer['type'] != 'tilelayer':
            continue
        layer['width']  = dst_w
        layer['height'] = dst_h
        layer['data']   = [0] * (dst_w * dst_h)
    return True


def tilelayer_insert_index(route_layers):
    """Return the index just before the first objectgroup, where new
    tilelayers should be inserted to keep render order correct."""
    return next(
        (i for i, l in enumerate(route_layers) if l['type'] == 'objectgroup'),
        len(route_layers)
    )


# ── Tileset I/O ─────────────────────────────────────────────────────────────

# Many devices can't load a texture taller or wider than this; the map then
# draws black.
MAX_IMAGE_SIZE = 4096

# Columns of the outside, inside and dungeons tilesets, unless they hold more tiles than fit under MAX_IMAGE_SIZE.
WIDE_COLUMNS = 32


def wide_columns(count):
    """Columns of a tileset of `count` tiles: WIDE_COLUMNS, doubled while it would be too tall."""
    columns = WIDE_COLUMNS
    while -(-count // columns) * 32 > MAX_IMAGE_SIZE and columns * 64 <= MAX_IMAGE_SIZE:
        columns *= 2
    return columns


def check_image_size(name, width, height):
    """Stop the build before it writes a tileset image too big to load."""
    if max(width, height) > MAX_IMAGE_SIZE:
        raise SystemExit(
            f'ERROR: {name} would be {width}x{height}, over the {MAX_IMAGE_SIZE}px '
            'that every device can load. Give the tileset more columns.')


def load_or_init_tileset(path, name, image, columns, *, image_width=None):
    """Return the tileset JSON at `path`, creating a fresh empty one when
    the file is missing. `columns` and the optional `image_width` set the
    initial canvas dimensions for new tilesets."""
    if path.exists():
        with open(path) as f:
            return json.load(f)
    return {
        'columns':     columns,
        'image':       image,
        'imageheight': 0,
        'imagewidth':  image_width if image_width is not None else columns * 32,
        'margin':      0,
        'name':        name,
        'spacing':     0,
        'tilecount':   0,
        'tiledversion': '1.12.1',
        'tileheight':  32,
        'tilewidth':   32,
        'tiles':       [],
        'type':        'tileset',
        'version':     '1.11',
    }


def write_tileset_json(path, ts_json):
    """Sort tile entries by id and write the tileset JSON to `path` with
    1-space indent (matching what Tiled itself emits)."""
    if 'tiles' in ts_json:
        ts_json['tiles'].sort(key=lambda t: t['id'])
    with open(path, 'w') as f:
        json.dump(ts_json, f, indent=1)
    print(f'Updated {path.name}')


def write_tileset_png(entries, source_image_path, ts_json, dst_png_path,
                       source_columns):
    """
    Compose a tileset PNG from a list of (src_tile_id, dst_tile_id) entries
    sourcing tiles from a single PNG.

    * `source_image_path` — the source PNG to crop tiles from
    * `source_columns`    — column count of the source PNG (for tile→pixel)
    * `ts_json`           — the destination tileset JSON; columns / tilewidth
                            / tileheight are read from here. imagewidth /
                            imageheight / tilecount are written back.
    * `dst_png_path`      — where to write the composed PNG
    Returns True on success, False if Pillow is missing or no entries.
    """
    try:
        from PIL import Image
    except ImportError:
        print('  WARNING: Pillow not installed — cannot rebuild PNG')
        return False
    if not entries:
        return False

    src_img = Image.open(source_image_path).convert('RGBA')
    tw   = ts_json['tilewidth']
    th   = ts_json['tileheight']
    cols = ts_json['columns']
    max_dst = max(dst for _, dst in entries)
    rows    = (max_dst // cols) + 1
    check_image_size(dst_png_path.name, cols * tw, rows * th)
    img     = Image.new('RGBA', (cols * tw, rows * th), (0, 0, 0, 0))
    for src_tid, dst_tid in entries:
        sx = (src_tid % source_columns) * tw
        sy = (src_tid // source_columns) * th
        dx = (dst_tid % cols)            * tw
        dy = (dst_tid // cols)           * th
        img.paste(src_img.crop((sx, sy, sx + tw, sy + th)), (dx, dy))
    img.save(dst_png_path)
    ts_json['imagewidth']  = cols * tw
    ts_json['imageheight'] = rows * th
    grid_count = cols * rows
    max_tile_id = max((t['id'] for t in ts_json.get('tiles', [])), default=-1)
    ts_json['tilecount'] = max(grid_count, max_tile_id + 1)
    print(f'  rebuilt {dst_png_path.name} ({len(entries)} tiles, {cols}x{rows} grid)')
    return True


# ── JS source-file registration ────────────────────────────────────────────

def js_insert_after_last(content, pattern, new_line):
    """Insert `new_line` after the last line in `content` matching `pattern`.
    Returns (new_content, True) on success, (content, False) if no anchor
    line was found."""
    lines    = content.splitlines(keepends=True)
    last_idx = -1
    for i, line in enumerate(lines):
        if re.search(pattern, line):
            last_idx = i
    if last_idx == -1:
        return content, False
    lines.insert(last_idx + 1, new_line + '\n')
    return ''.join(lines), True


def ensure_scene_file(scene_key, fname, *, inside=False, world_prefix=None):
    """Create `worlds/<world>/scenes/{scene_key}.js` if missing. Inside
    scenes get an `inside: true` constructor flag.

    Migration: when `world_prefix` is set and a legacy scene file exists at
    the un-prefixed name (`{scene_key.removeprefix(world_prefix)}.js`), the
    file is renamed on disk and its `mapName` / `map` references are rewritten
    to use the new prefixed scene_key + map_var.
    """
    new_path = WORLD_DIR / 'scenes' / f'{scene_key}.js'
    if new_path.exists():
        return False

    if world_prefix and scene_key.startswith(world_prefix) and scene_key != world_prefix:
        legacy_scene_key = scene_key[len(world_prefix):]
        legacy_path      = WORLD_DIR / 'scenes' / f'{legacy_scene_key}.js'
        if legacy_path.exists():
            old_content = legacy_path.read_text(encoding='utf-8')
            legacy_var  = legacy_scene_key + 'Map'
            new_var     = scene_key + 'Map'
            new_content = re.sub(
                r'\b' + re.escape(legacy_var) + r'\b', new_var, old_content,
            ).replace(
                f"mapName: '{legacy_scene_key}'", f"mapName: '{scene_key}'",
            )
            new_path.write_text(new_content, encoding='utf-8')
            legacy_path.unlink()
            print(f'  renamed scene file {legacy_path.name} -> {new_path.name}')
            return True

    map_var = scene_key + 'Map'
    inside_line = "      inside: true,\n" if inside else ""
    content = (
        f"import {{ GameMap }} from '@Objects';\n"
        f"import {map_var} from '../maps/{fname}';\n"
        f"\n"
        f"export default class extends GameMap {{\n"
        f"  constructor() {{\n"
        f"    super({{\n"
        f"      mapName: '{scene_key}',\n"
        f"      map: {map_var},\n"
        f"{inside_line}"
        f"      active: false,\n"
        f"      visible: false,\n"
        f"    }});\n"
        f"  }}\n"
        f"\n"
        f"  preload() {{\n"
        f"    this.preloadMap();\n"
        f"  }}\n"
        f"\n"
        f"  create() {{\n"
        f"    this.loadMap();\n"
        f"    this.createCharacters();\n"
        f"  }}\n"
        f"\n"
        f"  update(time, delta) {{\n"
        f"    this.updateCharacters(time, delta);\n"
        f"  }}\n"
        f"}}\n"
    )
    new_path.write_text(content, encoding='utf-8')
    print(f'  created scene {new_path.name}')
    return True


def ensure_maps_index(scene_key, fname, inside=False, *, world_prefix=None):
    """Register a map in `worlds/<world>/index.js`.

    Migration: any existing `import OLDMap from './maps/{fname}'` whose var
    differs from the new `{scene_key}Map` is renamed (import + named export +
    MAP_REGISTRY value). MAP_REGISTRY keys and WORLD_MAP_KEYS values that
    pointed at the legacy scene_key are rewritten to the new scene_key.

    `inside=True` marks indoor/dungeon scenes so they are NOT added to
    `WORLD_MAP_KEYS` — that dict is strictly for maps listed in
    `<name>.world`, and the world scene's merge step strips warps targeting
    anything in it.
    """
    path    = WORLD_DIR / 'index.js'
    content = path.read_text(encoding='utf-8')
    map_var = scene_key + 'Map'
    changed = False

    # ── Migration: rename legacy import + downstream references ────────────
    m = re.search(
        r"import (\w+) from " + re.escape(f"'./maps/{fname}'"), content,
    )
    if m and m.group(1) != map_var:
        legacy_var = m.group(1)
        # Rename the import line
        content = content.replace(
            f"import {legacy_var} from './maps/{fname}'",
            f"import {map_var} from './maps/{fname}'",
        )
        # Rename standalone occurrences of legacy_var (named export entry,
        # any MAP_REGISTRY value reference). Word-boundary regex avoids
        # touching substrings like `LegacyVarSuffix`.
        content = re.sub(
            r'\b' + re.escape(legacy_var) + r'\b', map_var, content,
        )
        changed = True
        print(f'  maps/index.js: renamed {legacy_var} -> {map_var}')

        # MAP_REGISTRY: line is now `'OldKey': map_var,` — rename key.
        reg_m = re.search(
            r"'(\w+)'(\s*:\s*)" + re.escape(map_var) + r"\b", content,
        )
        if reg_m and reg_m.group(1) != scene_key:
            old_key = reg_m.group(1)
            spacing = reg_m.group(2)
            content = content.replace(
                f"'{old_key}'{spacing}{map_var}",
                f"'{scene_key}'{spacing}{map_var}", 1,
            )
            print(f"  maps/index.js: renamed MAP_REGISTRY key '{old_key}' -> '{scene_key}'")

        # WORLD_MAP_KEYS: rename value if line `'{fname}': '{old_value}'` exists.
        wmk_m = re.search(
            r"'" + re.escape(fname) + r"'(\s*:\s*)'(\w+)'", content,
        )
        if wmk_m and wmk_m.group(2) != scene_key:
            old_value = wmk_m.group(2)
            spacing   = wmk_m.group(1)
            content = content.replace(
                f"'{fname}'{spacing}'{old_value}'",
                f"'{fname}'{spacing}'{scene_key}'", 1,
            )
            print(f"  maps/index.js: renamed WORLD_MAP_KEYS '{fname}' value '{old_value}' -> '{scene_key}'")

    # ── Add-if-missing ────────────────────────────────────────────────────
    file_already_imported = f"'./maps/{fname}'" in content

    if not file_already_imported and f"import {map_var} from" not in content:
        content, ok = js_insert_after_last(
            content,
            r"import \w+Map from '\./maps/[^']+\.json';",
            f"import {map_var} from './maps/{fname}';"
        )
        if ok:
            changed = True
            print(f'  maps/index.js: added import {map_var}')
        else:
            print(f'  maps/index.js: WARNING — could not find anchor for import {map_var}')

    # WORLD_MAP_KEYS — outdoor maps only. Indoor/dungeon scenes must NOT
    # appear here; the world scene's _buildWorldTilemap drops every warp whose
    # target is in this set, so adding an indoor scene silently breaks
    # every door-entry warp targeting it.
    if not inside and f"'{fname}'" not in content:
        pad = ' ' * max(1, 20 - len(fname))
        content, ok = js_insert_after_last(
            content,
            r"    '[^']+\.json'\s*:\s*'[^']+',?",
            f"    '{fname}':{pad}'{scene_key}',"
        )
        if ok:
            changed = True
            print(f"  maps/index.js: added WORLD_MAP_KEYS '{fname}'")
        else:
            print(f"  maps/index.js: WARNING — could not find anchor for WORLD_MAP_KEYS '{fname}'")

    # Legacy named-export list; the world index.js registers maps through
    # registerWorld({maps}) instead and has no `export {` block.
    if re.search(r'^export \{', content, re.MULTILINE) and \
            not re.search(r'\b' + re.escape(map_var) + r'\b\s*,', content):
        content, ok = js_insert_after_last(
            content,
            r'^\s{4}[A-Z]\w+Map,?\s*$',
            f'    {map_var},'
        )
        if ok:
            changed = True
            print(f'  maps/index.js: added named export {map_var}')
        else:
            print(f'  maps/index.js: WARNING — could not find anchor for named export {map_var}')

    if f"'{scene_key}':" not in content:
        pad = ' ' * max(1, 12 - len(scene_key))
        content, ok = js_insert_after_last(
            content,
            r"    '[^']+':\s+\w+Map,",
            f"    '{scene_key}':{pad}{map_var},"
        )
        if ok:
            changed = True
            print(f"  maps/index.js: added MAP_REGISTRY '{scene_key}'")
        else:
            print(f"  maps/index.js: WARNING — could not find anchor for MAP_REGISTRY '{scene_key}'")

    # Indoor/dungeon scenes are listed for the debug screen's warp menu.
    if inside and f"'{scene_key}'," not in content:
        content, ok = js_insert_after_last(
            content,
            r"^ {4}'\w+',\s*$",
            f"    '{scene_key}',"
        )
        if ok:
            changed = True
            print(f"  maps/index.js: added insideMapSceneKeys '{scene_key}'")
        else:
            print(f"  maps/index.js: WARNING — could not find anchor for insideMapSceneKeys '{scene_key}'")

    if changed:
        path.write_text(content, encoding='utf-8')
    return changed


def ensure_scenes_index(scene_key, *, world_prefix=None):
    """Register a scene class in `worlds/<world>/index.js`.

    Migration: when `world_prefix` is set, a script-generated legacy import
    matching `import {legacy} from './scenes/{legacy}.js';`
    (where `legacy = scene_key.removeprefix(world_prefix)`) is rewritten
    in-place. The export-list entry is also renamed.
    Hand-edited imports (e.g. `import {{default as X}} from ...`) are left
    alone — only entries that match the script's exact emitted shape migrate.
    """
    path    = WORLD_DIR / 'index.js'
    content = path.read_text(encoding='utf-8')
    changed = False

    if world_prefix and scene_key.startswith(world_prefix) and scene_key != world_prefix:
        legacy_scene_key = scene_key[len(world_prefix):]
        legacy_import    = (
            f"import {legacy_scene_key} from "
            f"'./scenes/{legacy_scene_key}.js';"
        )
        if legacy_import in content:
            new_import = (
                f"import {scene_key} from "
                f"'./scenes/{scene_key}.js';"
            )
            content = content.replace(legacy_import, new_import)
            content = re.sub(
                r'^(\s+)' + re.escape(legacy_scene_key) + r',\s*$',
                lambda m, s=scene_key: m.group(1) + s + ',',
                content, flags=re.MULTILINE,
            )
            changed = True
            print(f'  scenes/index.js: renamed {legacy_scene_key} -> {scene_key}')

    if f"import {scene_key} from" not in content:
        content, ok = js_insert_after_last(
            content,
            r"import \w+ from '\./scenes/[^']+\.js';",
            f"import {scene_key} from './scenes/{scene_key}.js';"
        )
        if ok:
            changed = True
            print(f'  scenes/index.js: added import {scene_key}')
        else:
            print(f'  scenes/index.js: WARNING — could not find anchor for import {scene_key}')

    if not re.search(r'\b' + re.escape(scene_key) + r'\b\s*,', content):
        content, ok = js_insert_after_last(
            content,
            r'^ {2,4}[A-Z][A-Za-z0-9_]+,\s*$',
            f'    {scene_key},'
        )
        if ok:
            changed = True
            print(f'  scenes/index.js: added export {scene_key}')
        else:
            print(f'  scenes/index.js: WARNING — could not find anchor for export {scene_key}')

    if changed:
        path.write_text(content, encoding='utf-8')
    return changed


# ── Per-zone driver ─────────────────────────────────────────────────────────

def iter_zones(maps_layer, *, name_to_file_overrides=None,
                expand_floor_suffix=False):
    """
    Yield each named region from a master's `maps` objectgroup as a
    Zone-shaped dict. Caller is responsible for the per-zone tile/object
    sync — this just centralises filename derivation, scene-key extraction,
    and the maps-object property pass-through.

    Supports rectangle, polygon, and polyline zone shapes.  For non-rect
    shapes the bounding box is computed from the vertices; the original
    polygon is passed through so callers can mask tiles and objects.

    Yields dicts with keys:
      name        — CamelCase scene key (object's `name`)
      fname       — derived filename, e.g. "pallet.json"
      x, y        — pixel origin of the bounding box
      width, height — pixel size of the bounding box
      polygon     — list of absolute (px, py) tuples, or None for rects
      properties  — list of Tiled custom properties on the maps-layer object
    """
    if not maps_layer:
        return
    for obj in maps_layer['objects']:
        if not obj.get('name'):
            continue
        fname = name_to_filename(
            obj['name'], name_to_file_overrides,
            expand_floor_suffix=expand_floor_suffix,
        )
        x, y, w, h, polygon = _zone_geometry(obj)
        yield {
            'name':       obj['name'],
            'fname':      fname,
            'x':          x,
            'y':          y,
            'width':      w,
            'height':     h,
            'polygon':    polygon,
            'properties': obj.get('properties', []),
        }
