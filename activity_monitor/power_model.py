"""Read-side view-model for the Power Usage page (no Qt). All numbers come from power_buckets."""
from collections import defaultdict, namedtuple
from datetime import datetime, timedelta
from decimal import Decimal

from . import identity, power as P
from . import power_attr
from . import usage
from .model import Bar

COVERAGE_OK = 0.8     # below this a comparison is "unavailable": inadequate coverage
PowerView = namedtuple("PowerView", "period first last energy_wh cost cost_partial avg_w peak_w coverage covered_s "
                                    "elapsed_s bars quality has_data compare live tariff note first_data info")


def _scalar(store, sql, args=()):
    try:
        return store.con.execute(sql, args).fetchone()
    except Exception:       # power tables missing (collector not migrated yet): treated as no data
        return None


def totals(store, a_ms, b_ms):
    """-> dict(energy_wh, covered_s, peak_w, cost(Decimal|None), missing_cost(bool), quality)."""
    out = dict(energy_wh=0.0, covered_s=0.0, peak_w=0.0, cost=Decimal(0), missing=False, quality=None)
    try:
        rows = store.con.execute("SELECT energy_wh,covered_s,peak_w,cost,quality FROM power_buckets "
                                 "WHERE start_utc_ms >= ? AND start_utc_ms < ?", (a_ms, b_ms)).fetchall()
    except Exception:
        rows = []
    any_cost = False
    for wh, cov, peak, cost, q in rows:
        out["energy_wh"] += wh
        out["covered_s"] += cov
        out["peak_w"] = max(out["peak_w"], peak or 0)
        if cost is None:
            if wh > 0:
                out["missing"] = True
        else:
            any_cost = True
            out["cost"] += Decimal(str(cost))
        out["quality"] = q if out["quality"] is None else max((out["quality"], q), key=P.QUALITY_ORDER.index)
    if not any_cost:
        out["cost"] = None
    return out


def first_power_ms(store):
    row = _scalar(store, "SELECT MIN(start_utc_ms) FROM power_buckets")
    return row[0] if row and row[0] else None


def current_tariff(store, now_ms):
    cols = ("id", "valid_from_ms", "valid_to_ms", "price_per_kwh", "vat_included", "daily_fee", "confirmed", "source")
    try:
        ts = [dict(zip(cols, r)) for r in store.con.execute(
            "SELECT id,valid_from_ms,valid_to_ms,price_per_kwh,vat_included,daily_fee,confirmed,source FROM power_tariffs")]
    except Exception:
        return None, []
    hit = [t for t in ts if t["valid_from_ms"] <= now_ms and (t["valid_to_ms"] is None or now_ms < t["valid_to_ms"])]
    return (sorted(hit, key=lambda t: t["valid_from_ms"])[-1] if hit else None), ts


def live_reading(store, now_ms, interval_s=5, calibration=1.0):
    row = _scalar(store, "SELECT s.utc_ms, s.watts, s.quality, p.kind FROM power_samples s "
                         "JOIN power_sources p ON p.id = s.source_id ORDER BY s.id DESC LIMIT 1")
    if not row:
        return None
    utc, watts, quality, kind = row
    ac = watts * calibration if kind == "plug_ac" else watts / P.efficiency(watts)[0] * calibration
    return dict(utc_ms=utc, dc_w=watts, ac_w=ac, quality=quality, kind=kind,
                stale=(now_ms - utc) > max(3 * interval_s, 15) * 1000)


def _bar_parts(buckets, unit):
    """buckets: list of (energy_wh, cost, quality) -> [(series, value)] value in mWh or milli-currency-units (ints)."""
    acc = defaultdict(float)
    for wh, cost, q in buckets:
        acc[q] += wh * 1000 if unit == "energy" else (float(cost) * 1000 if cost is not None else 0)
    return sorted(((q, int(round(v))) for q, v in acc.items() if v > 0),
                  key=lambda kv: P.QUALITY_ORDER.index(kv[0]))


def build(store, period, anchor, unit="energy", now_ms=None, calibration=1.0, interval_s=5, with_compare=True):
    now_ms = now_ms or int(datetime.now().timestamp() * 1000)
    today = datetime.fromtimestamp(now_ms / 1000).astimezone().date()
    first, last = usage.period_range(period, anchor)
    a, b = usage.range_ms(first, last)
    tot = totals(store, a, b)
    fp = first_power_ms(store)
    started = max(a, fp) if fp else a
    elapsed = max(0, (min(b, now_ms) - started) / 1000) if fp else 0
    coverage = min(1.0, tot["covered_s"] / elapsed) if elapsed > 0 else 0.0
    avg_w = tot["energy_wh"] * 3600 / tot["covered_s"] if tot["covered_s"] > 0 else None

    try:
        rows = store.con.execute("SELECT start_utc_ms,energy_wh,cost,quality,covered_s FROM power_buckets "
                                 "WHERE start_utc_ms >= ? AND start_utc_ms < ?", (a, b)).fetchall()
    except Exception:
        rows = []
    by_hour = {r[0]: r for r in rows}
    bars, info = [], {}
    if period == "day":
        for d, h, off, _ms in _hour_slots(a, b):
            hs = _hs(d, h, off)
            r = by_hour.get(hs)
            parts = _bar_parts([(r[1], None if r[2] is None else Decimal(str(r[2])), r[3])], unit) if r else []
            future = hs >= now_ms
            bars.append(Bar((d, h, off), f"{h:02d}", sum(v for _, v in parts), parts, future,
                            (not future) and not r))
            if r:
                info[(d, h, off)] = dict(wh=r[1], cost=r[2], covered_s=r[4], span_s=min(3600, max(0, (now_ms - hs) / 1000)))
    else:
        d = first
        while d <= last:
            da, db = usage.range_ms(d, d)
            day_rows = [r for s, r in by_hour.items() if da <= s < db]
            parts = _bar_parts([(r[1], None if r[2] is None else Decimal(str(r[2])), r[3]) for r in day_rows], unit)
            future = da >= now_ms
            label = d.strftime("%a")[0] if period == "week" else str(d.day)
            bars.append(Bar(d, label, sum(v for _, v in parts), parts, future, (not future) and not day_rows))
            if day_rows:
                costs = [r[2] for r in day_rows]
                info[d] = dict(wh=sum(r[1] for r in day_rows), cost=None if any(c is None for c in costs) else sum(costs),
                               covered_s=sum(r[4] for r in day_rows), span_s=max(0, (min(db, now_ms) - max(da, fp or da)) / 1000))
            d += timedelta(days=1)

    interval = b > now_ms >= a
    compare = _compare(store, period, anchor, tot, coverage, interval, now_ms) if with_compare else None
    tariff, _all = current_tariff(store, now_ms)
    note = ""
    if tot["energy_wh"] > 0 and coverage < COVERAGE_OK:
        note = f"Coverage {round(coverage * 100)}%: the monitor was not recording for part of this period."
    return PowerView(period, first, last, tot["energy_wh"], tot["cost"], tot["missing"], avg_w, tot["peak_w"],
                     coverage, tot["covered_s"], elapsed, bars, tot["quality"], tot["energy_wh"] > 0, compare,
                     live_reading(store, now_ms, interval_s, calibration), tariff, note,
                     datetime.fromtimestamp(fp / 1000).astimezone().date() if fp else None, info)


def _compare(store, period, anchor, cur, cur_cov, in_progress, now_ms):
    """Previous equivalent period. Energy/cost only when both periods are complete and well covered;
    an unfinished period is compared on time-weighted average power only (labelled)."""
    first, _last = usage.period_range(period, anchor)
    pf, pl = usage.period_range(period, first - timedelta(days=1))
    pa, pb = usage.range_ms(pf, pl)
    prev = totals(store, pa, pb)
    fp = first_power_ms(store)
    p_elapsed = max(0, (min(pb, now_ms) - max(pa, fp)) / 1000) if fp else 0
    p_cov = min(1.0, prev["covered_s"] / p_elapsed) if p_elapsed > 0 else 0.0
    label = {"day": "yesterday", "week": "last week", "month": "last month"}[period]
    res = dict(label=label, energy=None, cost=None, avg_w=None, note="")
    if prev["covered_s"] <= 0 or prev["energy_wh"] <= 0:
        res["note"] = f"Unavailable: no data for {label}."
        return res
    if cur["covered_s"] > 0 and prev["energy_wh"] > 0:
        cw, pw = cur["energy_wh"] * 3600 / cur["covered_s"], prev["energy_wh"] * 3600 / prev["covered_s"]
        res["avg_w"] = (cw - pw) / pw * 100
    if p_cov < COVERAGE_OK or cur_cov < COVERAGE_OK:
        res["note"] = "Energy and cost comparison unavailable: coverage below 80%."
    elif in_progress and period != "day":
        res["note"] = "Period in progress: compared on average power only, not on totals."
    elif in_progress:
        res["note"] = "Today is not finished: compared on average power only."
    else:
        res["energy"] = (cur["energy_wh"] - prev["energy_wh"]) / prev["energy_wh"] * 100
        if cur["cost"] is not None and prev["cost"] not in (None, 0) and not cur["missing"] and not prev["missing"]:
            res["cost"] = float((cur["cost"] - prev["cost"]) / prev["cost"] * 100)
    return res


def _hour_slots(a_ms, b_ms):
    seen, out = set(), []
    for d, h, off, ms in usage.hour_pieces(a_ms, b_ms):
        if (d, h, off) not in seen:
            seen.add((d, h, off)); out.append((d, h, off, ms))
    return out


def _hs(d, h, off):
    from datetime import timezone
    return int(datetime(d.year, d.month, d.day, h).replace(tzinfo=timezone(timedelta(seconds=off))).timestamp() * 1000)


def export_csv(store, path):
    """Hourly buckets with UTC and local timestamps, Wh, cost, source and quality."""
    import csv
    src = _scalar(store, "SELECT kind, model FROM power_sources ORDER BY rowid DESC LIMIT 1")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["start_utc", "start_local", "energy_wh", "cost", "covered_s", "peak_w", "source", "quality"])
        for s, wh, cost, cov, peak, q in store.con.execute(
                "SELECT start_utc_ms,energy_wh,cost,covered_s,peak_w,quality FROM power_buckets ORDER BY start_utc_ms"):
            utc = datetime.fromtimestamp(s / 1000, tz=timezone.utc)
            w.writerow([utc.isoformat(), utc.astimezone().isoformat(), f"{wh:.4f}", "" if cost is None else f"{cost:.6f}",
                        f"{cov:.0f}", "" if peak is None else f"{peak:.1f}", f"{src[0]} {src[1]}" if src else "", q])
    return path


AppRow = namedtuple("AppRow", "app_id name icon wh cpu_wh gpu_wh cost share live_w")
TopApps = namedtuple("TopApps", "rows other unattributed total_wh has_data live_ok cpu_ok scaled")


def display_for(known, app_id):
    """(name, icon) for an app id: the tracker's own app table first, then desktop files, then the raw id."""
    a = known.get(app_id) or next((v for k, v in known.items() if k.lower() == app_id.lower()), None)
    if a and a.get("name"):
        return a["name"], a.get("icon") or app_id.lower()
    ident = identity.resolve(app_id, None)
    return (ident.name, ident.icon) if ident else (app_id, app_id.lower())


def top_apps(store, a_ms, b_ms, known_apps, live=None, limit=5):
    """Top consumers over [a,b): ESTIMATED energy per application (CPU + GPU share of the PSU-measured total),
    'other apps' and the unattributed system remainder. Shares add up to 100% of attributed+unattributed energy."""
    try:
        rows = store.con.execute("SELECT start_utc_ms,app_id,wh,cpu_wh,gpu_wh FROM power_apps "
                                 "WHERE start_utc_ms >= ? AND start_utc_ms < ?", (a_ms, b_ms)).fetchall()
    except Exception:
        rows = []
    _cur, tariffs = current_tariff(store, a_ms)
    agg = defaultdict(lambda: [0.0, 0.0, 0.0, Decimal(0), False])
    for hs, app, wh, cw, gw in rows:
        r = agg[app]
        r[0] += wh; r[1] += cw; r[2] += gw
        c = P.cost_for(tariffs, hs, hs + 3_600_000, wh)
        if c is None:
            r[4] = True
        else:
            r[3] += c
    total = sum(v[0] for v in agg.values())
    live_apps = (live or {}).get("apps", {})
    live_total = (live or {}).get("ac_w")

    def mk(app, v, name=None, icon=None, live_w=None):
        n, i = (name, icon) if name else display_for(known_apps, app)
        return AppRow(app, n, icon or i, v[0], v[1], v[2], None if v[4] else v[3],
                      v[0] / total if total > 0 else 0.0, live_w)

    def lw(app):
        if live is None:
            return None
        return live_apps.get(app, {}).get("w", 0.0)

    un = agg.pop(power_attr.UNATTRIBUTED, [0.0, 0.0, 0.0, Decimal(0), False])
    ranked = sorted(agg.items(), key=lambda kv: -kv[1][0])
    top = [mk(a, v, live_w=lw(a)) for a, v in ranked[:limit]]
    rest = ranked[limit:]
    other = None
    if rest:
        ov = [sum(v[0] for _, v in rest), sum(v[1] for _, v in rest), sum(v[2] for _, v in rest),
              sum((v[3] for _, v in rest), Decimal(0)), any(v[4] for _, v in rest)]
        other = mk("__other__", ov, f"{len(rest)} other app{'s' if len(rest) != 1 else ''}", "applications-other",
                   sum(lw(a) or 0.0 for a, _ in rest) if live is not None else None)
    unr = mk(power_attr.UNATTRIBUTED, un, "System & unattributed", "computer",
             None if live is None else live.get("unattributed_w", 0.0))
    return TopApps(top, other, unr, total, bool(rows), live is not None,
                   True if live is None else bool(live.get("cpu_telemetry")), bool((live or {}).get("scaled")))
