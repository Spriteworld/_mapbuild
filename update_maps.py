#!/usr/bin/env python3
"""
Rebuild a world's derived maps from its Tiled masters.

Slices worlds/<world>/master/maps/<name>.json, <name>_inside.json and
<name>_dungeons.json into per-zone maps under worlds/<world>/maps/,
compiles the compact tilesets under worlds/<world>/tilesets/, and registers
new maps and scenes in worlds/<world>/index.js.

Each world is configured by worlds/<world>/master/maps/mapbuild.json (see
_mapbuild/lib.py `configure`, and docs/editing-maps.md).

Usage:
    python3 worlds/_mapbuild/update_maps.py kanto                  # all stages + postBuild
    python3 worlds/_mapbuild/update_maps.py kanto inside           # one stage
    python3 worlds/_mapbuild/update_maps.py kanto outdoor dungeons # several, run in pipeline order
    python3 worlds/_mapbuild/update_maps.py kanto extras           # recompile the test maps only
    python3 worlds/_mapbuild/update_maps.py kanto --no-post        # skip postBuild scripts
    python3 worlds/_mapbuild/update_maps.py --list                 # worlds with a mapbuild.json

Stages always run in the order outdoor → inside → dungeons → townmap →
extras: the outdoor stage writes gid_map.json, which inside and dungeons
read; townmap draws the region map (worlds/<world>/townmap/) from the
outdoor master, marking warps into the dungeons master's scenes; and extras
compiles extra maps (test maps) against the tilesets the first three
produce. A stage whose master file (or, for extras, whose mapbuild.json
block) doesn't exist is skipped.
"""
import argparse
import os
import pathlib
import subprocess
import sys

# worlds/, so `_mapbuild` (this folder, checked out at worlds/_mapbuild) imports as a package.
# abspath, not resolve(), so the symlinked worlds/_mapbuild stays the package path.
sys.path.insert(0, str(pathlib.Path(os.path.abspath(__file__)).parent.parent))

from _mapbuild import lib, outdoor, inside, dungeons, townmap, extras  # noqa: E402

STAGES = [
    # (stage, master suffix, module); extras has no master of its own: it
    # compiles the maps in mapbuild.json's `extras.masters` folder.
    ('outdoor',  '',          outdoor),
    ('inside',   '_inside',   inside),
    ('dungeons', '_dungeons', dungeons),
    ('townmap',  '',          townmap),     # the region map, from the outdoor master
    ('extras',   None,        extras),
]
STAGE_NAMES = [s for s, _, _ in STAGES]


def main():
    ap = argparse.ArgumentParser(
        description='Rebuild a world\'s derived maps from its Tiled masters.')
    ap.add_argument('world', nargs='?', help='world folder under worlds/, e.g. kanto')
    ap.add_argument('stages', nargs='*', metavar='stage',
                    help=f'stages to run ({", ".join(STAGE_NAMES)}); default: all')
    ap.add_argument('--no-post', action='store_true',
                    help='skip the world\'s postBuild scripts')
    ap.add_argument('--list', action='store_true',
                    help='list worlds that have a mapbuild.json and exit')
    args = ap.parse_args()

    if args.list or not args.world:
        worlds = lib.available_worlds()
        print('Worlds with a map pipeline: ' + (', '.join(worlds) or 'none'))
        sys.exit(0 if args.list else 2)

    bad = [s for s in args.stages if s not in STAGE_NAMES]
    if bad:
        ap.error(f'unknown stage(s) {", ".join(bad)} — choose from {", ".join(STAGE_NAMES)}')

    try:
        cfg = lib.configure(args.world)
    except FileNotFoundError as e:
        print(f'ERROR: {e}')
        sys.exit(1)

    wanted = set(args.stages) or set(STAGE_NAMES)
    for stage, suffix, module in STAGES:
        if stage not in wanted:
            continue
        if suffix is None:
            if stage not in cfg:
                if args.stages:
                    print(f'[{args.world}:{stage}] skipped — no "{stage}" block in mapbuild.json')
                continue
            print(f'[{args.world}:{stage}] {cfg[stage]["masters"]}/*.json')
            module.run()
            continue
        master = lib.MAPS_DIR / f'{lib.NAME}{suffix}.json'
        if not master.exists():
            print(f'[{args.world}:{stage}] skipped — {master.name} not found')
            continue
        print(f'[{args.world}:{stage}] {master.name}')
        module.run()

    if not args.no_post:
        for script in cfg.get('postBuild', []):
            path = lib.MAPS_DIR / script
            print(f'[{args.world}:post] {script}')
            result = subprocess.run([sys.executable, str(path)], cwd=lib.MAPS_DIR)
            if result.returncode:
                print(f'ERROR: {script} exited {result.returncode}')
                sys.exit(result.returncode)

    print(f'Done: {args.world}')


if __name__ == '__main__':
    main()
