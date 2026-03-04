#!/usr/bin/env python3
"""
generate_blocked.py

Parse objects.xml and produce blocked.txt containing object types that block movement.

Output format (tab-separated):
<int_type>    <hex_type>    <name>    <comma-separated-tags>

By default checks for:
  - <OccupySquare/>
  - <FullOccupy/>
Optionally also:
  - <EnemyOccupySquare/>  (use --include-enemy)

Usage:
  python generate_blocked.py
  python generate_blocked.py --objects /path/to/objects.xml --out ./blocked.txt --include-enemy
"""
import xml.etree.ElementTree as ET
import argparse
import os
import sys

def parse_args():
    p = argparse.ArgumentParser(description="Generate blocked.txt from objects.xml (OccupySquare / FullOccupy).")
    p.add_argument("--objects", "-i", default="objects.xml", help="Path to objects.xml")
    p.add_argument("--out", "-o", default="blocked.txt", help="Output file (default: blocked.txt)")
    p.add_argument("--include-enemy", action="store_true", help="Also treat EnemyOccupySquare as blocking")
    return p.parse_args()

def try_parse_type(tstr):
    if tstr is None:
        return None
    s = tstr.strip()
    try:
        if s.startswith(("0x","0X")):
            return int(s, 16)
        return int(s)
    except Exception:
        # sometimes type may be non-numeric; return None to skip
        return None

def main():
    args = parse_args()
    objs_path = args.objects
    out_path = args.out
    include_enemy = args.include_enemy

    if not os.path.exists(objs_path):
        print(f"Error: '{objs_path}' not found in cwd {os.getcwd()}")
        print("If you uploaded objects.xml previously here, note uploads can expire — re-upload if needed.")
        sys.exit(1)

    try:
        tree = ET.parse(objs_path)
        root = tree.getroot()
    except ET.ParseError as e:
        print(f"Failed to parse {objs_path}: {e}")
        sys.exit(1)

    blocking_tags = {"OccupySquare", "FullOccupy"}
    if include_enemy:
        blocking_tags.add("EnemyOccupySquare")

    entries = []
    skipped = 0
    for obj in root.findall("Object"):
        tattr = obj.get("type")
        name = obj.get("id") or obj.get("id", "") or ""
        typ = try_parse_type(tattr)
        # collect child tag names for diagnostics
        tags = [child.tag for child in obj]

        # check if any blocking tag present
        if any(tag in blocking_tags for tag in tags):
            if typ is None:
                skipped += 1
                # still collect as string key if you want; skip numeric conversion by default
                # continue
                continue
            entries.append((typ, name, tags))

    # sort by integer type
    entries.sort(key=lambda e: e[0])

    # write out
    with open(out_path, "w", encoding="utf-8") as f:
        for typ, name, tags in entries:
            hexstr = f"0x{typ:04x}"
            tags_str = ",".join(tags)
            f.write(f"{typ}\t{hexstr}\t{name}\t{tags_str}\n")

    print(f"Wrote {len(entries)} blocking object types to '{out_path}'. Skipped {skipped} non-numeric type entries.")
    if include_enemy:
        print("Included EnemyOccupySquare as blocking (per --include-enemy).")
    print("Done.")

if __name__ == "__main__":
    main()