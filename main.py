import asyncio
import sys
from datetime import datetime

from bleak import BleakClient, BleakScanner

import db

LBF_TO_N = 4.4482216


def uuid(short):
    return f"ce06{short:04x}-43e5-11e4-916c-0800200c9a66"


SVC_ROWING = uuid(0x0030)
CHAR_MULTIPLEXED = uuid(0x0080)  # duplicates the others, so it is skipped

# PM5 workout type -> code in db.WORKOUT_TYPES
PM5_WORKOUT_CODE = {
    0: "just_row",
    1: "just_row",
    2: "fixed_distance",
    3: "fixed_distance",
    4: "fixed_time",
    5: "fixed_time",
    6: "interval_time",
    7: "interval_distance",
    8: "variable_interval",
    9: "variable_interval",
    10: "fixed_calorie",
    11: "fixed_wattminute",
    12: "interval_calorie",
}
INTERVAL_TYPES = {6, 7, 8, 9, 12}
WORK_INTERVAL_TYPES = {0, 1, 6, 8}  # time, distance, calories, watt-min (not rest)

started_at = datetime.now().isoformat(timespec="seconds")
strokes = {}
raw_packets = []  # (timestamp, short char id, bytes)
state = {
    "spm": 0,
    "last_stroke": 0,
    "curve_buf": {},
    "wtype": None,  # PM5 workout type
    "target": {},  # session-level target
    "interval": 0,  # PM5 interval count (0-based)
    "intervals": {},  # interval count -> target dict
    "locked": False,  # stop updating the target once rowing starts
}


def decode_target(dtype, value):
    if dtype == 0:
        return {"time_s": value / 100.0}
    if dtype == 1:
        return {"calories": value}
    if dtype == 2:
        return {"distance_m": float(value)}
    return {}  # watt-minutes: no column for it


def row(n):
    r = strokes.setdefault(
        n,
        {
            "ts": datetime.now().isoformat(timespec="milliseconds"),
            "distance_m": 0.0,
            "spm": 0,
            "watts": 0,
            "force": [],
        },
    )
    if state["wtype"] in INTERVAL_TYPES:
        r.setdefault("interval", state["interval"] + 1)  # DB is 1-based
    return r


# ---------------------------------------------------------------- parsers
def on_general(_, d):
    if len(d) < 18:
        return
    wtype, itype = d[6], d[7]
    dur = d[14] | d[15] << 8 | d[16] << 16
    dtype = d[17]

    if not state["locked"]:
        state["wtype"] = wtype
        if wtype not in INTERVAL_TYPES:
            state["target"] = decode_target(dtype, dur)

    if wtype in INTERVAL_TYPES and itype in WORK_INTERVAL_TYPES:
        state["intervals"].setdefault(state["interval"], decode_target(dtype, dur))


def on_add_status1(_, d):
    if len(d) >= 6:
        state["spm"] = d[5]


def on_add_status2(_, d):
    if len(d) >= 4:
        state["interval"] = d[3]


def on_stroke(_, d):
    if len(d) >= 20:
        state["locked"] = True
        n = d[18] | (d[19] << 8)
        state["last_stroke"] = n
        r = row(n)
        r["distance_m"] = (d[3] | d[4] << 8 | d[5] << 16) / 10.0
        r["spm"] = state["spm"]
        print(f"Stroke {n}: {r['distance_m']:.1f} m | {r['spm']} spm | {r['watts']} W")


def on_add_stroke(_, d):
    if len(d) >= 9:
        n = d[7] | (d[8] << 8)
        row(n)["watts"] = d[3] | (d[4] << 8)


def on_force(_, d):
    # Header: byte 0 = (packet count << 4 | word count), byte 1 = sequence number
    total, words, seq = d[0] >> 4, d[0] & 0x0F, d[1]
    buf = state["curve_buf"]
    buf[seq] = [d[2 + 2 * i] | (d[3 + 2 * i] << 8) for i in range(words)]
    if len(buf) >= total:  # curve complete
        pts = [p for k in sorted(buf) for p in buf[k]]
        row(state["last_stroke"])["force"] = [round(p * LBF_TO_N, 1) for p in pts]
        state["curve_buf"] = {}


# Characteristics with a real parser; all others are only logged raw
PARSERS = {
    uuid(0x0031): on_general,
    uuid(0x0032): on_add_status1,
    uuid(0x0033): on_add_status2,
    uuid(0x0035): on_stroke,
    uuid(0x0036): on_add_stroke,
    uuid(0x003D): on_force,
}


def make_handler(char_uuid):
    short = int(char_uuid[4:8], 16)
    parser = PARSERS.get(char_uuid)

    def handler(sender, data):
        raw_packets.append(
            (datetime.now().isoformat(timespec="milliseconds"), short, bytes(data))
        )
        if parser:
            try:
                parser(sender, data)
            except Exception as e:
                print(f"Parse error on 0x{short:04x}: {e}")

    return handler


# ------------------------------------------------------------------- main
async def main():
    print("Searching for the PM5...")
    dev = await BleakScanner.find_device_by_filter(
        lambda d, ad: SVC_ROWING in (ad.service_uuids or [])
        or bool(d.name and "PM5" in d.name),
        timeout=15,
    )
    if not dev:
        print("No PM5 found. Is Bluetooth on and ErgData closed?")
        return

    stop = asyncio.Event()
    async with BleakClient(dev, disconnected_callback=lambda c: stop.set()) as client:
        subscribed = []
        for svc in client.services:
            if svc.uuid.lower() != SVC_ROWING:
                continue
            for ch in svc.characteristics:
                cu = ch.uuid.lower()
                if "notify" not in ch.properties or cu == CHAR_MULTIPLEXED:
                    continue
                await client.start_notify(ch, make_handler(cu))
                subscribed.append(f"0x{int(cu[4:8], 16):04x}")

        print(f"Subscribed to: {', '.join(subscribed)}")
        print("Recording... press Ctrl+C to stop and save.\n")
        await stop.wait()
        print("PM5 disconnected.")


def save():
    code = PM5_WORKOUT_CODE.get(state["wtype"], "unknown")
    t = state["target"]
    intervals = [state["intervals"][k] for k in sorted(state["intervals"])]

    result = db.save_session(
        started_at,
        strokes,
        workout_type=code,
        target_distance_m=t.get("distance_m"),
        target_time_s=t.get("time_s"),
        target_calories=t.get("calories"),
        intervals=intervals or None,
    )
    if result is None:
        print("No data to save.")
        return
    sid, n = result
    n_raw = db.save_raw_packets(sid, raw_packets)
    print(
        f"Saved session {sid} ({n} strokes, {code}, {n_raw} raw packets) "
        f"to {db.DB_PATH}"
    )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    finally:
        save()
        if getattr(sys, "frozen", False):
            input("\nPress Enter to close...")
