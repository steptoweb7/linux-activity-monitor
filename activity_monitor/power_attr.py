"""Per-application energy ESTIMATES. The PC total comes from the PSU; apps get a share of CPU (RAPL package energy)
and GPU (amdgpu board power) in proportion to their measured CPU time / GPU engine time. Everything else
(idle, kernel, compositor, other services, unexplained remainder) is reported as 'unattributed system'.
Apps are grouped by their systemd app scope, so every process of one application counts once."""
import os
import re
from collections import defaultdict

from . import identity

UNATTRIBUTED = "__unattributed__"
RAPL_DIR = "/sys/class/powercap/intel-rapl:0"
LAUNCHERS = ("flatpak-", "gnome-", "kde-", "snap-", "dbus-")


def app_from_cgroup(text):
    """App id from /proc/<pid>/cgroup (XDG app scope/service naming), or None for non-app processes."""
    for line in text.splitlines():
        if not line.startswith("0::"):
            continue
        for part in line[3:].split("/"):
            if not part.startswith("app-") or not part.endswith((".scope", ".service")):
                continue
            name = part.rsplit(".", 1)[0][4:]
            name = re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), name)
            name = re.sub(r"@[^@]*$", "", name)
            name = re.sub(r"-\d+$", "", name)
            m = re.fullmatch(r"steam-app(\d+)", name)
            if m:
                return f"steam_app_{m.group(1)}"
            for pre in LAUNCHERS:
                if name.startswith(pre):
                    name = name[len(pre):]
                    break
            return name or None
    return None


def split_energy(total_dc_w, total_ac_w, cpu_w, cpu_shares, gpus):
    """Turn component power + usage shares into per-app AC watts.
    cpu_w: CPU package watts (DC side) or None; cpu_shares: {app: fraction of ALL cpu time} (idle is in the denominator);
    gpus: [(gpu_watts, {app: busy fraction of wall time})]. Returns ({app: (cpu_ac_w, gpu_ac_w)}, unattributed_ac_w, scaled).
    Attributed power can never exceed the measured total (no double counting): it is scaled down instead."""
    raw = defaultdict(lambda: [0.0, 0.0])
    if cpu_w is not None and cpu_w > 0:
        for a, f in cpu_shares.items():
            raw[a][0] += cpu_w * max(0.0, min(1.0, f))
    for gw, busy in gpus:
        s = sum(max(0.0, b) for b in busy.values())
        if gw is None or gw <= 0 or s <= 0:
            continue
        frac = min(1.0, s)
        for a, b in busy.items():
            raw[a][1] += gw * frac * max(0.0, b) / s
    attributed = sum(c + g for c, g in raw.values())
    scale, scaled = 1.0, False
    if attributed > total_dc_w > 0:
        scale, scaled = total_dc_w / attributed, True
    ratio = total_ac_w / total_dc_w if total_dc_w > 0 else 1.0     # same DC->AC factor as the PC total
    out = {a: (c * scale * ratio, g * scale * ratio) for a, (c, g) in raw.items()}
    un = max(0.0, total_ac_w - sum(c + g for c, g in out.values()))
    return out, un, scaled


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def _num(path):
    t = _read(path)
    try:
        return float(t) if t is not None else None
    except ValueError:
        return None


class Telemetry:
    """Reads /proc and /sys; each tick() returns raw deltas. No state beyond the previous reading."""

    DISCOVER_EVERY = 6

    def __init__(self, proc="/proc", rapl=RAPL_DIR, hwmon="/sys/class/hwmon", uid=None):
        self.proc, self.rapl, self.hwmon = proc, rapl, hwmon
        self.uid = os.getuid() if uid is None else uid
        self.prev = None
        self.n = 0
        self.cg = {}              # pid -> (starttime, app)
        self.drm_pids = set()
        self.notes = []
        rd = _num(os.path.join(rapl, "energy_uj"))
        self.rapl_ok = rd is not None
        self.gpu_power = self._gpu_power_files()
        self.rapl_range = _num(os.path.join(rapl, "max_energy_range_uj")) or 0.0
        if not self.rapl_ok:
            self.notes.append("CPU energy counter (RAPL) is not readable: CPU time is left unattributed.")
        if not self.gpu_power:
            self.notes.append("No GPU power sensor found: GPU time is left unattributed.")

    def _gpu_power_files(self):
        out = {}
        try:
            for h in os.listdir(self.hwmon):
                d = os.path.join(self.hwmon, h)
                if (_read(os.path.join(d, "name")) or "").strip() != "amdgpu":
                    continue
                pdev = os.path.basename(os.path.realpath(os.path.join(d, "device")))
                if os.path.exists(os.path.join(d, "power1_input")) and self.rapl_ok:
                    # amdgpu reports an APU's socket power as power1_input; that already includes the CPU package
                    # measured by RAPL. Counting it again as "GPU power" would double count: leave it in the CPU figure.
                    self.notes.append(f"Integrated GPU {pdev}: its power is part of the CPU package reading and is "
                                      "not counted a second time.")
                    continue
                for f in ("power1_average", "power1_input"):
                    if os.path.exists(os.path.join(d, f)):
                        out[pdev] = os.path.join(d, f)
                        break
        except OSError:
            pass
        return out

    def _stat(self, pid):
        t = _read(f"{self.proc}/{pid}/stat")
        if not t:
            return None
        rest = t[t.rfind(")") + 2:].split()
        try:
            return int(rest[11]) + int(rest[12]), int(rest[19])        # utime+stime jiffies, starttime
        except (IndexError, ValueError):
            return None

    def _app(self, pid, start):
        c = self.cg.get(pid)
        if c and c[0] == start:
            return c[1]
        app = app_from_cgroup(_read(f"{self.proc}/{pid}/cgroup") or "")
        app = identity.canonical(app) if app else app
        self.cg[pid] = (start, app)
        return app

    def _fdinfo(self, pid):
        """{(pdev): ns} for one process, counting each DRM client once."""
        seen, out = set(), defaultdict(int)
        d = f"{self.proc}/{pid}/fdinfo"
        try:
            names = os.listdir(d)
        except OSError:
            return out
        for n in names:
            t = _read(f"{d}/{n}")
            if not t or "drm-driver" not in t:
                continue
            kv = dict(l.split(":", 1) for l in t.splitlines() if ":" in l)
            cid, pdev = kv.get("drm-client-id", "").strip(), kv.get("drm-pdev", "").strip()
            if (pdev, cid) in seen:
                continue
            seen.add((pdev, cid))
            for k, v in kv.items():
                if k.startswith("drm-engine-") and not k.startswith("drm-engine-capacity"):
                    try:
                        out[pdev] += int(v.split()[0])
                    except (ValueError, IndexError):
                        pass
        return out

    def tick(self, mono_s):
        """-> dict(dt, cpu_w, cpu_shares, gpus) or None on the first call / unusable interval."""
        self.n += 1
        total = None
        t = _read(f"{self.proc}/stat")
        if t:
            total = sum(int(x) for x in t.splitlines()[0].split()[1:9])
        rapl = _num(os.path.join(self.rapl, "energy_uj")) if self.rapl_ok else None
        jiff, gpu_ns = defaultdict(int), defaultdict(lambda: defaultdict(int))
        full = self.n % self.DISCOVER_EVERY == 1
        pids = []
        try:
            pids = [p for p in os.listdir(self.proc) if p.isdigit()]
        except OSError:
            pass
        live = set()
        for p in pids:
            try:
                if os.stat(f"{self.proc}/{p}").st_uid != self.uid:
                    continue
            except OSError:
                continue
            st = self._stat(p)
            if not st:
                continue
            app = self._app(p, st[1])
            if app is None:
                continue
            live.add(p)
            jiff[app] += st[0]
            if full or p in self.drm_pids:
                g = self._fdinfo(p)
                if g:
                    self.drm_pids.add(p)
                    for pdev, ns in g.items():
                        gpu_ns[pdev][(app, p)] += ns
                else:
                    self.drm_pids.discard(p)
        self.cg = {p: v for p, v in self.cg.items() if p in live or p not in self.cg}
        self.drm_pids &= live
        gw = {}
        for pdev, f in self.gpu_power.items():
            v = _num(f)
            gw[pdev] = None if v is None else v / 1e6
        cur = dict(mono=mono_s, total=total, rapl=rapl, jiff=dict(jiff),
                   gpu={pd: dict(m) for pd, m in gpu_ns.items()}, gw=gw)
        prev, self.prev = self.prev, cur
        if prev is None:
            return None
        dt = cur["mono"] - prev["mono"]
        if dt <= 0 or prev["total"] is None or cur["total"] is None or cur["total"] <= prev["total"]:
            return None
        cpu_w = None
        if rapl is not None and prev["rapl"] is not None:
            d = rapl - prev["rapl"]
            if d < 0 and self.rapl_range:
                d += self.rapl_range                       # counter wrapped
            if d >= 0:
                cpu_w = d / 1e6 / dt
        dtot = cur["total"] - prev["total"]
        shares = {a: max(0, j - prev["jiff"].get(a, j)) / dtot for a, j in cur["jiff"].items() if a in prev["jiff"]}
        gpus = []
        for pdev, per in cur["gpu"].items():
            busy = defaultdict(float)
            for (app, pid), ns in per.items():
                before = prev["gpu"].get(pdev, {}).get((app, pid))
                if before is not None and ns >= before:
                    busy[app] += (ns - before) / (dt * 1e9)
            gpus.append((cur["gw"].get(pdev), {a: min(1.0, b) for a, b in busy.items()}))
        return dict(dt=dt, cpu_w=cpu_w, cpu_shares=shares, gpus=gpus)


class Accumulator:
    """Adds app watts x time into hourly rows (power_apps), additive and flushed about once a minute."""

    def __init__(self, store, flush_s=60):
        self.store, self.flush_s = store, flush_s
        self.rows = defaultdict(lambda: [0.0, 0.0, 0.0])      # (hour_ms, app) -> wh, cpu_wh, gpu_wh
        self.last_utc = None
        self.last_flush = None

    def add(self, utc_ms, dt_s, per_app, unattributed_w, hour_fn):
        """per_app: {app: (cpu_w, gpu_w)} over the last dt_s seconds ending at utc_ms."""
        start = utc_ms - int(dt_s * 1000)
        h0, h1 = hour_fn(start), hour_fn(utc_ms)
        parts = [(h1, dt_s)] if h0 == h1 else [(h0, (h1 - start) / 1000), (h1, (utc_ms - h1) / 1000)]
        for hour, secs in parts:
            for app, (c, g) in per_app.items():
                if c + g <= 0:
                    continue
                r = self.rows[(hour, app)]
                r[0] += (c + g) * secs / 3600
                r[1] += c * secs / 3600
                r[2] += g * secs / 3600
            self.rows[(hour, UNATTRIBUTED)][0] += unattributed_w * secs / 3600
        if self.last_flush is None or utc_ms - self.last_flush >= self.flush_s * 1000:
            self.flush(utc_ms)

    def flush(self, utc_ms=None):
        if not self.rows:
            return
        self.store.con.executemany(
            "INSERT INTO power_apps(start_utc_ms,app_id,wh,cpu_wh,gpu_wh) VALUES(?,?,?,?,?) "
            "ON CONFLICT(start_utc_ms,app_id) DO UPDATE SET wh=wh+excluded.wh, cpu_wh=cpu_wh+excluded.cpu_wh, "
            "gpu_wh=gpu_wh+excluded.gpu_wh", [(h, a, *v) for (h, a), v in self.rows.items()])
        self.rows.clear()
        self.last_flush = utc_ms if utc_ms is not None else self.last_flush

    def discard_pending(self):
        self.rows.clear()
