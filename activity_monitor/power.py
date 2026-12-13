"""Power Usage & Cost: providers, AC estimation, canonical integration and tariffs (pure Python, no Qt).

One whole-system source per recorder; CPU/GPU readings are
never added to it. Energy comes from trapezoidal integration of adjacent valid samples of the same
source and boot; anything else is a gap, never zero and never extrapolated.
"""
import glob
import math
import os
from collections import namedtuple
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

HOUR_MS = 3_600_000
Reading = namedtuple("Reading", "watts counter_wh")   # counter_wh: reliable cumulative meter counter or None
MAX_PLAUSIBLE_W = 2000.0
CURVE_VERSION = "cp9020259-80plus-ref-v1"
# 80 PLUS laboratory reference points (10/20/50/100 % of a 1000 W unit), NOT guaranteed for this unit
CURVE_POINTS = ((100.0, 0.8890), (200.0, 0.9221), (500.0, 0.9282), (1000.0, 0.8997))
QUALITY_ORDER = ("measured_ac", "estimated_ac", "estimated_ac_low")
QUALITY_LABEL = {"measured_ac": "Measured AC", "estimated_ac": "Estimated AC",
                 "estimated_ac_low": "Estimated AC (low confidence)"}


def efficiency(dc_watts, points=CURVE_POINTS):
    """-> (efficiency 0..1, confident). Linear interpolation inside the tested range; outside it the nearest
    tested value is used and the result is flagged low-confidence (no extrapolation)."""
    lo, hi = points[0], points[-1]
    if dc_watts < lo[0]:
        return lo[1], False
    if dc_watts > hi[0]:
        return hi[1], False
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= dc_watts <= x1:
            return y0 + (y1 - y0) * (dc_watts - x0) / (x1 - x0), True
    return hi[1], False


def valid_watts(w):
    return isinstance(w, (int, float)) and math.isfinite(w) and 0 <= w <= MAX_PLAUSIBLE_W


# ----------------------------------------------------------------------------- providers
class Provider:
    kind = "unknown"          # plug_ac | psu_hwmon | fake
    scope = "pc"
    ac = False                # True: reading is already wall (AC) power
    model = ""
    device_key = ""

    @property
    def source_id(self):
        return f"{self.kind}:{self.device_key}"

    def read(self):
        """-> Reading, or None when unavailable (never a fake zero)."""
        raise NotImplementedError

    def diagnostics(self):
        return []


class PsuHwmonProvider(Provider):
    """Corsair HXi/RMi 'power total' (total DC output) read from the corsair-psu hwmon driver (read-only)."""
    kind, scope, ac = "psu_hwmon", "pc_dc", False

    def __init__(self, path, model="Corsair PSU", device_key=""):
        self.path, self.model, self.device_key = path, model, device_key or path
        self.error = None

    def read(self):
        try:
            with open(self.path) as f:
                watts = int(f.read().strip()) / 1_000_000   # hwmon power is in microwatts
            self.error = None
            return Reading(watts, None)
        except PermissionError as e:
            self.error = f"permission denied reading {self.path}"
            return None
        except (OSError, ValueError) as e:
            self.error = str(e)
            return None

    def diagnostics(self):
        return [f"Sensor file: {self.path}", f"Last error: {self.error or 'none'}"]


def discover_psu(root="/sys/class/hwmon"):
    """Find the Corsair PSU by hwmon *name* and the 'power total' *label*, never by a fixed index."""
    found, notes = [], []
    for d in sorted(glob.glob(os.path.join(root, "hwmon*"))):
        try:
            name = open(os.path.join(d, "name")).read().strip()
        except OSError:
            continue
        if name != "corsairpsu":
            continue
        for lab in sorted(glob.glob(os.path.join(d, "power*_label"))):
            try:
                text = open(lab).read().strip().lower()
            except OSError:
                continue
            if text == "power total":
                path = lab.replace("_label", "_input")
                model = _usb_product(d) or "Corsair PSU"
                prov = PsuHwmonProvider(path, model, os.path.realpath(os.path.join(d, "device")))
                if not os.access(path, os.R_OK):
                    notes.append(f"{path} is not readable by this user (permissions).")
                found.append(prov)
                break
        else:
            notes.append(f"{d}: no 'power total' label found; refusing to guess a channel.")
    return found, notes


def _usb_product(hwmon_dir):
    dev = os.path.realpath(os.path.join(hwmon_dir, "device"))
    for _ in range(4):
        p = os.path.join(dev, "product")
        if os.path.exists(p):
            try:
                return open(p).read().strip()
            except OSError:
                return None
        dev = os.path.dirname(dev)
    return None


def discover(setting="auto"):
    """Priority: AC smart plug (not implemented yet) > PSU hwmon. -> (provider|None, diagnostics)"""
    notes = []
    if setting == "off":
        return None, ["Power monitoring is switched off."]
    psus, n = discover_psu()
    notes += n
    if psus:
        return psus[0], notes
    notes.append("No whole-system power source found (no AC smart plug, no Corsair PSU hwmon).")
    return None, notes


class FakeProvider(Provider):
    kind = "fake"

    def __init__(self, ac=True, device_key="fake0", scope="pc"):
        self.ac, self.device_key, self.scope = ac, device_key, scope
        self.value = 100.0          # set to None to simulate an unplugged meter
        self.counter = None

    def read(self):
        return None if self.value is None else Reading(self.value, self.counter)


# ----------------------------------------------------------------------------- tariffs
def _dec(x):
    return Decimal(str(x))


def tariff_for_range(tariffs, a_ms, b_ms):
    """Split [a,b) over the tariff history -> [(start, end, Decimal price_per_kwh | None, confirmed)]. A part
    with no tariff yields None (cost unavailable, never silently priced)."""
    pieces, cur = [], a_ms
    ts = sorted(tariffs, key=lambda t: t["valid_from_ms"])
    cuts = sorted({t["valid_from_ms"] for t in ts} | {t["valid_to_ms"] for t in ts if t["valid_to_ms"]})
    bounds = [a_ms] + [c for c in cuts if a_ms < c < b_ms] + [b_ms]
    for s, e in zip(bounds, bounds[1:]):
        hit = [t for t in ts if t["valid_from_ms"] <= s and (t["valid_to_ms"] is None or s < t["valid_to_ms"])]
        t = hit[-1] if hit else None
        pieces.append((s, e, _dec(t["price_per_kwh"]) if t else None, bool(t and t["confirmed"])))
    return pieces


def cost_for(tariffs, a_ms, b_ms, wh):
    """Cost for `wh` spread evenly over [a,b); None if any part lacks a tariff. Decimal arithmetic."""
    if b_ms <= a_ms:
        return Decimal(0)
    total, span = Decimal(0), Decimal(b_ms - a_ms)
    for s, e, price, _c in tariff_for_range(tariffs, a_ms, b_ms):
        if price is None:
            return None
        total += _dec(wh) / Decimal(1000) * (Decimal(e - s) / span) * price
    return total


def money(x):
    return None if x is None else Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def validate_new_tariff(existing, new):
    """No overlaps; returns an error string or None."""
    a = new["valid_from_ms"]
    b = new.get("valid_to_ms") or float("inf")
    for t in existing:
        ta, tb = t["valid_from_ms"], t["valid_to_ms"] or float("inf")
        if a < tb and ta < b:
            return "Tariff period overlaps an existing tariff."
    try:
        if _dec(new["price_per_kwh"]) <= 0:
            return "Price must be greater than zero."
    except Exception:
        return "Invalid price."
    return None


# ----------------------------------------------------------------------------- recorder
def hour_start_ms(t_ms):
    loc = datetime.fromtimestamp(t_ms / 1000).astimezone()
    into = (loc.minute * 60 + loc.second) * 1000 + loc.microsecond // 1000
    return t_ms - into


class _Acc:
    __slots__ = ("start", "end", "wh", "covered", "peak", "quality", "hour")


class PowerRecorder:
    def __init__(self, store, provider, clock, boot_id=None, interval_s=5, curve=None, calibration=1.0):
        self.store, self.provider, self.clock, self.boot_id = store, provider, clock, boot_id
        self.interval_s, self.calibration = interval_s, calibration
        self.curve = curve                       # callable(dc_w) -> (eff, confident); default 80 PLUS reference
        self.prev = None                         # (mono_ms, utc_ms, ac_w, quality)
        self.acc = None
        self.suspended = False
        self.last_error = None
        self.last_live = None                    # (utc_ms, watts_dc_or_ac, ac_w, quality)
        self._lost_since = None
        self._cursor = None
        self._method = "measured_ac"
        self.tariffs = self._load_tariffs()
        if provider:
            store.con.execute("INSERT OR IGNORE INTO power_sources(id,kind,device_key,scope,model) VALUES(?,?,?,?,?)",
                              (provider.source_id, provider.kind, provider.device_key, provider.scope, provider.model))

    def _load_tariffs(self):
        cols = ("id", "valid_from_ms", "valid_to_ms", "price_per_kwh", "vat_included", "daily_fee", "confirmed", "source")
        return [dict(zip(cols, r)) for r in self.store.con.execute(
            "SELECT id,valid_from_ms,valid_to_ms,price_per_kwh,vat_included,daily_fee,confirmed,source FROM power_tariffs")]

    def reload_tariffs(self):
        self.tariffs = self._load_tariffs()

    # -- conversion
    def _to_ac(self, watts):
        """-> (ac_watts, quality, method). DC readings are converted with the efficiency curve."""
        if self.provider.ac:
            return watts * self.calibration, "measured_ac", "measured_ac"
        eff, ok = (self.curve or efficiency)(watts)
        return watts / eff * self.calibration, ("estimated_ac" if ok else "estimated_ac_low"), "estimated_ac"

    # -- sampling
    def sample(self):
        """Take one reading; returns the live tuple or None. Safe to call on a timer."""
        if self.provider is None:
            return None
        m, u = self.clock.mono_ms(), self.clock.utc_ms()
        rd = self.provider.read()
        if rd is None or not valid_watts(rd.watts):
            self.last_error = "sensor unavailable" if rd is None else "implausible value rejected"
            self._break("sensor-unavailable")
            return None
        self.last_error = None
        ac, quality, method = self._to_ac(rd.watts)
        self.store.con.execute(
            "INSERT OR IGNORE INTO power_samples(source_id,boot_id,utc_ms,mono_ns,watts,counter_wh,quality) "
            "VALUES(?,?,?,?,?,?,?)", (self.provider.source_id, self.boot_id, u, m * 1_000_000, rd.watts,
                                       rd.counter_wh, quality))
        self.last_live = (u, rd.watts, ac, quality)
        if self._lost_since is not None:
            self._gap(self._lost_since, u, "sensor-unavailable")   # unplug / permission loss: a gap, not zero
            self._lost_since = None
        prev = self.prev
        if prev is not None:
            dm, du = m - prev[0], u - prev[1]
            if self.suspended:
                self._gap(prev[1], u, "sleep")
                prev = None
            elif dm > 3 * self.interval_s * 1000:
                self._gap(prev[1], u, "missed-samples")
                prev = None
            elif abs(du - dm) > 2000:
                self._gap(prev[1], u, "clock-jump")      # ambiguous wall mapping: do not integrate
                prev = None
        self.suspended = False
        if prev is not None:
            self._integrate(prev, (m, u, ac, quality), method)
        self.prev = (m, u, ac, quality)
        return self.last_live

    def _break(self, reason):
        """Sensor lost: close the open accumulator and forget the baseline; the gap is recorded on recovery."""
        self._flush()
        self._cursor = None
        if self.prev is not None and self._lost_since is None:
            self._lost_since = self.prev[1]
        self.prev = None

    def _gap(self, a, b, reason):
        self._flush()
        self._cursor = None
        a, b = min(a, b), max(a, b)            # a backwards wall-clock jump is still an (ambiguous) gap
        if b > a:
            self.store.con.execute("INSERT INTO power_gaps(start_utc_ms,end_utc_ms,reason) VALUES(?,?,?)", (a, b, reason))

    def _integrate(self, p0, p1, method):
        dm = p1[0] - p0[0]
        if dm <= 0:
            return
        cur = self._cursor
        start = cur if cur is not None and abs(cur - p0[1]) <= 1500 else p0[1]   # keep chains contiguous
        end = start + dm                                  # monotonic duration is authoritative
        self._cursor = end
        total_wh = (p0[2] + p1[2]) / 2 * (dm / 1000) / 3600
        peak = max(p0[2], p1[2])
        worst = max((p0[3], p1[3]), key=QUALITY_ORDER.index)
        t = start
        while t < end:
            hs = hour_start_ms(t)
            piece_end = min(end, _next_hour(t))
            wh = total_wh * (piece_end - t) / dm
            self._add(hs, t, piece_end, wh, peak, worst, method)
            t = piece_end

    def _add(self, hour, a, b, wh, peak, quality, method):
        acc = self.acc
        if acc is not None and (acc.hour != hour or acc.end != a):
            self._flush()
            acc = None
        if acc is None:
            acc = self.acc = _Acc()
            acc.hour, acc.start, acc.end, acc.wh, acc.covered, acc.peak, acc.quality = hour, a, a, 0.0, 0.0, 0.0, quality
            self._method = method
        acc.end = b
        acc.wh += wh
        acc.covered += (b - a) / 1000
        acc.peak = max(acc.peak, peak)
        acc.quality = max((acc.quality, quality), key=QUALITY_ORDER.index)
        if acc.covered >= 60:
            self._flush()

    def _flush(self):
        acc, self.acc = self.acc, None
        if acc is None or acc.end <= acc.start:
            return
        con, src = self.store.con, self.provider.source_id
        con.execute("BEGIN IMMEDIATE")
        try:
            cur = con.execute(
                "INSERT OR IGNORE INTO power_segments(source_id,start_utc_ms,end_utc_ms,energy_wh,method,quality,"
                "curve_version,covered_s,peak_w) VALUES(?,?,?,?,?,?,?,?,?)",
                (src, acc.start, acc.end, acc.wh, self._method, acc.quality,
                 None if self.provider.ac else CURVE_VERSION, acc.covered, acc.peak))
            if cur.rowcount:                              # idempotent: a duplicate segment changes nothing
                cost = cost_for(self.tariffs, acc.start, acc.end, acc.wh)
                con.execute(
                    "INSERT INTO power_buckets(start_utc_ms,end_utc_ms,energy_wh,covered_s,peak_w,cost,quality) "
                    "VALUES(?,?,?,?,?,?,?) ON CONFLICT(start_utc_ms) DO UPDATE SET "
                    "energy_wh=energy_wh+excluded.energy_wh, covered_s=covered_s+excluded.covered_s, "
                    "peak_w=MAX(COALESCE(peak_w,0),COALESCE(excluded.peak_w,0)), "
                    "cost=CASE WHEN cost IS NULL OR excluded.cost IS NULL THEN NULL "
                    "ELSE cost+excluded.cost END, quality=excluded.quality",
                    (acc.hour, acc.hour + HOUR_MS, acc.wh, acc.covered, acc.peak,
                     None if cost is None else float(cost), acc.quality))
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise

    # -- lifecycle
    def suspend(self, going_to_sleep):
        """PrepareForSleep: flush before sleep; on resume restart the baseline (sleep is a gap, not zero)."""
        if going_to_sleep:
            self._flush()
            self.suspended = True
        else:
            self.suspended = True   # next valid sample records the gap and restarts integration

    def shutdown(self):
        self._flush()
        self.prev = None

    def prune(self, raw_days):
        cutoff = self.clock.utc_ms() - raw_days * 86_400_000
        self.store.con.execute("DELETE FROM power_samples WHERE utc_ms < ?", (cutoff,))

    def recalc_costs(self, a_ms=0, b_ms=None):
        """Explicit tariff correction: rebuild bucket costs from segments (never done implicitly)."""
        self.reload_tariffs()
        con = self.store.con
        b_ms = b_ms or 2**62
        con.execute("BEGIN IMMEDIATE")
        buckets = {}
        for s, e, wh in con.execute("SELECT start_utc_ms,end_utc_ms,energy_wh FROM power_segments "
                                    "WHERE end_utc_ms > ? AND start_utc_ms < ?", (a_ms, b_ms)):
            c = cost_for(self.tariffs, s, e, wh)
            h = hour_start_ms(s)
            prev = buckets.get(h, Decimal(0))
            buckets[h] = None if (c is None or prev is None) else prev + c
        for h, c in buckets.items():
            con.execute("UPDATE power_buckets SET cost=? WHERE start_utc_ms=?", (None if c is None else float(c), h))
        con.execute("COMMIT")


def _next_hour(t_ms):
    """Start of the next local hour after t (handles zones whose hours start at :30)."""
    return hour_start_ms(t_ms) + HOUR_MS


def choose(providers):
    """Whole-system source by priority: AC plug first, then PSU, then anything else. One source only;
    component readings (GPU/CPU) are diagnostics and are never added."""
    rank = {"plug_ac": 0, "psu_hwmon": 1, "fake": 2}
    ok = [p for p in providers if p.scope in ("pc", "pc_dc")]
    return sorted(ok, key=lambda p: (not p.ac, rank.get(p.kind, 9)))[0] if ok else None
