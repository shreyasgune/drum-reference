#!/usr/bin/env python3
"""One-off: remove the placeholder MIDI item from gh-tone.RPP and set render paths."""
import sys
from pathlib import Path

p = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent.parent / "gh-tone.RPP"
lines = p.read_text().splitlines()

item_lines = [i for i, l in enumerate(lines) if l.strip() == "<ITEM"]
print("ITEM blocks:", len(item_lines))
for start in reversed(item_lines):
    indent = len(lines[start]) - len(lines[start].lstrip())
    end = next(
        j for j in range(start + 1, len(lines))
        if lines[j].strip() == ">" and (len(lines[j]) - len(lines[j].lstrip())) == indent
    )
    names = [l.strip() for l in lines[start:end + 1] if l.strip().startswith("NAME")]
    print(f"removing lines {start + 1}-{end + 1} {names[:1]}")
    del lines[start:end + 1]

text = "\n".join(lines) + "\n"
text = text.replace('  RENDER_FILE ""', '  RENDER_FILE "render"', 1)
text = text.replace('  RENDER_PATTERN ""', '  RENDER_PATTERN "gh-tone-mix"', 1)
p.write_text(text)
print("remaining ITEM tags:", text.count("<ITEM"), "| lines:", text.count("\n"))
