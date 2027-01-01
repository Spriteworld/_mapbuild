# world-mapbuild

The Spriteworld map pipeline. It turns a world's hand-edited Tiled **master maps** into the per-zone maps and the
compact tilesets the game loads.

Every world shares this one copy of the code. A world opts in with a `mapbuild.json` config file and has no
pipeline code of its own.

## Where it lives

This repo is checked out as a git submodule at `worlds/_mapbuild/`, next to the worlds it builds. It is used by
the character project and by the world editor:

```
worlds/
├── _base/        # world-base: shared assets; the source tilesets are in _base/tileset/
├── _mapbuild/    # this repo
├── kanto/        # world-kanto
│   ├── master/maps/   # masters + mapbuild.json + GID maps   (input)
│   ├── master/tiles/  # source tilesets only this world uses  (input)
│   ├── maps/          # per-zone maps                          (output)
│   ├── tilesets/      # compiled tilesets                      (output)
│   ├── scenes/        # Phaser scene stubs for new zones       (output)
│   └── index.js       # new maps / scenes registered here      (output)
└── …
```

Paths are resolved from this folder's location:
- `worlds/` is the parent of this folder;
- the project root is the parent of `worlds/`;
- `_base` is expected at `worlds/_base`.

The folder must therefore be named `_mapbuild`, because `update_maps.py` imports it as the `_mapbuild` package.

```bash
git submodule add git@github.com:Spriteworld/world-mapbuild.git worlds/_mapbuild
git submodule update --init          # after cloning a project that has it
```

## Requirements

- Python 3 (developed and run on 3.11).
- [Pillow](https://pypi.org/project/Pillow/), from `requirements.txt`: `pip install -r worlds/_mapbuild/requirements.txt`.
  Pillow composes the tileset PNGs. Without it the run still exits 0, but the PNGs are left unchanged.
- The world editor's Windows build bundles its own Python with these packages installed
  (`worldeditor/scripts/fetch-python.mjs`).

## Running it

Run it from the project root (the folder that contains `worlds/`):

```bash
python3 worlds/_mapbuild/update_maps.py kanto                  # all stages, then postBuild
python3 worlds/_mapbuild/update_maps.py kanto inside           # one stage
python3 worlds/_mapbuild/update_maps.py kanto outdoor dungeons # several stages, always run in pipeline order
python3 worlds/_mapbuild/update_maps.py kanto extras           # only recompile the extra (test) maps
python3 worlds/_mapbuild/update_maps.py kanto --no-post        # skip the world's postBuild scripts
python3 worlds/_mapbuild/update_maps.py --list                 # worlds that have a mapbuild.json
```

The pipeline also runs from these places:
- In character, `npm run maps -- <world>` does the same.
- `npm run dev` rebuilds a master's stage when Tiled saves it.
- The world editor's Save runs the full pipeline for the world being edited.

The exit status is:
- `0` when the run succeeds;
- `1` when the world has no `mapbuild.json`;
- `2` when no world is given;
- the failing script's exit code when a postBuild script fails.

## Stages

Stages always run in this order, whichever ones you ask for:

| Stage | Module | Reads | Writes |
|---|---|---|---|
| outdoor | `outdoor.py` | `<name>.json` | Outdoor zone maps, `<name>.world`, the `<name>_interactables` and `<name>_outside` tilesets, `gen3_to_<name>_interactables.json`, `gid_map.json` |
| inside | `inside.py` | `<name>_inside.json`, `gid_map.json` | Interior maps, the `<name>_inside` tileset, `inside_gid_map.json` |
| dungeons | `dungeons.py` | `<name>_dungeons.json`, `gid_map.json` | Dungeon maps, the `<name>_dungeons` tileset, `dungeon_gid_map.json` |
| townmap | `townmap.py` | `<name>.json`, `<name>_dungeons.json`, the source tilesets | `townmap/<name>.png`, `townmap/<name>.json`, `townmap/town_map.txt` (see [Town map](#town-map)) |
| extras | `extras.py` | The maps in `extras.masters`, plus the compiled tilesets | `extras.output/*.json`, and the `<name>_extras` tileset |

The order matters:
- **outdoor** runs first because it writes `gid_map.json`, including `common_count`, and inside and dungeons read it.
- **townmap** reads only masters, so its place doesn't matter; it skips itself when its inputs haven't changed.
- **extras** runs last because it matches tiles against the tilesets the other three stages compile.

A stage is skipped if its master file doesn't exist. The extras stage is also skipped if `mapbuild.json` has no
`extras` block.

Each of the outdoor, inside and dungeons stages:
1. Reads its master. Source tilesets are found automatically from the master's `tilesets` array.
2. Cuts each named rectangle or polygon in the master's `maps` object layer into its own zone file. A file that
   doesn't exist yet is created from the standard layer skeleton, and one whose size changed is resized.
3. Remaps source tile GIDs to compact world GIDs. The assignments are kept in the GID map files, so tile ids stay
   the same from run to run.
4. Copies interaction objects into each zone, matched by position and name.
5. Rebuilds the compiled tileset JSON and PNG, cropping pixels from the source sheets. Only tiles placed in a master
   are compiled. The outside, inside and dungeons images are 32 tiles wide (`WIDE_COLUMNS` in `lib.py`; 64 when 32 would make the image too tall), and the build stops
   if any compiled image would be over 4096px either way, since many devices can't load a bigger one.
6. Creates a Phaser scene stub under `scenes/` for each new zone, and registers the new map and scene in the
   world's `index.js`.

### Tilesets

Source tilesets are looked up in this order:
1. `worlds/<world>/tilesets/`
2. `worlds/<world>/master/tiles/`
3. `worlds/_base/tileset/` (shared sheets such as `gen3_outside` and `gen3_inside`)

Each world gets its own "common" tileset, `<name>_interactables`. It holds GIDs `1..common_count` of every map in the
world: the item tiles, plus the `gen3_outside` tiles that interiors also use. Because of this, rebuilding one world
never renumbers another world's tiles.

### Extras

The extras stage compiles hand-made maps that aren't part of any master, such as character's random test maps. Each
of their tiles is matched against the world's compiled tilesets, checked in this order:
1. `_interactables`
2. `_outside`
3. `_inside`
4. `_dungeons`

A match needs identical pixels and identical behaviour (properties, collision and animation). A matched tile is
reused. Any other tile goes into `<name>_extras`, so test content never makes the world's real tilesets bigger.

Extras masters must:
- use external tilesets;
- store layer data uncompressed (CSV or a JSON array).

## Town map

The townmap stage draws a region map in the style of Pokémon Essentials' Town Map (`mapRegion0.png` and
`PBS/town_map.txt`), by rule from the outdoor master instead of by hand:

- **Terrain.** Each master tile is classed by the tile seen from above: water (the `water` layer or a `sw_water`
  tile, even one that shows nothing), rock (tan or brown tiles: mountains and cliffs), trees (green tiles with
  `ge_collide`) or land. A bridge is drawn as the water under it, with its route's line on top: any strip of a
  route's land at most two squares across with water on both sides and at least three squares long, such as Kanto's
  Cycling Road (it is still walkable ground for connections; towns are never bridges). Tiles outside
  every zone continue the terrain at the nearest zone edge for up to `landMargin` squares, so a harbour town stays
  in the sea and land runs a little past the map's outer zones, even past the master's own edge. Where a zone's land
  runs into the master's edge (Kanto's Route 22 and Route 23 in the west), the world goes on: that land carries on to
  the canvas's edge as one ground. Further out, gaps that reach the canvas's edge become sea, and elsewhere half a
  square of sea rings the canvas. On the outer coast, inlets up to twice `coastSmooth` squares across are filled in,
  so no bay of sea appears where the world has only empty ground between two zones. Water a zone's own sea runs on
  into, such as a harbour mouth, is kept. Every coast drawn outside the zones, Vermilion's harbour included, is then
  rounded. Enclosed gaps between zones vote cell by cell: each looks along eight compass lines to the first
  terrain it meets. A cell becomes water if most lines meet water, or if two opposite lines do (the strait between
  Vermilion's harbour and the western sea). Land made up this way is not one flat ground: it is grass, forest and
  mountain in patches about a square across, in the shares the real land nearby has (so more mountains near Mt Moon,
  more forest by a wooded route). Within about a square of real land it blends into the real land's nearest
  terrain, so a mountain range or forest edge runs on into it instead of stopping at the zone's edge. The patches are
  fixed to the world, so a rebuild draws them the same. The grid is sampled down, smoothed and shaded with
  Essentials' palette: shore bands, coast, foothills and mountain elevation bands.
- **Zones.** Each zone in the `maps` layer is a town (its name matches `townPattern`), a route, or a sea route (under
  10% of its open ground walkable). The canvas is a grid of squares, `tilesPerSquare` tiles each, fitted round the
  zones. Each square belongs to the zone with the most tiles in it.
- **Connections.** Two zones connect where the player can walk or surf across their border, using the engine's
  collision rules, or where both warp into the same building (a gatehouse) and their shapes touch. A border that
  can be crossed on foot anywhere, such as a bridge over a river, counts as a land connection. Two crossings are
  not roads and are dropped. One is two land zones that meet only over water, when the player can walk between
  them in three steps another way. The other is two routes that meet beside a town they both lead into, where
  their corners overlap at the town's edge.
- **Lines.** Each route is drawn as a line between its two far ends, running the way its connections spread (a
  short route between two towns side by side runs across, however its zone is drawn; a route with one connection
  runs from it into the zone, straight on from where the connection crosses, so Lake of Rage runs on up from Route
  43 rather than across it in a T), along the row (or column) where most of its walkable ground is, so a route's path is drawn rather than a lake beside it. A town the
  route leads into pulls the line onto the town's row. Connections join the lines, ending in line with each other
  where possible. Lines prefer open ground and straight runs, follow lines already drawn rather
  than running beside them, and short loops are cut. Line ends that run past the route's last junction are
  trimmed. Dead-end routes keep their line away from their connection, cut back to the junction on the near side (no stub
  past where Route 27 meets Route 26). A dead end keeps at least two squares of line; a route joining others may
  shrink to the one square its neighbours' line runs through. A route that connects to nothing (an outside area
  reached only by a warp, such as Johto's Ruins of Alph) draws none. Every town
  is drawn as a block of the same size (`townSize`, one square by default), and every city (its name matches
  `cityPattern`, such as Saffron City) as a bigger one (`citySize`, two by two). Each block sits on the squares the
  town covers most. Cities are placed first, and no block overlaps another. Two towns one route joins whose blocks
  just miss each other's column (or row) are put in line, one moved a square, so the route between them is straight:
  Cinnabar under Pallet, Celadon beside Saffron. A town moves only onto free squares, keeping at least half its cover,
  and never puts another pair out of line. Every square of a block is a point
  named after its town in `town_map.txt`.
  Sea routes are drawn as roads with a blue core.
- **Markers.** A place is a dungeons-master scene, or an inside-master scene with wild encounters, such as a power
  plant. A warp into a place, directly or through one building (a forest's gatehouse), marks it. Each place gets
  one marker for each group of entrances close together (within three squares): Mt Moon's floors are one place, and
  Safari Zone's areas are one place, while Diglett's Cave, with mouths on Route 2 and Route 11, is marked at both,
  below Pewter and beside Vermilion. A place whose entrance is inside a town's zone goes on the square beside the town's block
  nearest that entrance, on water if the entrance is out on the water (a ship at a dock), else on land or on the
  town's road, a side of the block before a corner: Safari Zone sits beside Fuchsia, Cerulean Cave beside Cerulean,
  the S.S. Anne in Vermilion's harbour, and Pokémon Mansion on Cinnabar's sea route, the island being too small to
  hold a square of land. A marker on water
  never counts as crowding the road. Otherwise the marker goes on the nearest road within `landmarkReach` squares (a cave on
  its route, Seafoam Islands on its sea route), or on the entrance itself when no road is that close. Markers never
  go on a town's block or on another marker. Where two places share a stretch of
  road, the one whose entrance is nearer the road keeps it, and the other goes beside the road at its own entrance:
  Rock Tunnel is on Route 10, and Power Plant is just off it. A place named in `markerSides` goes on that side of
  the road rather than beside its entrance: Kanto sets Power Plant east of Route 10, as the games draw it, though its
  doors in the master are west of the road.

`townmap/<name>.json` has the grid geometry (`origin` is the master tile at the top-left of square (0, 0)), every
zone's kind, label, scene key, `cell` box (master tiles `[x, y, w, h]`), squares, line and connections, one point per
square, and the landmarks. A zone's `line` is its part of the lines drawn: segments `[x0, y0, x1, y1]` between square
centres, in squares, a segment running on into another zone stopping halfway, at the border (the Pokédex's AREA page
traces a route's line with them, as its squares cover far more than the line). `scenePrefix` is the scene-key prefix of the world's maps (`Kanto`), which matches a dungeon floor
to its landmark (`KantoMtMoonBF2` → `MtMoon`). A game-side Town Map or Fly screen needs only this file and the PNG;
the game's Town Map (`character/src/scenes/misc/TownMap.js`) uses both. `town_map.txt` has the same points in Essentials' PBS format.
The outputs go in `townmap/`, not `maps/`, because the world editor lists every `.json` in `maps/` as a map.

Run it on its own with `python3 worlds/_mapbuild/townmap.py kanto [--force]`. For a master without a
`mapbuild.json`, use `python3 worlds/_mapbuild/townmap.py --master <master.json> --out <folder> [--prefix Johto]
[--config <townmap.json>]`. The `--config` file holds the same keys as a `townmap` block. Johto keeps its file at
`worlds/world-johto/master/townmap.json`, outside `maps/`.
Configure it with an optional `townmap` block in `mapbuild.json`:

```json
"townmap": {
  "name": "Kanto",
  "grid": [60, 40], "squareSize": 16, "pixelScale": 2,
  "tilesPerSquare": null, "minTilesPerSquare": 8, "margin": 2, "zoom": 1.1,
  "townPattern": "(Town|City|Village|Island|Plateau)",
  "seaRoutes": "road", "townSize": [1, 1], "cityPattern": "City$", "citySize": [2, 2], "landMargin": 2, "coastSmooth": 4,
  "zones": { "IndigoPlateau_Exterior": { "label": "Indigo Plateau" }, "SecretGarden": { "kind": "hidden" } },
  "links": [ { "from": "Route34", "to": "AzaleaTown", "via": "IlexForest" } ]
}
```

| Key | Default | Meaning |
|---|---|---|
| `name` | the world name | The region name in `town_map.txt` and the JSON |
| `grid` | `[60, 40]` | Canvas size in squares: 960×640 px at 16 px a square, twice the detail of Essentials' own 30×20 (480×320) |
| `squareSize`, `pixelScale` | `16`, `2` | Pixels per square, and per art pixel |
| `tilesPerSquare` | `null` | Master tiles per square. `null` fits every zone inside `margin` squares of sea, but no closer than `minTilesPerSquare` (default `8`), then applies `zoom`. `margin` defaults to `2` |
| `zoom` | `1.1` | Zoom-out factor on the tight fit: tiles per square are the fit times this, so above 1 shows more land and sea round the world. A fit already rounded out that far is not zoomed out more. Ignored when `tilesPerSquare` is set |
| `townPattern` | see above | Regex: zones whose name matches are towns |
| `seaRoutes` | `"road"` | `"road"` (a road with a blue core), `"dashed"` or `"none"` |
| `townSize` | `[1, 1]` | Squares every town's block covers, so all towns are the same size |
| `cityPattern` | `"City$"` | Regex: towns whose name matches are cities; `""` makes every town a town |
| `citySize` | `[2, 2]` | Squares every city's block covers |
| `landMargin` | `2` | Squares of land drawn past the zones before open void turns to sea |
| `coastSmooth` | `4` | Squares: the outer coast fills in inlets up to twice this wide and rounds its corners; `0` turns it off |
| `zones` | `{}` | Per zone: `kind` (`town`, `route`, `sea` or `hidden`), `label`, and `rock` (`true` draws its land as mountain) |
| `landmarkReach` | `2.0` | How many squares a marker may move from its entrance to sit on a road |
| `townOnFoot` | `false` | Puts a town's block where most of it can be walked on, not where its zone covers most (an island town in a zone that is mostly sea) |
| `markerSides` | `{}` | `{ "<Place>": "north\|south\|east\|west" }`: a place crowded off the road goes on that side of it |
| `exclude` | `[]` | Zones left off the map, such as islands the games draw on a map of their own. They are listed in the JSON's `away` (`name`, `label`, `scene`, `cell`), so the game can still name them; the player has no marker there and can't fly from there |
| `links` | `[]` | Connections through a map the master doesn't hold, such as a forest built as its own scene: `from` and `to` zones, an optional `via` place that gets a marker on the line, and `sea: true` for a sea route |

## mapbuild.json

The file goes in `worlds/<world>/master/maps/mapbuild.json`. Only `name` and `scenePrefix` are required.

```json
{
  "name": "kanto",
  "scenePrefix": "Kanto",
  "outdoor":  { "offset": [2592, 7616], "nameToFile": { "PalletTown": "pallet.json" } },
  "inside":   { "nameToFile": {}, "nameToSceneKey": { "ProfLab": "ProfessorLab" } },
  "dungeons": { "nameToFile": {}, "nameToSceneKey": {} },
  "extras":   { "masters": "src/maps/random/master", "output": "src/maps/random" },
  "postBuild": ["export_scripts.py"]
}
```

| Key | Meaning |
|---|---|
| `name` | The file-name stem. Masters are `<name>.json`, `<name>_inside.json` and `<name>_dungeons.json`. It also names the tilesets (`<name>_outside` and so on) and `<name>.world` |
| `scenePrefix` | Added to the front of every zone name to make its scene key (`Route1` → `KantoRoute1`), so different worlds can reuse zone names |
| `outdoor.offset` | The master pixel position of the world origin `(0, 0)`: `master_pixel = world_pixel + offset`. Work it out from a warp whose target position you know (see the docstring in `outdoor.py`) |
| `outdoor.tilesFrom` | Optional. A JSON file in `master/maps/` whose `tiles` list names tiles (`<tileset>:<id>`) the world draws in code, so the tileset has them though no map shows them. Hoenn's `edges.json` |
| `*.nameToFile` | Zone name → output file name, for zones whose file name isn't the snake_case of the zone name |
| `*.nameToSceneKey` | Zone name → scene key (before the prefix is added), for maps registered under a different name |
| `extras` | Optional. `masters` is a folder of hand-made Tiled maps and `output` is where their compiled copies go. Both paths are relative to the project root |
| `townmap` | Optional. Settings for the town map stage: see [Town map](#town-map) |
| `postBuild` | Scripts in `master/maps/`, run in that folder with the same Python after the stages. `--no-post` skips them |

## Adding a world

1. Create `worlds/<world>/` and its `index.js`.
2. In Tiled, draw `master/maps/<name>.json` with the source tilesets as the paint source. Add `<name>_inside.json` and
   `<name>_dungeons.json` if the world needs them.
3. Give each master an object layer named `maps`, with a named rectangle or polygon for every zone.
4. Write `master/maps/mapbuild.json`.
5. Run `python3 worlds/_mapbuild/update_maps.py <world>`.

Commit the GID map files (`gid_map.json`, `inside_gid_map.json` and `dungeon_gid_map.json`) together with the
world's output. Without them, the next run can assign different tile ids.

## Files

| File | What it is |
|---|---|
| `update_maps.py` | The command-line entry point. It parses the arguments, calls `lib.configure(world)` and runs the stages and postBuild scripts |
| `lib.py` | Shared code: `configure()` and the path constants, tileset lookup, zone slicing, layer skeletons and ordering, merging interactions, and registering maps in `index.js` |
| `outdoor.py`, `inside.py`, `dungeons.py`, `extras.py` | The four map stages, each with a `run()` function. Each module's docstring explains its GID policy in detail |
| `townmap.py` | The town map stage (`run()`), which can also be run on its own (see [Town map](#town-map)) |
| `tiled_json.py` | Writes map JSON in exactly the layout Tiled 1.12 uses, so a diff shows only real changes. World scripts that write masters use it, and its JavaScript twin is the world editor's `utils/tiledJson.js`. Run on its own, it rewrites files into Tiled's layout after checking that their content doesn't change: `python3 worlds/_mapbuild/tiled_json.py <file>...` |
| `zones.py` | Encounter-zone shapes: turns a patch of tiles (tall grass, water) into `encounters` objects that cover it exactly, one rectangle or a traced polygon. The scripts that generate masters from a decomp (`build_kanto_frlg.py`, `build_johto_master.py`) use it |
| `requirements.txt` | Python dependencies (Pillow) |

## Rules

- Never edit the outputs (`maps/`, `tilesets/`, `townmap/`, or the files in `extras.output`) by hand. Edit the masters and rerun
  the pipeline.
- Keep everything that is specific to one world in that world's `mapbuild.json` or its postBuild scripts. Don't add it
  to this repo.
- Changes here affect every world. Rebuild at least kanto (`update_maps.py kanto`) and check that the diff of
  `worlds/kanto` is empty or contains only the changes you intended.
