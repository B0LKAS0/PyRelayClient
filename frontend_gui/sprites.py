"""
PIL-based texture loader for DearPyGui.
Loads groundTiles.png, renders.png, and portal PNGs from Resources/sprites/.
Textures are registered as DearPyGui static textures for use in drawlists.
"""

import json
import os
import xml.etree.ElementTree as ET
from PIL import Image
import dearpygui.dearpygui as dpg

# Module-level texture cache; init_sprites() fills these.
ground_tiles_texture = None
renders_texture = None
ground_tiles_size = (0, 0)  # (width, height) for UV mapping
renders_size = (0, 0)
_portal_textures = {}       # portal path -> texture tag
_texture_registry_tag = None  # set by init_sprites(); used for lazy portal loading

# Item sprites: object type (int) -> texture index (int) from objects.xml <Texture><Index>.
_item_type_to_index = {}
# Optional: object type (int) -> (x, y) pixel coords in renders.png (from ExaltAccountManager-style JSON).
# When set, used instead of Index so the correct sprite is shown.
_item_type_to_xy = {}

# Tile size in pixels for item sprites in renders.png (must match sheet layout;
# use 40 for ExaltAccountManager-style sheet, 8 for 8x8 game sheets).
ITEM_SPRITE_TILE = 40


def _add_texture(w: int, h: int, floats: list):
    """Add a static texture, using our registry tag if available."""
    if _texture_registry_tag is not None:
        return dpg.add_static_texture(w, h, floats, parent=_texture_registry_tag)
    return dpg.add_static_texture(w, h, floats)


def load_texture(resources_root: str, path: str):
    """
    Load a PNG from resources_root/Resources/sprites/<path> and register as static texture.
    Returns DPG texture tag (int) or None on failure.
    """
    full = os.path.join(resources_root, "Resources", "sprites", path)
    if not os.path.isfile(full):
        return None
    try:
        img = Image.open(full).convert("RGBA")
        data = img.tobytes()
        w, h = img.size
        floats = [v / 255.0 for v in data]
        tag = _add_texture(w, h, floats)
        return tag
    except Exception as e:
        print("[sprites] load_texture failed for {}: {}".format(path, e))
        return None


def init_sprites(resources_root: str, texture_registry_tag=None):
    """
    Load groundTiles.png and renders.png once at startup.
    Must be called inside a dpg.texture_registry() context, OR pass the tag.
    resources_root: path to backend/pyrelay-master (directory containing Resources/).
    """
    global ground_tiles_texture, renders_texture, ground_tiles_size, renders_size
    global _texture_registry_tag
    _texture_registry_tag = texture_registry_tag

    ground_tiles_texture = load_texture(resources_root, "groundTiles.png")
    renders_texture = load_texture(resources_root, "renders.png")

    full_gt = os.path.join(resources_root, "Resources", "sprites", "groundTiles.png")
    full_r = os.path.join(resources_root, "Resources", "sprites", "renders.png")
    try:
        if os.path.isfile(full_gt):
            with Image.open(full_gt) as img:
                ground_tiles_size = img.size
        if os.path.isfile(full_r):
            with Image.open(full_r) as img:
                renders_size = img.size
    except Exception:
        pass

    if ground_tiles_texture is None:
        print("[sprites] groundTiles.png not found; tiles will use fallback color.")
    if renders_texture is None:
        print("[sprites] renders.png not found; inventory will show placeholders.")

    _build_item_type_to_index(resources_root)
    _load_item_sprite_xy(resources_root)


def _load_item_sprite_xy(resources_root: str):
    """Load optional item_sprite_xy.json (item_id -> [x, y]) for correct sprite positions. Matches ExaltAccountManager renders.png."""
    global _item_type_to_xy
    _item_type_to_xy = {}
    path = os.path.join(resources_root, "Resources", "item_sprite_xy.json")
    if not os.path.isfile(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for k, v in data.items():
            if isinstance(v, (list, tuple)) and len(v) >= 2:
                try:
                    item_id = int(k)
                    x, y = int(v[0]), int(v[1])
                    _item_type_to_xy[item_id] = (x, y)
                except (ValueError, TypeError):
                    continue
        if _item_type_to_xy:
            print("[sprites] loaded {} item type -> (x,y) from item_sprite_xy.json".format(len(_item_type_to_xy)))
    except Exception as e:
        print("[sprites] failed to load item_sprite_xy.json:", e)


def _build_item_type_to_index(resources_root: str):
    """Parse objects.xml and build object type (int) -> texture index (int) for item sprites."""
    global _item_type_to_index
    _item_type_to_index = {}
    path = os.path.join(resources_root, "Resources", "objects.xml")
    if not os.path.isfile(path):
        return
    try:
        root = ET.parse(path).getroot()
    except Exception as e:
        print("[sprites] failed to parse objects.xml:", e)
        return
    for obj in root.findall(".//Object"):
        raw_type = obj.get("type")
        if not raw_type:
            continue
        try:
            t_int = int(raw_type, 16)
        except (ValueError, TypeError):
            continue
        tex = obj.find("./Texture")
        if tex is None:
            tex = obj.find("./RandomTexture/Texture")
        if tex is None:
            continue
        raw_idx = tex.findtext("Index")
        if not raw_idx:
            continue
        try:
            idx = int(raw_idx, 16)
        except (ValueError, TypeError):
            continue
        _item_type_to_index[t_int] = idx
    if _item_type_to_index:
        print("[sprites] loaded {} item type -> texture index from objects.xml".format(len(_item_type_to_index)))


def get_item_sprite_uv(item_id):
    """
    Return normalized UV (uv_min, uv_max) for an item's sprite in renders.png, or None.
    Prefers _item_type_to_xy (x, y) from item_sprite_xy.json if present; else uses
    _item_type_to_index with ITEM_SPRITE_TILE grid.
    """
    if item_id is None or renders_size[0] <= 0 or renders_size[1] <= 0:
        return None
    iid = int(item_id)
    w, h = renders_size
    tile = ITEM_SPRITE_TILE
    inset = 0.5 if tile > 1 else 0.0

    # Prefer (x, y) from item_sprite_xy.json (matches ExaltAccountManager renders.png).
    xy = _item_type_to_xy.get(iid)
    if xy is not None:
        x, y = xy[0], xy[1]
        if x + tile > w or y + tile > h:
            return None
        u0 = (x + inset) / w
        v0 = (y + inset) / h
        u1 = (x + tile - inset) / w
        v1 = (y + tile - inset) / h
        return ((u0, v0), (u1, v1))

    # Fallback: Index-based grid from objects.xml.
    idx = _item_type_to_index.get(iid)
    if idx is None:
        return None
    cols = max(1, w // tile)
    row = idx // cols
    col = idx % cols
    if row * tile >= h:
        return None
    u0 = (col * tile + inset) / w
    v0 = (row * tile + inset) / h
    u1 = ((col + 1) * tile - inset) / w
    v1 = ((row + 1) * tile - inset) / h
    return ((u0, v0), (u1, v1))


def get_portal_texture(resources_root: str, portal_img_path: str):
    """
    Lazily load a portal image. portal_img_path is e.g. "portals/vault_portal.png".
    Only loads once; returns cached tag on subsequent calls. Returns None on failure.
    """
    if not portal_img_path or not portal_img_path.lower().endswith(".png"):
        return None
    if portal_img_path in _portal_textures:
        return _portal_textures[portal_img_path]
    # Mark as attempted (even None) so we never retry on every frame
    tag = load_texture(resources_root, portal_img_path)
    _portal_textures[portal_img_path] = tag  # store None to avoid retrying
    return tag


def get_ground_tiles_texture():
    return ground_tiles_texture


def get_renders_texture():
    return renders_texture


def get_ground_tiles_size():
    return ground_tiles_size


def get_renders_size():
    return renders_size
