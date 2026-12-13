"""Imports the PC's power history (boots, shutdowns, restarts, sleeps) from the systemd journal into pc_boots/pc_sleeps.
Real data only: if journalctl is unavailable nothing is invented. Re-running is idempotent."""
import json
import re
import subprocess

END_KIND = {"powering down": "shutdown", "halting": "shutdown", "rebooting": "restart"}


def _run(args, timeout=30):
    r = subprocess.run(["journalctl", "--no-pager", "-o", "json", *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "journalctl failed")
    text = r.stdout.strip()
    if text.startswith("["):                      # --list-boots prints one JSON array
        return json.loads(text)
    out = []
    for line in text.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def _msg(e):
    m = e.get("MESSAGE", "")
    return m if isinstance(m, str) else bytes(m).decode("utf-8", "replace")


def parse_boots(entries):
    """journalctl --list-boots -o json entries -> [(boot_id, start_ms, last_ms)]."""
    return [(e["boot_id"], int(e["first_entry"]) // 1000, int(e["last_entry"]) // 1000) for e in entries
            if e.get("boot_id") and e.get("first_entry") and e.get("last_entry")]


TARGET_KIND = {"poweroff": "shutdown", "halt": "shutdown", "reboot": "restart", "kexec": "restart"}


def parse_end_kinds(logind, pid1, shutdown_helper):
    """How each boot ended. Priority: PID 1 target reached, then logind, then 'systemd-shutdown ran' (orderly, type
    unknown -> shutdown). A boot with none of these ended unexpectedly (power loss, crash, forced off)."""
    out = {}
    for e in shutdown_helper:
        if e.get("_BOOT_ID"):
            out[e["_BOOT_ID"]] = "shutdown"
    for e in logind:
        m = re.search(r"System is (powering down|halting|rebooting)", _msg(e))
        if m and e.get("_BOOT_ID"):
            out[e["_BOOT_ID"]] = END_KIND[m.group(1)]
    for e in pid1:
        m = re.search(r"Reached target (poweroff|halt|reboot|kexec)\.target", _msg(e))
        if m and e.get("_BOOT_ID"):
            out[e["_BOOT_ID"]] = TARGET_KIND[m.group(1)]
    return out


def parse_sleeps(entries):
    """systemd-sleep messages -> [(boot_id, start_ms, end_ms|None, kind)]; a start without a return stays open."""
    out, open_ = [], {}
    for e in sorted(entries, key=lambda x: int(x.get("__REALTIME_TIMESTAMP", 0))):
        m, b, t = _msg(e), e.get("_BOOT_ID"), int(e.get("__REALTIME_TIMESTAMP", 0)) // 1000
        s = re.search(r"Performing sleep operation '([^']+)'", m)
        if s:
            if b in open_:                        # previous sleep never reported a return
                st0, kind0 = open_.pop(b)
                out.append((b, st0, None, kind0))
            open_[b] = (t, s.group(1))
            continue
        if re.search(r"System returned from sleep operation", m) and b in open_:
            st, kind = open_.pop(b)
            out.append((b, st, t, kind))
    out += [(b, st, None, kind) for b, (st, kind) in open_.items()]
    return out


def import_history(store, current_boot_id=None):
    """Returns (boots, sleeps) imported. Raises on journal errors (caller logs; nothing is half-written)."""
    boots = parse_boots(_run(["--list-boots"]))
    kinds = parse_end_kinds(
        _run(["_SYSTEMD_UNIT=systemd-logind.service", "-g", "System is (powering down|halting|rebooting)"]),
        _run(["_PID=1", "-g", r"Reached target (poweroff|halt|reboot|kexec)\.target"]),
        _run(["-t", "systemd-shutdown", "-g", "Sending SIGTERM to remaining processes"]))
    current_boot_id = (current_boot_id or "").replace("-", "")
    sleeps = parse_sleeps(_run(["-t", "systemd-sleep", "-g", "sleep operation"]))
    con = store.con
    for bid, start, last in boots:
        running = bid == current_boot_id
        kind = "running" if running else kinds.get(bid, "unclean")
        con.execute("INSERT INTO pc_boots(boot_id,start_ms,end_ms,end_kind) VALUES(?,?,?,?) "
                    "ON CONFLICT(boot_id) DO UPDATE SET start_ms=excluded.start_ms,end_ms=excluded.end_ms,end_kind=excluded.end_kind",
                    (bid, start, None if running else last, kind))
    for bid, st, en, kind in sleeps:
        con.execute("INSERT INTO pc_sleeps(boot_id,start_ms,end_ms,kind) VALUES(?,?,?,?) "
                    "ON CONFLICT(boot_id,start_ms) DO UPDATE SET end_ms=excluded.end_ms,kind=excluded.kind", (bid, st, en, kind))
    return len(boots), len(sleeps)
