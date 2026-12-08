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
| extras | `extras.py` | The maps in `extras.masters`, plus the compiled tilesets | `extras.output/*.json`, and the `<name>_extras` tileset |

The order matters:
- **outdoor** runs first because it writes `gid_map.json`, including `common_count`, and inside and dungeons read it.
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
   are compiled.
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
| `*.nameToFile` | Zone name → output file name, for zones whose file name isn't the snake_case of the zone name |
| `*.nameToSceneKey` | Zone name → scene key (before the prefix is added), for maps registered under a different name |
| `extras` | Optional. `masters` is a folder of hand-made Tiled maps and `output` is where their compiled copies go. Both paths are relative to the project root |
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
| `outdoor.py`, `inside.py`, `dungeons.py`, `extras.py` | The four stages, each with a `run()` function. Each module's docstring explains its GID policy in detail |
| `tiled_json.py` | Writes map JSON in exactly the layout Tiled 1.12 uses, so a diff shows only real changes. World scripts that write masters use it, and its JavaScript twin is the world editor's `utils/tiledJson.js`. Run on its own, it rewrites files into Tiled's layout after checking that their content doesn't change: `python3 worlds/_mapbuild/tiled_json.py <file>...` |
| `zones.py` | Encounter-zone shapes: turns a patch of tiles (tall grass, water) into `encounters` objects that cover it exactly, one rectangle or a traced polygon. The scripts that generate masters from a decomp (`build_kanto_frlg.py`, `build_johto_master.py`) use it |
| `requirements.txt` | Python dependencies (Pillow) |

## Rules

- Never edit the outputs (`maps/`, `tilesets/`, or the files in `extras.output`) by hand. Edit the masters and rerun
  the pipeline.
- Keep everything that is specific to one world in that world's `mapbuild.json` or its postBuild scripts. Don't add it
  to this repo.
- Changes here affect every world. Rebuild at least kanto (`update_maps.py kanto`) and check that the diff of
  `worlds/kanto` is empty or contains only the changes you intended.
