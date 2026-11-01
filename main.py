import asyncio
import sys
from datetime import datetime

from bleak import BleakClient, BleakScanner

import db

LBF_TO_N = 4.4482216


def uuid(short):
    return f"ce06{short:04x}-43e5-11e4-916c-0800200c9a66"


SVC_ROWING = uuid(0x0030)
CHAR_ADD_1 = uuid(0x0032)    # cadence
CHAR_STROKE = uuid(0x0035)   # distance, stroke count
CHAR_ADD_STR = uuid(0x0036)  # watts, stroke count
CHAR_FORCE = uuid(0x003D)    # force curve


started_at = datetime.now().isoformat(timespec="seconds")
strokes = {}  # key = stroke count reported by the PM5
state = {"spm": 0, "last_stroke": 0, "curve_buf": {}}


def row(n):
    return strokes.setdefault(n, {
        "ts": datetime.now().isoformat(timespec="milliseconds"),
        "distance_m": 0.0, "spm": 0, "watts": 0, "force": []})


def on_add_status1(_, d):
    if len(d) >= 6:
        state["spm"] = d[5]


def on_stroke(_, d):
    if len(d) >= 20:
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
        row(state["last_stroke"])["force"] = [round(p * LBF_TO_N, 1) for p in pts]  # N
        state["curve_buf"] = {}


async def main():
    print("Searching for the PM5...")
    dev = await BleakScanner.find_device_by_filter(
        lambda d, ad: SVC_ROWING in (ad.service_uuids or [])
        or bool(d.name and "PM5" in d.name),
        timeout=15)
    if not dev:
        print("No PM5 found. Is Bluetooth on and ErgData closed?")
        return

    stop = asyncio.Event()
    async with BleakClient(dev, disconnected_callback=lambda c: stop.set()) as client:
        await client.start_notify(CHAR_ADD_1, on_add_status1)
        await client.start_notify(CHAR_STROKE, on_stroke)
        await client.start_notify(CHAR_ADD_STR, on_add_stroke)
        await client.start_notify(CHAR_FORCE, on_force)
        print("Recording... press Ctrl+C to stop and save.\n")
        await stop.wait()
        print("PM5 disconnected.")


def save():
    result = db.save_session(started_at, strokes)
    if result is None:
        print("No data to save.")
    else:
        sid, n = result
        print(f"Saved session {sid} ({n} strokes) to {db.DB_PATH}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    finally:
        save()
        if getattr(sys, "frozen", False):
            input("\nPress Enter to close...")
