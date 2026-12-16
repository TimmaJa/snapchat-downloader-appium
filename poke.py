#!/usr/bin/env python3
"""Tap one thing (label or @fx,fy) and dump the screen to inspect/NAME.*  Usage: poke.py NAME [STEP]"""
import sys, snap_save as s
d = s.connect()
size = d.get_window_size()
if len(sys.argv) > 2:
    st = sys.argv[2]
    if st.startswith("@"):
        s.tap_xy(d, size, *map(float, st[1:].split(",")))
    else:
        s.tap_name(d, st)
    import time; time.sleep(1.2)
s.INSPECT_DIR.mkdir(exist_ok=True)
name = sys.argv[1]
(s.INSPECT_DIR / f"{name}.png").write_bytes(s.screenshot(d))
(s.INSPECT_DIR / f"{name}.xml").write_text(d.page_source)
for t, lab, x, y, w, h in s.visible_elements(d):
    print(f"{t:16} {lab!r:45} x={x} y={y} w={w} h={h}")
d.quit()
