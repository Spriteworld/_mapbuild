"""Encounter-zone shapes: Tiled objects that cover a patch of tiles exactly.

Scripts that generate masters from a decomp (build_kanto_frlg.py, build_johto_master.py) use this
to turn the tall-grass (or water) tiles of a map into `encounters` objects: one rectangle when a
patch is a filled rectangle, otherwise a polygon traced round its outline.

  split_4conn(tiles)         the 4-connected parts of a set of (x, y) tiles
  zone_shapes(tiles, hole_ok) ('rect', x, y, w, h) / ('poly', points) shapes covering one part;
                             hole_ok(t) says whether a tile the outline encloses but that isn't in
                             the patch may stay inside it (nobody can stand there)
  trace_outline(tiles)       the outer boundary as clockwise tile-corner points
  tiles_in_polygon(pts)      the tiles whose centres fall inside a polygon (the engine's ray cast)
"""
from collections import deque


def trace_outline(tiles):
    """Outer boundary of a 4-connected tile set, as a clockwise list of tile-corner
    points with collinear points dropped. Returns None if it can't be traced."""
    edges = {}
    for x, y in tiles:
        if (x, y - 1) not in tiles:
            edges.setdefault((x, y), []).append((x + 1, y))
        if (x + 1, y) not in tiles:
            edges.setdefault((x + 1, y), []).append((x + 1, y + 1))
        if (x, y + 1) not in tiles:
            edges.setdefault((x + 1, y + 1), []).append((x, y + 1))
        if (x - 1, y) not in tiles:
            edges.setdefault((x, y + 1), []).append((x, y))
    start = min(edges)  # top-left-most corner is on the outer loop
    pts, cur, prev_dir = [start], start, (1, 0)
    for _ in range(4 * len(tiles) + 4):
        outs = edges.get(cur)
        if not outs:
            return None
        if len(outs) == 1:
            nxt = outs[0]
        else:  # pinch point: turn right first so the loop stays a simple polygon
            def turn(p):
                d = (p[0] - cur[0], p[1] - cur[1])
                return prev_dir[0] * d[1] - prev_dir[1] * d[0]
            nxt = max(outs, key=turn)
        outs.remove(nxt)
        prev_dir = (nxt[0] - cur[0], nxt[1] - cur[1])
        cur = nxt
        if cur == start:
            break
        pts.append(cur)
    else:
        return None
    simple = []
    for i, p in enumerate(pts):
        a, b = pts[i - 1], pts[(i + 1) % len(pts)]
        if (p[0] - a[0]) * (b[1] - p[1]) != (p[1] - a[1]) * (b[0] - p[0]):
            simple.append(p)
    return simple


def tiles_in_polygon(pts):
    """Tiles whose centres fall inside pts (same ray-cast the engine uses)."""
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    out = set()
    for ty in range(min(ys), max(ys)):
        cy = ty + 0.5
        for tx in range(min(xs), max(xs)):
            cx, inside = tx + 0.5, False
            j = len(pts) - 1
            for i in range(len(pts)):
                (xi, yi), (xj, yj) = pts[i], pts[j]
                if (yi > cy) != (yj > cy) and cx < (xj - xi) * (cy - yi) / (yj - yi) + xi:
                    inside = not inside
                j = i
            if inside:
                out.add((tx, ty))
    return out


def split_4conn(tiles):
    """The 4-connected parts of a tile set, as a list of sets."""
    tiles, parts = set(tiles), []
    while tiles:
        seed = tiles.pop()
        part, dq = {seed}, deque([seed])
        while dq:
            cx, cy = dq.popleft()
            for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                q = (cx + d[0], cy + d[1])
                if q in tiles:
                    tiles.remove(q)
                    part.add(q)
                    dq.append(q)
        parts.append(part)
    return parts


def zone_shapes(tiles, hole_ok, depth=0):
    """Shapes covering exactly `tiles` (plus harmless holes): ('rect', x, y, w, h)
    when the patch is a filled rectangle, else ('poly', points). A patch whose
    outline would swallow walkable squares is cut in two at that row and retried."""
    xs = [t[0] for t in tiles]; ys = [t[1] for t in tiles]
    bx, by, bw, bh = min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
    if len(tiles) == bw * bh:
        return [('rect', bx, by, bw, bh)]
    pts = trace_outline(tiles)
    if pts:
        inside = tiles_in_polygon(pts)
        extra = inside - tiles
        if tiles <= inside and all(hole_ok(t) for t in extra):
            return [('poly', pts)]
        bad = sorted(t for t in extra if not hole_ok(t)) or sorted(tiles - inside)
    else:
        bad = [(bx, by + bh // 2)]
    if depth > 12 or bh < 2:  # fall back to one rect per row run
        out = []
        for y in range(by, by + bh):
            row = sorted(x for x, yy in tiles if yy == y)
            i = 0
            while i < len(row):
                j = i
                while j + 1 < len(row) and row[j + 1] == row[j] + 1:
                    j += 1
                out.append(('rect', row[i], y, row[j] - row[i] + 1, 1))
                i = j + 1
        return out
    cut = min(max(bad[len(bad) // 2][1], by + 1), by + bh - 1)
    out = []
    for half in ({t for t in tiles if t[1] < cut}, {t for t in tiles if t[1] >= cut}):
        for part in split_4conn(half):
            out += zone_shapes(part, hole_ok, depth + 1)
    return out
