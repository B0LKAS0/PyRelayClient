"""
PIL-based texture loader for DearPyGui.
Loads groundTiles.png, renders.png, and portal PNGs from Resources/sprites/.
Textures are registered as DearPyGui static textures for use in drawlists.
"""

import os
from PIL import Image
import dearpygui.dearpygui as dpg

# Module-level texture cache; init_sprites() fills these.
ground_tiles_texture = None
renders_texture = None
ground_tiles_size = (0, 0)  # (width, height) for UV mapping
renders_size = (0, 0)
_portal_textures = {}       # portal path -> texture tag
_texture_registry_tag = None  # set by init_sprites(); used for lazy portal loading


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
