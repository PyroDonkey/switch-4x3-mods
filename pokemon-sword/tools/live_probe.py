#!/usr/bin/env python3
"""Read-only live probe of Pokemon Sword 1.3.2 running in Eden (Windows).

Attaches to eden.exe with ReadProcessMemory only (never writes), finds the game's
main image in the emulator's memory, then reports:

  1. patch  - whether every enabled line of exefs/1.3.2.pchtxt is present in the live image
  2. cameras - every gfl::gfx::Camera object (size 0x100): near, far, fovy, aspect, type
               (aspect 1.7778 = still 16:9, 1.3333 = patched 4:3)
  3. --watch - repeat, printing only what changed (new/removed cameras, aspect changes)

Needs the flat image of the SAME game version as the running game:
    PKMNSW_MAIN_BIN=<workspace>\\extracted\\main.bin   (or --main-bin)

Usage:
    python tools/live_probe.py                 # one report
    python tools/live_probe.py --watch 2       # poll every 2 s, print changes
    python tools/live_probe.py --read 0x607DE8 16   # hex dump of image offset (flat-image address)

The guest base address changes every launch; this tool finds it each run.
Code written by the game's JIT cache is not visible here; only the guest image and heap are.
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import os
import struct
import sys
import threading
import time

TH32CS_SNAPPROCESS = 0x2
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
PAGE_NOACCESS = 0x01
PAGE_GUARD = 0x100

# 1.3.2 addresses (flat-image offsets); see AGENTS.md "Camera knowledge"
SIG_OFF, SIG_LEN = 0x00607D50, 48      # gfl::gfx::Camera constructor (start is not patched)
CHECK_OFF, CHECK_LEN = 0x01902000, 64  # .ro bytes, second identity check
GOT_VTABLE = 0x026159C8                # GOT slot -> Camera vtable
VTABLE_OFF = 0x02509FF0
CAM_SIZE = 0x100


class MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wt.DWORD), ("PartitionId", wt.WORD),
                ("RegionSize", ctypes.c_size_t), ("State", wt.DWORD),
                ("Protect", wt.DWORD), ("Type", wt.DWORD)]


class PE32(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", wt.LONG), ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_char * 260)]


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.restype = wt.HANDLE
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
k32.Process32First.argtypes = [wt.HANDLE, ctypes.POINTER(PE32)]
k32.Process32Next.argtypes = [wt.HANDLE, ctypes.POINTER(PE32)]
k32.CloseHandle.argtypes = [wt.HANDLE]


def find_pid(name="eden.exe"):
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    pe = PE32()
    pe.dwSize = ctypes.sizeof(PE32)
    pids = []
    ok = k32.Process32First(snap, ctypes.byref(pe))
    while ok:
        if pe.szExeFile.decode("ascii", "replace").lower() == name:
            pids.append(pe.th32ProcessID)
        ok = k32.Process32Next(snap, ctypes.byref(pe))
    k32.CloseHandle(snap)
    return pids


class Proc:
    def __init__(self, pid):
        self.pid = pid
        self.h =k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
        if not self.h:
            raise OSError(f"OpenProcess({pid}) failed: error {ctypes.get_last_error()}")

    def read(self, addr, n):
        buf = ctypes.create_string_buffer(n)
        got = ctypes.c_size_t()
        if not k32.ReadProcessMemory(self.h, ctypes.c_void_p(addr), buf, n, ctypes.byref(got)):
            return None
        return buf.raw[:got.value] if got.value == n else None

    def regions(self, min_size=0x1000):
        addr, mbi = 0, MBI()
        while k32.VirtualQueryEx(self.h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            base, size = mbi.BaseAddress or 0, mbi.RegionSize
            if (mbi.State == MEM_COMMIT and size >= min_size
                    and not mbi.Protect & (PAGE_NOACCESS | PAGE_GUARD) and mbi.Protect):
                yield base, size
            addr = base + size
            if addr >= 1 << 47:
                break

    def scan(self, patterns, align=1, chunk=64 << 20, skip=None, within=None):
        """Yield every host address where any of `patterns` occurs (hit % align == 0).

        `within=(lo, hi)` limits the search to regions starting in that host range."""
        if isinstance(patterns, bytes):
            patterns = [patterns]
        plen = max(len(p) for p in patterns)
        for base, size in self.regions(plen):
            if within and not within[0] <= base < within[1]:
                continue
            yield from self._scan_region(base, size, patterns, plen, align, chunk, skip)

    def scan_ranges(self, patterns, ranges, align=1, chunk=64 << 20, skip=None):
        """Like scan(), but over explicit (base, size) ranges only (cheap re-scans of known regions)."""
        plen = max(len(p) for p in patterns)
        for base, size in ranges:
            yield from self._scan_region(base, size, patterns, plen, align, chunk, skip)

    def _scan_region(self, base, size, patterns, plen, align, chunk, skip):
        off = 0
        while off < size:
            n = min(chunk, size - off)
            data = self.read(base + off, min(size - off, n + plen - 1 + 7))
            if data is None:
                break
            for pattern in patterns:
                pos = data.find(pattern)
                while pos != -1 and pos < n:
                    a = base + off + pos
                    if a % align == 0 and not (skip and skip[0] <= a < skip[1]):
                        yield a
                    pos = data.find(pattern, pos + 1)
            off += n

    def region_of(self, addr):
        """(base, size) of the VirtualQueryEx region containing addr, or None."""
        mbi = MBI()
        if not k32.VirtualQueryEx(self.h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            return None
        return (mbi.BaseAddress or 0, mbi.RegionSize) if mbi.State == MEM_COMMIT else None


def parse_pchtxt(path):
    """Return [(offset, bytes)] for the @enabled section."""
    out, on = [], False
    for line in open(path, encoding="utf-8"):
        s = line.split("//")[0].strip()
        if s.startswith("@enabled"):
            on = True
        elif s.startswith("@stop") or (s.startswith("@") and on and not s.startswith("@enabled")):
            on = False
        elif on and s:
            a, b = s.split()[:2]
            out.append((int(a, 16), bytes.fromhex(b)))
    return out


def got_vtable(proc, base):
    """Relocated Camera vtable address (guest) from the image's GOT, or 0 if not loaded."""
    q = proc.read(base + GOT_VTABLE, 8)
    return struct.unpack("<Q", q)[0] if q else 0


def is_live_image(proc, base, main_bin):
    """Signature + .ro check, and a populated GOT. Eden keeps a second, unrelocated copy
    of the image (all data zero) that passes the byte checks but has an empty GOT."""
    return (proc.read(base + SIG_OFF, SIG_LEN) == main_bin[SIG_OFF:SIG_OFF + SIG_LEN]
            and proc.read(base + CHECK_OFF, CHECK_LEN) == main_bin[CHECK_OFF:CHECK_OFF + CHECK_LEN]
            and got_vtable(proc, base) != 0)


def find_image(proc, main_bin, cache_file):
    """Host address of the live game image. Cached per eden pid: a full memory search is slow."""
    try:
        pid, base = (int(x, 0) for x in open(cache_file).read().split())
        if pid == proc.pid and is_live_image(proc, base, main_bin):
            return base
    except (OSError, ValueError):
        pass
    for h in proc.scan(main_bin[SIG_OFF:SIG_OFF + SIG_LEN], align=4):
        base = h - SIG_OFF
        if base % 0x1000 == 0 and is_live_image(proc, base, main_bin):
            with open(cache_file, "w") as f:
                f.write(f"{proc.pid} {base:#x}")
            return base
    return None


def cam_fields(raw):
    near, far, fovy, aspect = struct.unpack_from("<4f", raw, 0xC8)
    dirty, = struct.unpack_from("<B", raw, 0xD8)
    ptype, = struct.unpack_from("<I", raw, 0xDC)
    return near, far, fovy, aspect, dirty, ptype


def sane_cam(f):
    near, far, fovy, aspect, _, ptype = f
    return (0 <= near < far < 1e7 and 0 < fovy < 3.2 and 0 < aspect < 10 and ptype < 4)


def find_cameras(proc, image, vptrs, arena, ranges=None):
    """Camera objects hold a pointer to the vtable at offset 0 (the GOT value or +0x10).

    `ranges` (list of (base, size)) limits the search to known regions for fast re-scans."""
    cams = {}
    pats = [struct.pack("<Q", vp) for vp in vptrs]
    skip = (image, image + 0x2640000)
    hits = (proc.scan_ranges(pats, ranges, align=8, skip=skip) if ranges
            else proc.scan(pats, align=8, skip=skip, within=arena))
    for a in hits:
        raw = proc.read(a, CAM_SIZE)
        if raw and sane_cam(cam_fields(raw)):
            cams[a] = raw
    return cams


def describe(f):
    near, far, fovy, aspect, dirty, ptype = f
    tag = "16:9 !!" if abs(aspect - 16 / 9) < 0.01 else ("4:3 ok" if abs(aspect - 4 / 3) < 0.01 else "other")
    kind = "persp" if ptype == 0 else f"type{ptype}"
    return (f"near {near:8.1f} far {far:9.1f} fov {fovy * 180 / 3.14159265:5.1f}deg "
            f"aspect {aspect:.4f} [{tag}] {kind}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--main-bin", default=os.environ.get("PKMNSW_MAIN_BIN"))
    ap.add_argument("--pchtxt", default=os.path.join(here, "..", "mod", "Native 4x3 Aspect Ratio",
                                                       "exefs", "1.3.2.pchtxt"))
    ap.add_argument("--watch", type=float, metavar="SECONDS", help="poll and print changes")
    ap.add_argument("--rescan", type=float, default=10, help="with --watch: full camera rescan every N s")
    ap.add_argument("--read", nargs=2, metavar=("OFFSET", "LEN"), help="hex dump live image bytes")
    ap.add_argument("--hot", action="store_true",
                    help="with --watch: after the first full scan, re-scan only the memory regions that "
                         "held cameras (fast; use with --watch 0.05 --rescan 0.3 to catch short-lived cameras)")
    ap.add_argument("--pid", type=int)
    ap.add_argument("--wait", action="store_true",
                    help="keep retrying until eden.exe is running and the game image is loaded")
    args = ap.parse_args()

    if not args.main_bin or not os.path.isfile(args.main_bin):
        sys.exit("Set PKMNSW_MAIN_BIN (or --main-bin) to the 1.3.2 flat image main.bin")
    main_bin = open(args.main_bin, "rb").read()

    cache = os.path.join(os.environ.get("TEMP", "."), "pkmnsw_live_probe.cache")
    waited = False
    while True:
        pids = [args.pid] if args.pid else find_pid()
        if pids:
            proc = Proc(pids[0])
            t0 = time.time()
            image = find_image(proc, main_bin, cache)
            if image is not None:
                break
        if not args.wait:
            sys.exit("eden.exe is not running" if not pids else
                     "Live game image not found in eden.exe memory (is Pokemon Sword 1.3.2 booted past "
                     "the first load, and is PKMNSW_MAIN_BIN 1.3.2? Use --wait to keep trying)")
        if not waited:
            print("waiting for eden.exe + the game image (start the game now)...")
            waited = True
        time.sleep(5)
    print(f"eden.exe pid {pids[0]}; image host base 0x{image:X} (found in {time.time() - t0:.1f}s)")

    if args.read:
        off, n = int(args.read[0], 0), int(args.read[1], 0)
        data = proc.read(image + off, n) or b""
        for i in range(0, len(data), 16):
            row = data[i:i + 16]
            print(f"{off + i:08X}  {row.hex(' ')}")
        return

    # 1. patch status
    if os.path.isfile(args.pchtxt):
        lines = parse_pchtxt(args.pchtxt)
        bad = [(a, w) for a, w in lines if proc.read(image + a, len(w)) != w]
        print(f"patch: {len(lines) - len(bad)}/{len(lines)} enabled lines present in live image"
              + ("" if not bad else "  MISSING: " + ", ".join(f"{a:08X}" for a, _ in bad[:8])))
    else:
        print(f"patch: {args.pchtxt} not found, skipped")

    # 2. camera vtable value from the GOT (guest address; relocated by the game at boot)
    q = got_vtable(proc, image)
    guest_base = q - VTABLE_OFF
    print(f"GOT 0x{GOT_VTABLE:08X} = 0x{q:X}  -> guest image base 0x{guest_base:X}"
          + ("" if guest_base % 0x1000 == 0 else "  (not page aligned; vtable offset guess may differ)"))
    vptrs = [q, q + 0x10]
    # Eden maps guest memory as one host arena: host = arena + guest. Limit scans to it.
    arena_base = image - guest_base
    arena = (arena_base, arena_base + (1 << 39))

    def report(cams, prev=None):
        fields = {a: cam_fields(r) for a, r in cams.items()}
        if prev is None:
            print(f"cameras: {len(fields)}")
            for a in sorted(fields):
                print(f"  0x{a:012X}  {describe(fields[a])}")
        else:
            for a in sorted(set(fields) | set(prev)):
                if a not in prev:
                    print(f"  + 0x{a:012X}  {describe(fields[a])}")
                elif a not in fields:
                    print(f"  - 0x{a:012X}  (gone)")
                elif fields[a] != prev[a]:
                    print(f"  ~ 0x{a:012X}  {describe(fields[a])}")
        return fields

    t0 = time.time()
    cams = find_cameras(proc, image, vptrs, arena)
    print(f"(camera scan {time.time() - t0:.1f}s)")
    prev = report(cams)
    if not args.watch:
        return

    hot_set, hot_lock = set(), threading.Lock()
    if args.hot:
        def add_hot(found):
            with hot_lock:
                hot_set.update(r for r in (proc.region_of(a) for a in found) if r)

        def full_scan_loop():            # keeps discovering regions that later get cameras
            while True:
                add_hot(find_cameras(proc, image, vptrs, arena))
                time.sleep(1)

        add_hot(cams)
        threading.Thread(target=full_scan_loop, daemon=True).start()
        print(f"hot mode: {len(hot_set)} regions re-scanned every {args.rescan}s; a background full scan "
              f"adds regions as new cameras appear")
    print(f"watching every {args.watch}s, {'hot-region' if args.hot else 'full'} rescan every {args.rescan}s; Ctrl+C to stop")
    last_scan = time.time()
    try:
        while True:
            time.sleep(args.watch)
            if time.time() - last_scan >= args.rescan:
                if args.hot:
                    with hot_lock:
                        hot = sorted(hot_set)
                    cams = find_cameras(proc, image, vptrs, arena, hot)
                else:
                    cams = find_cameras(proc, image, vptrs, arena)
                last_scan = time.time()
            else:
                cams = {a: proc.read(a, CAM_SIZE) for a in cams}
                cams = {a: r for a, r in cams.items() if r and sane_cam(cam_fields(r))}
            cur = {a: cam_fields(r) for a, r in cams.items()}
            if cur != prev:
                now = time.time()
                print(time.strftime("[%H:%M:%S]", time.localtime(now)) + f".{int(now * 1000) % 1000:03d}")
                prev = report(cams, prev)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
