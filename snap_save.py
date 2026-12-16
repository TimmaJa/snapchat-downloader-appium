#!/usr/bin/env python3
"""
Save Snapchat Memories one by one via Appium (XCUITest) and log each memory's date,
time and place as shown in the memory's ⋮ menu.

Usage (from this folder, with ./start-appium.sh running in another window):
  .venv/bin/python snap_save.py inspect NAME      # dump the current screen to inspect/NAME.*
  .venv/bin/python snap_save.py dry --max 10      # read date + swipe only, saves NOTHING
  .venv/bin/python snap_save.py run --max 10      # save memories, append to snap_log.csv
  default order is oldest -> newest; --back goes the other way.
  A new batch can start on the LAST SAVED memory: the script sees it in the log and
  moves on by itself. Starting on an older memory than the last saved one is refused.

Open Snapchat > Herinneringen and open the memory to start from BEFORE running.

Flow per memory (learned from the real app, Dutch UI):
  ⋮ "SC Opera Action Menu Button" -> menu shows place + "22 november 2026, 20:21"
  "Snap exporteren of versturen"   -> send screen (sendto_rewrite_root)
  "camera_roll" (Downloaden)       -> "Opgeslagen!" banner, still on send screen
  close chevron top-left           -> back on the memory (opera_view)
The send screen lists friends and stories: on it the script only ever taps the element
named camera_roll and the close chevron, and only after checking it is that screen.
"""
import argparse, csv, hashlib, json, os, random, re, time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path

import dateparser
from appium import webdriver
from appium.options.ios import XCUITestOptions
from appium.webdriver.common.appiumby import AppiumBy

# ---------------- CONFIG ----------------
SNAPCHAT_BUNDLE = "com.toyopagroup.picaboo"

# Your own Apple signing details live in my_settings.json (not in git), see README.
_SETTINGS = Path(__file__).resolve().with_name("my_settings.json")
if not _SETTINGS.exists():
    raise SystemExit("my_settings.json is missing: copy my_settings.example.json and fill in "
                     "your Team ID (see README, step 3).")
_cfg = json.loads(_SETTINGS.read_text())
TEAM_ID = _cfg["team_id"]
WDA_BUNDLE_ID = _cfg["wda_bundle_id"]

# Texts of the Snapchat app in Dutch (the only language tested). For another language,
# open the screen in question and run `poke.py NAME` to see the texts, then change these.
TXT_DONE = "Klaar"                          # closes the ⋮ menu
TXT_CANCEL = "Annuleren"                    # select mode / sound dialog
TXT_SELECTED = "geselecteerd"               # "2 Snaps geselecteerd" (grid select mode)
TXT_SOUND_GONE = "Geluid niet beschikbaar"  # dialog for memories with an expired song

MENU_BUTTON = "SC Opera Action Menu Button"
MENU_ROOT = "context_v2_action_menu"
MENU_CLOSE = TXT_DONE
EXPORT_ITEM = "Snap exporteren of versturen"
EXPORT_ID = "opera_action_menu_button_export_or_send"   # menu row; robust when the menu is long
SEND_ROOT = "sendto_rewrite_root"
DOWNLOAD = "camera_roll"
SEND_CLOSE = (0.052, 0.0995)               # ⌄ top-left of the send screen (no label)
VIEWER_ROOT = "opera_view"
CELL_PRED = "type == 'XCUIElementTypeCell' AND name CONTAINS 'Gallery Cell' AND visible == 1"
CELL_RE = re.compile(r"Gallery Cell (\d+)")
# Grid tiles are only tapped between these screen heights (points): below ~590 the
# "Cloudopslag vol / Opslagruimte upgraden" banner can cover the grid.
SAFE_Y = (240, 570)
DATE_PRED = ("type == 'XCUIElementTypeStaticText' AND "
             "label MATCHES '.*[0-9]{1,2}[:.][0-9]{2}.*'")   # "20 november 2016, 04:11"
DATE_WAIT = 3.0
PLACE_PRED = ("type == 'XCUIElementTypeStaticText' AND label CONTAINS ', ' AND NOT "
              "(label MATCHES '.*[0-9]{1,2}[:.][0-9]{2}.*')")

NEXT_SWIPE = ((0.15, 0.5), (0.85, 0.5))    # left-to-right = next NEWER memory (oldest first)
WAIT_AFTER_TAP = 0.25                    # elements are awaited, not slept for
WAIT_AFTER_SAVE = 2.0                      # raise if long videos fail to save
WAIT_AFTER_SWIPE = 0.9
JITTER = 0.4                               # random extra wait, keeps the rhythm human-like
LOG_FILE = "snap_log.csv"
SHOTS_DIR = Path("shots")
INSPECT_DIR = Path("inspect")
# ----------------------------------------

HERE = Path(__file__).resolve().parent
os.chdir(HERE)

DATE_HINT = re.compile(r"[A-Za-zÀ-ÿ]{3,}|\d{1,2}[./-]\d{1,2}")
HAS_DIGIT = re.compile(r"\d")
RELATIVE = {"vandaag": 0, "today": 0, "heute": 0,
            "gisteren": 1, "yesterday": 1, "gestern": 1,
            "eergisteren": 2, "vorgestern": 2}
AGO = re.compile(r"(\d+)\s*(dag|dagen|day|days|tag|tagen)\b", re.I)
WEEKDAYS = {"maandag": 0, "dinsdag": 1, "woensdag": 2, "donderdag": 3, "vrijdag": 4,
            "zaterdag": 5, "zondag": 6, "monday": 0, "tuesday": 1, "wednesday": 2,
            "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
TIME_RE = re.compile(r"\b(\d{1,2})[:.](\d{2})\b")


class Abort(Exception):
    pass


class SkipSound(Exception):
    """Snapchat refuses to export: the memory has a licensed sound that is no longer available."""


def jitter(base):
    time.sleep(base + random.uniform(0, JITTER))


def connect():
    o = XCUITestOptions()
    o.platform_name = "iOS"
    o.udid = "auto"
    o.bundle_id = SNAPCHAT_BUNDLE
    o.no_reset = True
    o.new_command_timeout = 900
    o.set_capability("appium:xcodeOrgId", TEAM_ID)
    o.set_capability("appium:xcodeSigningId", "Apple Development")
    o.set_capability("appium:updatedWDABundleId", WDA_BUNDLE_ID)
    o.set_capability("appium:allowProvisioningDeviceRegistration", True)
    o.set_capability("appium:autoLaunch", False)
    o.set_capability("appium:shouldTerminateApp", False)
    o.set_capability("appium:wdaLaunchTimeout", 240000)
    o.set_capability("appium:wdaConnectionTimeout", 240000)
    d = webdriver.Remote("http://127.0.0.1:4723", options=o)
    d.update_settings({"waitForIdleTimeout": 0, "animationCoolOffTimeout": 0,
                       "snapshotMaxDepth": 60})
    return d


def tree(d):
    return ET.fromstring(d.page_source.encode("utf-8"))


def visible_elements(d, root=None):
    root = root if root is not None else tree(d)
    out = []
    for el in root.iter():
        if el.get("visible") == "false":
            continue
        lab = el.get("label") or el.get("name") or el.get("value")
        if lab and lab.strip():
            out.append((el.tag.replace("XCUIElementType", ""), lab.strip(),
                        el.get("x"), el.get("y"), el.get("width"), el.get("height")))
    return out


def has(root, name):
    return any(el.get("name") == name for el in root.iter())


def parse_date(lab, today=None):
    """Return ISO date or datetime ('2026-11-22T20:21') for a label, or ''."""
    today = today or date.today()
    low = lab.lower().strip()
    tm = TIME_RE.search(low)
    hhmm = f"T{int(tm.group(1)):02d}:{tm.group(2)}" if tm else ""
    for word, back in RELATIVE.items():
        if re.search(rf"\b{word}\b", low):
            return (today - timedelta(days=back)).isoformat() + hhmm
    m = AGO.search(low)
    if m and ("geleden" in low or "ago" in low or "vor" in low):
        return (today - timedelta(days=int(m.group(1)))).isoformat()
    first = low.split(",")[0].strip()
    if first in WEEKDAYS:  # "Zaterdag" = most recent such day in the past week
        back = (today.weekday() - WEEKDAYS[first]) % 7 or 7
        return (today - timedelta(days=back)).isoformat() + hhmm
    if len(lab) > 40 or not DATE_HINT.search(lab) or not HAS_DIGIT.search(lab):
        return ""
    dt = dateparser.parse(lab, languages=["nl", "en", "de"],
                          settings={"REQUIRE_PARTS": ["day", "month"],
                                    "PREFER_DATES_FROM": "past",
                                    "DATE_ORDER": "DMY",
                                    "RELATIVE_BASE": datetime.combine(today, datetime.min.time())})
    if dt and dt.date() <= today:
        return dt.date().isoformat() + hhmm
    return ""


def read_menu(root):
    """From the open ⋮ menu: (date_text, iso, place). Place is the line just above the date."""
    menu = next((el for el in root.iter() if el.get("name") == MENU_ROOT), None)
    if menu is None:
        return "", "", ""
    texts = [el.get("label") or el.get("name") or "" for el in menu.iter()
             if el.tag.endswith("StaticText")]
    for k, t in enumerate(texts):
        iso = parse_date(t)
        if iso:
            place = texts[k - 1] if k > 0 and not parse_date(texts[k - 1]) else ""
            return t, iso, place
    return "", "", ""


def pred(name, visible=True):
    s = name.replace("'", "\\'")
    q = f"(name == '{s}' OR label == '{s}')"
    return q + " AND visible == 1" if visible else q


def find_vis(d, name, secs=6, visible=True):
    """Poll (cheap, ~0.3 s per try) until a visible element with this name exists."""
    end = time.time() + secs
    while True:
        els = d.find_elements(AppiumBy.IOS_PREDICATE, pred(name, visible))
        if els:
            return els[0]
        if time.time() > end:
            raise Abort(f"expected '{name}' did not appear")
        time.sleep(0.15)


def gone(d, name, secs=6):
    end = time.time() + secs
    while d.find_elements(AppiumBy.IOS_PREDICATE, pred(name, visible=False)):
        if time.time() > end:
            raise Abort(f"'{name}' did not close")
        time.sleep(0.15)


def tap_name(d, name, secs=6):
    for attempt in range(3):
        try:
            find_vis(d, name, secs).click()
            break
        except Abort:
            raise
        except Exception:           # element redrawn between find and tap: find it again
            if attempt == 2:
                raise
            time.sleep(0.5)
    time.sleep(WAIT_AFTER_TAP)


def tap_xy(d, size, fx, fy):
    d.execute_script("mobile: tap", {"x": fx * size["width"], "y": fy * size["height"]})
    time.sleep(WAIT_AFTER_TAP)


def swipe(d, size, back=False):
    (fx, fy), (tx, ty) = NEXT_SWIPE
    if back:
        (fx, fy), (tx, ty) = (tx, ty), (fx, fy)
    # Quick flick with no hold: a long press (dragFromToForDuration has a 0.5 s minimum)
    # turns the grid into select mode when the viewer closes under the finger.
    d.execute_script("mobile: dragFromToWithVelocity", {
        "pressDuration": 0.0, "holdDuration": 0.0, "velocity": 2500,
        "fromX": fx * size["width"], "fromY": fy * size["height"],
        "toX": tx * size["width"], "toY": ty * size["height"]})
    jitter(WAIT_AFTER_SWIPE)


def screenshot(d):
    return d.get_screenshot_as_png()


def ensure_snapchat(d):
    """Stop if another app is in front (e.g. a notification banner got tapped)."""
    if d.query_app_state(SNAPCHAT_BUNDLE) != 4:
        raise Abort("Snapchat is not in front (another app opened?). Turn on Niet storen.")


def open_menu(d):
    """Open the ⋮ menu of the memory on screen; return (date_text, iso, place)."""
    ensure_snapchat(d)
    for attempt in range(2):
        tap_name(d, MENU_BUTTON)
        try:
            menu = find_vis(d, MENU_ROOT, 3, visible=False)
            break
        except Abort:
            if attempt:
                raise Abort("not on a memory, or the ⋮ menu did not open")
    # The date line loads a moment after the menu: wait for it (up to DATE_WAIT s).
    end = time.time() + DATE_WAIT
    date_el = None
    while time.time() < end:
        els = menu.find_elements(AppiumBy.IOS_PREDICATE, DATE_PRED)
        if els:
            date_el = els[0]
            break
        time.sleep(0.2)
    if date_el is None:
        return "", "", ""
    date_text = date_el.get_attribute("label") or ""
    iso = parse_date(date_text)
    # Place looks like "Hamburg, Hamburg"; menu items never contain ", ".
    pl = menu.find_elements(AppiumBy.IOS_PREDICATE, PLACE_PRED)
    place = pl[0].get_attribute("label") if pl else ""
    return date_text, iso, place


def close_menu(d):
    # With a "Geluid" section the menu is taller and Klaar sits below the screen:
    # then click it by name without the visibility filter (XCUITest scrolls to it).
    if d.find_elements(AppiumBy.IOS_PREDICATE, f"name == '{MENU_CLOSE}' AND visible == 1"):
        tap_name(d, MENU_CLOSE)
    else:
        els = d.find_elements(AppiumBy.IOS_PREDICATE, f"name == '{MENU_CLOSE}'")
        if not els:
            raise Abort(f"expected '{MENU_CLOSE}' did not appear")
        els[0].click()
    gone(d, MENU_ROOT)


def save_current(d, size):
    """Menu is open. Export -> Downloaden -> close. Returns the save timestamp.
    On the send screen only the element named camera_roll and the close chevron are tapped."""
    find_vis(d, MENU_ROOT, 3, visible=False)          # menu must be open
    find_vis(d, EXPORT_ID, 6, visible=False).click()
    time.sleep(WAIT_AFTER_TAP)
    # Long videos load from the cloud first. Some memories with licensed music get a
    # "Geluid niet beschikbaar" dialog instead: cancel it and skip that memory.
    end = time.time() + 45
    while True:
        if d.find_elements(AppiumBy.IOS_PREDICATE, f"name == '{SEND_ROOT}'"):
            break
        if d.find_elements(AppiumBy.IOS_PREDICATE,
                           f"label == '{TXT_SOUND_GONE}' AND visible == 1"):
            tap_name(d, TXT_CANCEL, 3)
            time.sleep(0.8)
            raise SkipSound()
        if time.time() > end:
            raise Abort(f"expected '{SEND_ROOT}' did not appear")
        time.sleep(0.3)
    dl = d.find_element(AppiumBy.IOS_PREDICATE, f"name == '{DOWNLOAD}' AND visible == 1")
    saved_at = datetime.now().isoformat(timespec="seconds")
    dl.click()
    time.sleep(WAIT_AFTER_SAVE)
    find_vis(d, SEND_ROOT, 1, visible=False)      # still on the send screen?
    close_send(d, size)
    return saved_at


def close_send(d, size):
    """Close the send screen with the top-left chevron; retry if the tap did not land."""
    for attempt in range(3):
        ensure_snapchat(d)
        tap_xy(d, size, *SEND_CLOSE)
        try:
            gone(d, SEND_ROOT, 4)
            find_vis(d, MENU_BUTTON, 6)           # back on the memory
            return
        except Abort:
            if attempt == 2:
                raise
            if not d.find_elements(AppiumBy.IOS_PREDICATE, f"name == '{SEND_ROOT}'"):
                raise                             # not on the send screen: something else
            time.sleep(0.5)


def memory_key(d):
    """Identity of the memory on screen (screenshot hash)."""
    return hashlib.md5(screenshot(d)).hexdigest()


def inspect(name):
    d = connect()
    INSPECT_DIR.mkdir(exist_ok=True)
    size = d.get_window_size()
    src = d.page_source
    (INSPECT_DIR / f"{name}.xml").write_text(src)
    (INSPECT_DIR / f"{name}.png").write_bytes(screenshot(d))
    lines = [f"Screen size: {size}"]
    for t, lab, x, y, w, h in visible_elements(d, ET.fromstring(src.encode())):
        lines.append(f"{t:16} {lab!r:45} x={x} y={y} w={w} h={h}")
    (INSPECT_DIR / f"{name}.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nSaved inspect/{name}.txt, .xml and .png")
    d.quit()


class Nav:
    """Moves through memories oldest -> newest. Grid cell numbers count from the newest (0),
    so 'next newer' is cell index - 1. Snapchat closes the viewer every ~30 memories
    (end of a loaded block); then the next cell is opened from the grid."""

    def __init__(self, d, size, back=False):
        self.d, self.size, self.back = d, size, back
        self.cur = None          # grid index of the memory on screen, if known
        self.last = None         # last saved log row (dict)

    def on_viewer(self):
        return bool(self.d.find_elements(AppiumBy.IOS_PREDICATE, pred(MENU_BUTTON)))

    def tap_cell(self, el):
        """Short tap on the tile centre (element.click() was sometimes read as a long press)."""
        r = el.rect
        self.d.execute_script("mobile: tap", {"x": r["x"] + r["width"] / 2,
                                              "y": r["y"] + r["height"] / 2})

    def clear_selection(self):
        """If the grid fell into select mode ("1 Snap geselecteerde"), tap Annuleren.
        Never touches the send button of that mode."""
        sel = self.d.find_elements(AppiumBy.IOS_PREDICATE,
            f"label CONTAINS '{TXT_SELECTED}' AND visible == 1")
        if sel:
            print("  grid was in select mode, tapping Annuleren")
            tap_name(self.d, TXT_CANCEL, 3)
            time.sleep(0.6)

    def cells(self):
        out = {}
        for e in self.d.find_elements(AppiumBy.IOS_PREDICATE, CELL_PRED):
            m = CELL_RE.search(e.get_attribute("name") or "")
            if m:
                out[int(m.group(1))] = e
        return out

    def safe(self, e):
        r = e.rect
        cy = r["y"] + r["height"] / 2
        return SAFE_Y[0] <= cy <= SAFE_Y[1]

    def scroll_grid(self, towards_newer, dist=160):
        # finger down = content moves down = lower (newer) indexes come into view
        a, b = (330, 330 + dist) if towards_newer else (330 + dist, 330)
        self.d.execute_script("mobile: dragFromToForDuration", {
            "duration": 0.4, "fromX": 200, "fromY": a, "toX": 200, "toY": b})
        time.sleep(0.8)

    def open_cell(self, k):
        self.clear_selection()
        for _ in range(25):
            cs = self.cells()
            if k in cs and self.safe(cs[k]):
                self.tap_cell(cs[k])
                time.sleep(0.5)
                if self.d.find_elements(AppiumBy.IOS_PREDICATE,
                                        f"label CONTAINS '{TXT_SELECTED}' AND visible == 1"):
                    self.clear_selection()
                    sel_tries = getattr(self, "sel_tries", 0) + 1
                    self.sel_tries = sel_tries
                    if sel_tries > 3:
                        raise Abort("tile tap selected instead of opened; selection cancelled")
                    print("  tile tap selected it, cancelled, trying again")
                    time.sleep(1.5)
                    continue
                self.sel_tries = 0
                find_vis(self.d, MENU_BUTTON, 8)
                time.sleep(0.4)
                self.cur = k
                return
            if not cs:
                raise Abort("no memory grid visible")
            if k in cs:   # visible but outside the safe zone: nudge it towards the middle
                r = cs[k].rect
                cy = r["y"] + r["height"] / 2
                self.scroll_grid(towards_newer=cy < SAFE_Y[0], dist=120)
            else:
                self.scroll_grid(towards_newer=k < min(cs))
        raise Abort(f"could not bring grid cell {k} into view")

    def open_any(self):
        """From the grid: open the oldest safely tappable visible cell."""
        self.clear_selection()
        cs = {k: e for k, e in self.cells().items() if self.safe(e)}
        if not cs:
            raise Abort("not on a memory and no grid tile to open")
        k = max(cs)
        self.tap_cell(cs[k])
        time.sleep(0.5)
        if self.d.find_elements(AppiumBy.IOS_PREDICATE,
                                f"label CONTAINS '{TXT_SELECTED}' AND visible == 1"):
            self.clear_selection()
            raise Abort("tile tap selected instead of opened; selection cancelled")
        find_vis(self.d, MENU_BUTTON, 8)
        time.sleep(0.4)
        self.cur = k
        print(f"  opened grid cell {k}")

    def step(self, forward=True):
        ensure_snapchat(self.d)
        swipe(self.d, self.size, self.back if forward else not self.back)
        if self.cur is not None:
            self.cur += -1 if forward else 1
        # The next memory may still be loading (from the cloud this shows a % circle and
        # no ⋮ yet): wait up to 45 s, unless the grid is really back.
        for _ in range(90):
            if self.on_viewer():
                return
            if self.cells():
                break
            time.sleep(0.5)
        if self.cur is None:          # viewer closed and position unknown: find it again
            self.open_any()
            if self.last:
                self.seek(self.last)
        else:
            print(f"  viewer closed, reopening grid cell {self.cur}")
            self.open_cell(self.cur)

    def peek(self):
        date_text, iso, place = open_menu(self.d)
        close_menu(self.d)
        return date_text, iso, place

    def seek(self, last):
        """Put the viewer on the first memory after `last` (a saved log row)."""
        if not self.on_viewer():
            self.open_any()
        ahead = (lambda a, b: a > b) if not self.back else (lambda a, b: a < b)
        date_text, iso, place = self.peek()
        n = 0
        while iso and ahead(iso, last["taken"]) and n < 80:
            self.step(forward=False); n += 1
            date_text, iso, place = self.peek()
        while iso and ahead(last["taken"], iso) and n < 160:
            self.step(forward=True); n += 1
            date_text, iso, place = self.peek()
        if iso == last["taken"]:
            print(f"  found last saved memory ({date_text}) after {n} steps")
            self.step(forward=True)
            return
        raise Abort(f"could not find the last saved memory ({last['date_text']}), on {date_text!r}")


def run(max_n, dry, back):
    d = connect()
    size = d.get_window_size()
    SHOTS_DIR.mkdir(exist_ok=True)
    nav = Nav(d, size, back)

    log = "snap_dry_log.csv" if dry else LOG_FILE
    new = not os.path.exists(log)
    start = 0 if new else sum(1 for _ in open(log)) - 1
    if not new:
        rows = [r for r in csv.DictReader(open(log)) if r["status"].startswith(("ok", "dry"))
                and r["idx"].isdigit()]
        nav.last = rows[-1] if rows else None
    if d.find_elements(AppiumBy.IOS_PREDICATE, f"name == '{SEND_ROOT}'"):
        print("  send screen was still open, closing it")
        close_send(d, size)                            # left open by an earlier stop
    if d.find_elements(AppiumBy.IOS_PREDICATE, f"name == '{MENU_ROOT}'"):
        close_menu(d)                                  # left open by an earlier stop
    if not dry and nav.last:
        nav.seek(nav.last)
    elif not nav.on_viewer():
        nav.open_any()

    t_start, n_ok, same = time.time(), 0, 0
    with open(log, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["idx", "date_text", "taken", "place", "saved_at", "status"])
        for i in range(start, start + max_n):
            try:
                t0 = time.time()
                date_text, iso, place = open_menu(d)
                last = nav.last
                if not dry and last and iso and last["taken"]:
                    older = iso < last["taken"] if not back else iso > last["taken"]
                    if older:
                        close_menu(d)
                        raise Abort(f"landed on an older memory ({date_text}) than the last "
                                    f"saved one ({last['date_text']})")
                    same = same + 1 if (iso == last["taken"] and place == last["place"]) else 0
                    if same >= 3:
                        close_menu(d)
                        print("Same memory three times: this is the newest one. Done.")
                        break
                if not iso:  # keep a picture of the menu so the date can be read by hand
                    (SHOTS_DIR / f"{i:05d}_nodate.png").write_bytes(screenshot(d))
                if dry:
                    close_menu(d)
                    saved_at, status = datetime.now().isoformat(timespec="seconds"), "dry"
                else:
                    try:
                        saved_at, status = save_current(d, size), "ok"
                    except SkipSound:
                        saved_at, status = "", "skip_sound"
                row = [i, date_text, iso, place, saved_at, status]
                w.writerow(row)
                f.flush()
                nav.last = dict(zip(["idx", "date_text", "taken", "place", "saved_at", "status"],
                                    map(str, row)))
                n_ok += 1
                rate = (time.time() - t_start) / n_ok
                print(f"#{i} {iso or '??'}  {place or '-'}  ({date_text!r})  {status}"
                      f"  {time.time() - t0:.1f}s  cell {nav.cur}  avg {rate:.1f}s")
                if nav.cur == 0 and not back:
                    print("That was the newest memory (grid cell 0). Done.")
                    break
                nav.step()
            except Exception as e:
                w.writerow([i, "", "", "", datetime.now().isoformat(timespec="seconds"),
                            f"failed:{type(e).__name__}:{str(e)[:80]}"])
                f.flush()
                (SHOTS_DIR / f"{i:05d}_fail.png").write_bytes(screenshot(d))
                print(f"#{i} stopped: {e}. Screenshot shots/{i:05d}_fail.png. "
                      "Nothing was sent. Run again to resume (from a memory or the grid).")
                break
    d.quit()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["inspect", "dry", "run"])
    ap.add_argument("name", nargs="?", default="screen", help="name for inspect output")
    ap.add_argument("--max", type=int, default=300)
    ap.add_argument("--back", action="store_true", help="go to OLDER memories instead")
    a = ap.parse_args()
    if a.mode == "inspect":
        inspect(a.name)
    else:
        run(a.max, dry=(a.mode == "dry"), back=a.back)
