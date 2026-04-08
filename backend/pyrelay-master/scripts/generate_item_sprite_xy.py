"""
Generate Resources/item_sprite_xy.json from ExaltAccountManager's constants.js.

ExaltAccountManager uses: itemId: ["Name", SlotType, Tier, x, y, ...] with 40x40 sprites.
This script extracts (x, y) for each item and writes JSON for use by frontend_gui/sprites.py.

Usage:
  python scripts/generate_item_sprite_xy.py [path_to_constants.js] [path_to_output.json]

Defaults:
  constants.js: ../ExaltAccountManager-main/src/assets/constants.js (relative to script dir)
  output: ../Resources/item_sprite_xy.json (relative to script dir)
"""

import argparse
import json
import os
import re


def extract_item_xy_from_constants_js(path: str) -> dict:
    """Parse constants.js and return {item_id: [x, y]} for items array."""
    out = {}
    if not os.path.isfile(path):
        return out
    # Match lines like:    283: ["The Hive Key", 10, -1, 80, 0, 0, 200, 7, true, 1, false],
    # or:    "-1": ["Empty Slot", 0, -1, 0, 0, ...
    pattern = re.compile(
        r'^\s*["]?(-?\d+)["]?\s*:\s*\[\s*"[^"]*"\s*,\s*-?\d+\s*,\s*-?\d+\s*,\s*(\d+)\s*,\s*(\d+)'
    )
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        in_items = False
        for line in f:
            if "const items = {" in line:
                in_items = True
                continue
            if in_items:
                if line.strip() == "};" or (line.strip().startswith("}") and ";" in line):
                    break
                m = pattern.match(line)
                if m:
                    item_id, x, y = m.group(1), int(m.group(2)), int(m.group(3))
                    out[item_id] = [x, y]
    return out


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    backend_dir = os.path.dirname(script_dir)  # pyrelay-master
    # ExaltAccountManager-main is typically a sibling of RotmgPlayer (e.g. both on Desktop)
    default_constants = os.path.join(
        backend_dir, "..", "..", "..", "ExaltAccountManager-main", "src", "assets", "constants.js"
    )
    default_constants = os.path.normpath(default_constants)
    default_out = os.path.join(backend_dir, "Resources", "item_sprite_xy.json")

    ap = argparse.ArgumentParser(description="Generate item_sprite_xy.json from ExaltAccountManager constants.js")
    ap.add_argument("constants_js", nargs="?", default=default_constants, help="Path to constants.js")
    ap.add_argument("output_json", nargs="?", default=default_out, help="Path to output item_sprite_xy.json")
    args = ap.parse_args()

    data = extract_item_xy_from_constants_js(args.constants_js)
    if not data:
        print("No items extracted. Check path to constants.js:", args.constants_js)
        return 1

    os.makedirs(os.path.dirname(args.output_json) or ".", exist_ok=True)
    with open(args.output_json, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=0, separators=(",", ": "))
    print("Wrote {} entries to {}".format(len(data), args.output_json))
    return 0


if __name__ == "__main__":
    exit(main())
