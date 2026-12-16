#!/usr/bin/env python3
"""
Rename imported Snapchat saves to YYYY-MM-DD_Place_Snapchat_NNN.ext and set their date,
time and city (from the memory's ⋮ menu, logged by snap_save.py).

Usage: .venv/bin/python snap_rename.py <import_folder> [snap_log.csv] [output_folder] [--check]
  --check   only print how files match the log, copy nothing.

Each file is matched to the log row whose save time is just before the file's time, so
memories that save as several files still get the right date. All time fields of a file
are tried (DateTimeOriginal, CreateDate, FileCreateDate, ...) and the one that lands
next to a logged save wins, so it does not matter which field Image Capture fills.
Identical files (same content hash) are written once.
"""
import csv, hashlib, json, re, shutil, subprocess, sys
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

TOLERANCE = timedelta(seconds=3)
MAX_GAP = timedelta(seconds=120)
EXT = {".jpg", ".jpeg", ".heic", ".png", ".mov", ".mp4"}
FIELDS = ("DateTimeOriginal", "CreationDate", "CreateDate", "FileCreateDate", "FileModifyDate")

args = [a for a in sys.argv[1:] if not a.startswith("--")]
check = "--check" in sys.argv
if not args:
    raise SystemExit(__doc__)
src = Path(args[0]).expanduser()
log = Path(args[1] if len(args) > 1 else Path(__file__).with_name("snap_log.csv"))
out = Path(args[2] if len(args) > 2 else src.parent / "snapchat_renamed").expanduser()

rows = sorted((r for r in csv.DictReader(open(log)) if r["status"].startswith("ok")),
              key=lambda r: r["saved_at"])
times = [datetime.fromisoformat(r["saved_at"]) for r in rows]

prev_report = out / "rename_report.csv"
done_before = set()
if prev_report.exists():
    done_before = {r["original"] for r in csv.DictReader(open(prev_report))}
files = [p for p in sorted(src.iterdir()) if p.suffix.lower() in EXT and p.name not in done_before]
if done_before:
    print(f"skipping {len(done_before)} files already renamed earlier (see rename_report.csv)")
if not files:
    raise SystemExit("No photos/videos found in " + str(src))
meta = json.loads(subprocess.run(
    ["exiftool", "-j", "-api", "QuickTimeUTC", "-d", "%Y-%m-%d %H:%M:%S",
     *[f"-{k}" for k in FIELDS], *map(str, files)], capture_output=True, text=True).stdout)


def candidates(m):
    for k in FIELDS:
        v = m.get(k)
        if isinstance(v, str):
            try:
                yield k, datetime.strptime(v[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass


def match(m):
    """Best (row index, field, time) for this file, or (-1, field, time)."""
    best, first = None, None
    for k, t in candidates(m):
        first = first or (k, t)
        i = bisect_right(times, t + TOLERANCE) - 1
        if i >= 0 and t - times[i] <= MAX_GAP:
            gap = abs(t - times[i])
            if best is None or gap < best[0]:
                best = (gap, i, k, t)
    if best:
        return best[1], best[2], best[3]
    return -1, *(first or ("", None))


if not check:
    out.mkdir(exist_ok=True)
counter = defaultdict(int)
report, used, seen = [], set(), {}
fields_used = defaultdict(int)
for m in sorted(meta, key=lambda m: next((t for _, t in candidates(m)), datetime.max)):
    p = Path(m["SourceFile"])
    i, field, t = match(m)
    original_dates = {k: str(v) for k, v in candidates(m)}
    place = ""
    if i >= 0:
        taken = rows[i].get("taken") or rows[i].get("date", "")
        date, note = taken[:10], f"log #{rows[i]['idx']} via {field}"
        place = rows[i].get("place", "")
        used.add(i)
        fields_used[field] += 1
        if not date:
            note += " (no date read, see shots/%05d.png)" % int(rows[i]["idx"])
    else:
        date, note = "", "no matching log row"

    digest = hashlib.sha1(p.read_bytes()).hexdigest()
    if digest in seen:
        report.append([p.name, seen[digest], "duplicate, skipped", original_dates])
        continue

    city = re.sub(r"[^\w-]+", "-", place.split(",")[0].strip()).strip("-")
    stem = "_".join(x for x in (date or "unknown-date", city) if x)
    while True:
        counter[stem] += 1
        dst = out / f"{stem}_Snapchat_{counter[stem]:03d}{p.suffix.lower()}"
        if check or not dst.exists():
            break
    seen[digest] = dst.name
    report.append([p.name, dst.name, note, original_dates])
    if check:
        continue
    shutil.copy2(p, dst)
    if date:
        hhmm = taken[11:16] if len(taken) >= 16 else "12:00"
        stamp = date.replace("-", ":") + f" {hhmm}:00"
        tags = [f"-AllDates={stamp}", f"-Keys:CreationDate={stamp}",
                f"-FileCreateDate={stamp}", f"-FileModifyDate={stamp}"]
        if place:
            tags += [f"-XMP-photoshop:City={place.split(',')[0].strip()}",
                     f"-XMP-iptcCore:Location={place}"]
        subprocess.run(["exiftool", "-m", "-q", "-overwrite_original", "-api", "QuickTimeUTC",
                        *tags, str(dst)])

if check:
    for r in report:
        print(f"{r[0]:30} -> {r[1]:40} {r[2]}\n{'':33}{r[3]}")
else:
    new_file = not prev_report.exists()
    with open(prev_report, "a", newline="") as f:
        csv.writer(f).writerows(([["original", "new", "match", "file_dates"]] if new_file else [])
                                + report)

n_unknown = sum(1 for r in report if r[1].startswith("unknown"))
n_dup = sum(1 for r in report if r[2].startswith("duplicate"))
print(f"\n{len(files)} files, {len(rows)} ok log rows")
print(f"{len(report) - n_dup} files {'would be ' if check else ''}written to {out}")
print(f"{n_unknown} without a date, {n_dup} duplicates skipped")
print(f"{len(rows) - len(used)} logged saves had no file in this folder "
      "(normal for rows from earlier batches)")
print("time field used for matching:", dict(fields_used))
