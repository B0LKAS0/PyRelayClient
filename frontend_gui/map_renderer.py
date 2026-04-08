"""
Map and minimap drawing for DearPyGui.
Uses drawlists: tiles from atlas, portal images/dots, player dots + names, green ring for "you".
Pan/zoom, auto-follow, drag; minimap with click-to-teleport.
"""

import math
import dearpygui.dearpygui as dpg

from . import sprites

# Set by app.py so draw_map can check the ctrl_teleport flag without importing CheatFlags itself
_cheat_flags_ref = None

def set_cheat_flags(cheat_flags_module):
    global _cheat_flags_ref
    _cheat_flags_ref = cheat_flags_module


# Colors (R, G, B, A) 0-255
BG_COLOR = (13, 13, 15, 255)
TILE_FALLBACK = (26, 26, 46, 255)
PORTAL_FILL = (139, 92, 246, 255)
PORTAL_STROKE = (167, 139, 250, 255)
PORTAL_LABEL_COLOR = (45, 35, 85, 255)      # dark purple – readable on light map tiles
PLAYER_YOU = (34, 197, 94, 255)
PLAYER_OTHER = (59, 130, 246, 255)
NAME_YOU = (34, 197, 94, 255)
NAME_OTHER = (147, 197, 253, 255)
RING_YOU = (34, 197, 94, 255)
ENEMY_DOT = (239, 68, 68, 255)
BLOCKED_TEXT = (255, 80, 80, 255)
WALL_TEXT = (245, 158, 11, 255)

# Default safe TP radius (overridden by CheatFlags.values["warp_safe_radius"] when set)
WARP_SAFE_RADIUS_DEFAULT = 1.8
WARP_RING_COLOR  = (255, 165, 0, 140)   # semi-transparent orange


def _world_to_screen(wx: float, wy: float, ox: float, oy: float, scale: float, cw: float, ch: float):
    sx = cw / 2 + (wx - ox) * scale
    sy = ch / 2 + (wy - oy) * scale
    return (sx, sy)


def _hex_to_rgba(hex_str: str):
    """Convert #rrggbb to (r, g, b, 255)."""
    hex_str = (hex_str or "#1a1a2e").strip().lstrip("#")
    if len(hex_str) >= 6:
        r = int(hex_str[0:2], 16)
        g = int(hex_str[2:4], 16)
        b = int(hex_str[4:6], 16)
        return (r, g, b, 255)
    return (26, 26, 46, 255)


TILE_OUTLINE_COLOR = (0, 0, 0, 255)


def draw_map(
    drawlist_tag: int,
    snapshot: dict,
    view_offset_x: float,
    view_offset_y: float,
    scale: float,
    canvas_w: float,
    canvas_h: float,
    tile_info: dict,
    portal_map: dict,
    resources_root: str,
    ground_texture,
    ground_atlas_w: int,
    ground_atlas_h: int,
    show_tile_outlines: bool = True,
):
    """
    Clear the map drawlist and redraw: background, tiles, portals, players.
    snapshot: { "tiles": {"x,y": type_int}, "players": [...], "portals": [...], "my_pos": {x,y}, "map_size": {w,h} }
    show_tile_outlines: if True, draw black 1px outline around each tile.
    """
    if canvas_w <= 0 or canvas_h <= 0:
        canvas_w = max(400, canvas_w)
        canvas_h = max(300, canvas_h)
    dpg.delete_item(drawlist_tag, children_only=True)

    # Background
    dpg.draw_rectangle((0, 0), (canvas_w, canvas_h), fill=BG_COLOR, parent=drawlist_tag)

    tiles = snapshot.get("tiles") or {}
    players = snapshot.get("players") or []
    portals = snapshot.get("portals") or []
    objects = snapshot.get("objects") or []
    blocked_tiles = snapshot.get("blocked_tiles") or set()
    wall_tiles = snapshot.get("wall_tiles") or set()
    my_pos = snapshot.get("my_pos")
    map_size = snapshot.get("map_size") or {}
    mw = max(0, map_size.get("w", 0))
    mh = max(0, map_size.get("h", 0))

    if not tiles and not map_size:
        dpg.draw_text((canvas_w / 2 - 80, canvas_h / 2 - 7), "Waiting for map state...", color=(100, 100, 100, 255), size=14, parent=drawlist_tag)
        return

    ox = view_offset_x
    oy = view_offset_y
    # Visible tile range (world coords)
    left = ox - (canvas_w / 2) / scale - 2
    right = ox + (canvas_w / 2) / scale + 2
    top = oy - (canvas_h / 2) / scale - 2
    bottom = oy + (canvas_h / 2) / scale + 2

    # Brief loading state: MAPINFO has reset tiles but UPDATE packets haven't arrived yet.
    if not tiles:
        dpg.draw_rectangle((0, 0), (canvas_w, canvas_h), fill=TILE_FALLBACK, parent=drawlist_tag)
        # Optional: draw a light grid so it looks like a floor
        grid_step = max(4, int(scale))
        for gx in range(0, int(canvas_w) + 1, grid_step):
            dpg.draw_line((gx, 0), (gx, canvas_h), color=(35, 35, 55, 255), thickness=1, parent=drawlist_tag)
        for gy in range(0, int(canvas_h) + 1, grid_step):
            dpg.draw_line((0, gy), (canvas_w, gy), color=(35, 35, 55, 255), thickness=1, parent=drawlist_tag)
    else:
        # Tiles
        for ty in range(int(top), int(bottom) + 1):
            for tx in range(int(left), int(right) + 1):
                key = "{},{}".format(tx, ty)
                t_int = tiles.get(key)
                if t_int is None:
                    continue
                ti = tile_info.get(t_int, {})
                rect = ti.get("rect")
                pmin = _world_to_screen(tx, ty, ox, oy, scale, canvas_w, canvas_h)
                pmax = _world_to_screen(tx + 1, ty + 1, ox, oy, scale, canvas_w, canvas_h)
                if ground_texture and rect and len(rect) >= 4 and ground_atlas_w > 0 and ground_atlas_h > 0:
                    rx, ry, rw, rh = rect[0], rect[1], rect[2], rect[3]
                    # Inset UVs by half a pixel so we don't sample the boundary between
                    # tiles in the atlas (avoids baked black lines/seams from the PNG).
                    inset = 0.5 if rw > 1 and rh > 1 else 0.0
                    uv_min = ((rx + inset) / ground_atlas_w, (ry + inset) / ground_atlas_h)
                    uv_max = ((rx + rw - inset) / ground_atlas_w, (ry + rh - inset) / ground_atlas_h)
                    dpg.draw_image(ground_texture, pmin, pmax, uv_min=uv_min, uv_max=uv_max, parent=drawlist_tag)
                else:
                    color = _hex_to_rgba(ti.get("color"))
                    # DPG draw_rectangle defaults to color=(255,255,255,255) and thickness=1;
                    # pass explicit transparent and 0 so outline is truly off when disabled.
                    outline_color = TILE_OUTLINE_COLOR if show_tile_outlines else (0, 0, 0, 0)
                    outline_thickness = 1 if show_tile_outlines else 0
                    dpg.draw_rectangle(
                        pmin, pmax, fill=color,
                        color=outline_color,
                        thickness=outline_thickness,
                        parent=drawlist_tag,
                    )
                if show_tile_outlines and ground_texture and rect and len(rect) >= 4:
                    dpg.draw_rectangle(pmin, pmax, color=TILE_OUTLINE_COLOR, thickness=1, parent=drawlist_tag)

    # BLOCKED overlay (tiles that have OccupySquare objects)
    if blocked_tiles:
        font_size = max(10, int(0.45 * scale))
        for ty in range(int(top), int(bottom) + 1):
            for tx in range(int(left), int(right) + 1):
                if f"{tx},{ty}" not in blocked_tiles:
                    continue
                center = _world_to_screen(tx + 0.5, ty + 0.5, ox, oy, scale, canvas_w, canvas_h)
                is_wall = f"{tx},{ty}" in wall_tiles
                label = "WALL" if is_wall else "BLOCKED"
                color = WALL_TEXT if is_wall else BLOCKED_TEXT
                dpg.draw_text((center[0] - (font_size * 2.1), center[1] - (font_size * 0.5)),
                              label, color=color, size=font_size, parent=drawlist_tag)

    # Portals
    portal_size = 1.0
    for p in portals:
        px = p.get("x", 0)
        py = p.get("y", 0)
        img_path = (p.get("img") or "").strip()
        tex = sprites.get_portal_texture(resources_root, img_path) if img_path else None
        center = _world_to_screen(px + 0.5, py + 0.5, ox, oy, scale, canvas_w, canvas_h)
        if tex:
            half = (portal_size * scale) / 2
            pmin = (center[0] - half, center[1] - half)
            pmax = (center[0] + half, center[1] + half)
            dpg.draw_image(tex, pmin, pmax, parent=drawlist_tag)
        else:
            radius = 0.4 * scale
            dpg.draw_circle(center, radius, fill=PORTAL_FILL, color=PORTAL_STROKE, thickness=max(1, scale * 0.1), parent=drawlist_tag)
        # Portals with player count (realm/nexus): show count (e.g. 15/85) and name above the icon
        has_count = p.get("maxPlayers") is not None and (p.get("maxPlayers") or 0) > 0
        if p.get("cat") == "realm" or has_count:
            num = p.get("numPlayers", 0)
            max_p = p.get("maxPlayers", 85)
            count_str = "{}/{}".format(num, max_p)
            label = (p.get("label") or "Realm").strip()
            font_size = max(11, int(0.4 * scale))
            line_height = font_size + 2
            top_of_icon = (center[1] - (portal_size * scale) / 2) if tex else (center[1] - radius)
            text_y_bottom = top_of_icon - 4  # name just above icon
            text_y_count = text_y_bottom - line_height  # count above name
            dpg.draw_text((center[0], text_y_count), count_str, color=PORTAL_LABEL_COLOR, size=font_size, parent=drawlist_tag)
            dpg.draw_text((center[0], text_y_bottom), label, color=PORTAL_LABEL_COLOR, size=max(10, font_size - 1), parent=drawlist_tag)

    # Enemies (red dots for now)
    try:
        enemy_types = set((snapshot.get("object_type_groups") or {}).get("Enemy") or [])
    except Exception:
        enemy_types = set()
    if enemy_types and objects:
        r = max(2, 0.30 * scale)
        for o in objects:
            try:
                if int(o.get("type", -1)) not in enemy_types:
                    continue
                ex = float(o.get("x", 0))
                ey = float(o.get("y", 0))
                center = _world_to_screen(ex + 0.5, ey + 0.5, ox, oy, scale, canvas_w, canvas_h)
                dpg.draw_circle(center, r, fill=ENEMY_DOT, parent=drawlist_tag)
            except Exception:
                continue

    # Players (dots + names)
    for pl in players:
        px = pl.get("x", 0)
        py = pl.get("y", 0)
        is_you = pl.get("isYou", False)
        if is_you and my_pos:
            px, py = my_pos.get("x", px), my_pos.get("y", py)
        center = _world_to_screen(px + 0.5, py + 0.5, ox, oy, scale, canvas_w, canvas_h)
        color = PLAYER_YOU if is_you else PLAYER_OTHER
        dpg.draw_circle(center, max(2, 0.35 * scale), fill=color, parent=drawlist_tag)
        name = (pl.get("name") or ("You" if is_you else "")).strip()
        if name:
            text_pos = (center[0], center[1] + max(2, 0.5 * scale))
            text_color = NAME_YOU if is_you else NAME_OTHER
            dpg.draw_text(text_pos, name, color=text_color, size=max(10, int(0.5 * scale)), parent=drawlist_tag)

    # Green ring around "you"
    if my_pos:
        center = _world_to_screen(my_pos["x"] + 0.5, my_pos["y"] + 0.5, ox, oy, scale, canvas_w, canvas_h)
        dpg.draw_circle(center, max(3, 0.5 * scale), color=RING_YOU, thickness=max(1, 0.15 * scale), parent=drawlist_tag)

    # Safe warp radius ring — orange circle showing the CTRL-teleport safe step radius (when enabled)
    if my_pos and _cheat_flags_ref is not None and _cheat_flags_ref.flags.get("ctrl_teleport", False):
        center = _world_to_screen(my_pos["x"] + 0.5, my_pos["y"] + 0.5, ox, oy, scale, canvas_w, canvas_h)
        radius_tiles = _cheat_flags_ref.get_value("warp_safe_radius", WARP_SAFE_RADIUS_DEFAULT)
        try:
            radius_tiles = max(0.25, min(5.0, float(radius_tiles)))
        except (TypeError, ValueError):
            radius_tiles = WARP_SAFE_RADIUS_DEFAULT
        radius_px = radius_tiles * scale
        dpg.draw_circle(center, radius_px, color=WARP_RING_COLOR, thickness=2, parent=drawlist_tag)


def draw_minimap(
    drawlist_tag: int,
    snapshot: dict,
    minimap_w: float,
    minimap_h: float,
):
    """
    Draw minimap: scale world to canvas, grid lines, player dots, names.
    Does not handle click; the app uses is_item_clicked + mouse pos for teleport.
    """
    dpg.delete_item(drawlist_tag, children_only=True)

    dpg.draw_rectangle((0, 0), (minimap_w, minimap_h), fill=BG_COLOR, parent=drawlist_tag)

    map_size = snapshot.get("map_size") or {}
    mw = max(1, map_size.get("w", 1))
    mh = max(1, map_size.get("h", 1))
    scale_x = minimap_w / mw
    scale_y = minimap_h / mh

    def to_canvas(wx: float, wy: float):
        return (wx * scale_x, wy * scale_y)

    # Grid lines (optional, every 10 tiles)
    for gx in range(0, mw + 1, 10):
        a = to_canvas(gx, 0)
        b = to_canvas(gx, mh)
        dpg.draw_line(a, b, color=(40, 40, 50, 255), thickness=1, parent=drawlist_tag)
    for gy in range(0, mh + 1, 10):
        a = to_canvas(0, gy)
        b = to_canvas(mw, gy)
        dpg.draw_line(a, b, color=(40, 40, 50, 255), thickness=1, parent=drawlist_tag)

    players = snapshot.get("players") or []
    objects = snapshot.get("objects") or []
    my_pos = snapshot.get("my_pos")
    for pl in players:
        px = pl.get("x", 0)
        py = pl.get("y", 0)
        is_you = pl.get("isYou", False)
        if is_you and my_pos:
            px, py = my_pos.get("x", px), my_pos.get("y", py)
        cx, cy = to_canvas(px + 0.5, py + 0.5)
        color = PLAYER_YOU if is_you else PLAYER_OTHER
        r = 3
        dpg.draw_circle((cx, cy), r, fill=color, parent=drawlist_tag)
        name = (pl.get("name") or ("You" if is_you else "")).strip()
        if name:
            dpg.draw_text((cx - 30, cy + r + 2), name[:12], color=NAME_OTHER if not is_you else NAME_YOU, size=11, parent=drawlist_tag)

    if my_pos:
        cx, cy = to_canvas(my_pos["x"] + 0.5, my_pos["y"] + 0.5)
        dpg.draw_circle((cx, cy), 4, color=RING_YOU, thickness=1, parent=drawlist_tag)

    # Enemies on minimap (red dots)
    try:
        enemy_types = set((snapshot.get("object_type_groups") or {}).get("Enemy") or [])
    except Exception:
        enemy_types = set()
    if enemy_types and objects:
        for o in objects:
            try:
                if int(o.get("type", -1)) not in enemy_types:
                    continue
                ex = float(o.get("x", 0))
                ey = float(o.get("y", 0))
                cx, cy = to_canvas(ex + 0.5, ey + 0.5)
                dpg.draw_circle((cx, cy), 2, fill=ENEMY_DOT, parent=drawlist_tag)
            except Exception:
                continue


def minimap_hit_to_world(mouse_x: float, mouse_y: float, minimap_w: float, minimap_h: float, map_w: int, map_h: int):
    """
    Convert minimap canvas mouse position to world (tile) coordinates.
    Returns (wx, wy) float in world space, or None if out of bounds.
    """
    if map_w <= 0 or map_h <= 0 or minimap_w <= 0 or minimap_h <= 0:
        return None
    wx = (mouse_x / minimap_w) * map_w
    wy = (mouse_y / minimap_h) * map_h
    if 0 <= wx <= map_w and 0 <= wy <= map_h:
        return (wx, wy)
    return None
