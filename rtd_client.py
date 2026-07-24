#!/usr/bin/env python3
"""
Denver RTD GTFS-RT Client
Interfaces with the Regional Transportation District's public real-time feeds.

Feeds (no API key required):
  - Vehicle Positions  : live GPS locations for all active vehicles
  - Trip Updates       : real-time arrival/departure predictions
  - Service Alerts     : disruptions, detours, elevator outages

GTFS static data (schedule) is also available for download.

Usage:
    python3 rtd_client.py vehicles           # all active vehicles
    python3 rtd_client.py vehicles --route W # filter by route ID
    python3 rtd_client.py trips              # trip arrival predictions
    python3 rtd_client.py trips --route 15L  # filter by route ID
    python3 rtd_client.py alerts             # active service alerts
    python3 rtd_client.py download-gtfs      # download static schedule ZIP

RTD data license: https://www.rtd-denver.com/open-records/open-spatial-information/gtfs-realtime-license-agreement
"""

import argparse
import datetime
import sys
import urllib.request
from pathlib import Path
from typing import List, Optional

import requests
from google.transit import gtfs_realtime_pb2

# ---------------------------------------------------------------------------
# Feed URLs (canonical as of Fall 2025 migration)
# ---------------------------------------------------------------------------
BASE_GTFS_RT = "https://open-data.rtd-denver.com/files/gtfs-rt/rtd"

FEED_URLS = {
    "vehicles": f"{BASE_GTFS_RT}/VehiclePosition.pb",
    "trips":    f"{BASE_GTFS_RT}/TripUpdate.pb",
    "alerts":   f"{BASE_GTFS_RT}/Alerts.pb",
}

GTFS_STATIC_URL = "https://www.rtd-denver.com/files/gtfs/google_transit.zip"

HEADERS = {"Accept": "application/x-protobuf"}

# GTFS-RT current_status codes → human-readable labels
STOP_STATUS = {
    0: "INCOMING_AT",
    1: "STOPPED_AT",
    2: "IN_TRANSIT_TO",
}

# GTFS-RT cause codes for alerts
ALERT_CAUSES = {
    1: "UNKNOWN_CAUSE", 2: "OTHER_CAUSE", 3: "TECHNICAL_PROBLEM",
    4: "STRIKE", 5: "DEMONSTRATION", 6: "ACCIDENT", 7: "HOLIDAY",
    8: "WEATHER", 9: "MAINTENANCE", 10: "CONSTRUCTION",
    11: "POLICE_ACTIVITY", 12: "MEDICAL_EMERGENCY",
}

ALERT_EFFECTS = {
    1: "NO_SERVICE", 2: "REDUCED_SERVICE", 3: "SIGNIFICANT_DELAYS",
    4: "DETOUR", 5: "ADDITIONAL_SERVICE", 6: "MODIFIED_SERVICE",
    7: "OTHER_EFFECT", 8: "UNKNOWN_EFFECT", 9: "STOP_MOVED",
}


# ---------------------------------------------------------------------------
# Core fetch helper
# ---------------------------------------------------------------------------

def fetch_feed(feed_name: str) -> gtfs_realtime_pb2.FeedMessage:
    """Download and parse a GTFS-RT protobuf feed by name."""
    url = FEED_URLS[feed_name]
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as exc:
        print(f"Error fetching {feed_name} feed: {exc}", file=sys.stderr)
        sys.exit(1)

    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(resp.content)
    return feed


# ---------------------------------------------------------------------------
# Vehicle Positions
# ---------------------------------------------------------------------------

def get_vehicles(route_filter: Optional[str] = None) -> List[dict]:
    """Return a list of active vehicle positions, optionally filtered by route."""
    feed = fetch_feed("vehicles")
    vehicles = []

    for entity in feed.entity:
        if not entity.HasField("vehicle"):
            continue
        v = entity.vehicle
        route_id = v.trip.route_id if v.HasField("trip") else ""

        if route_filter and route_id.upper() != route_filter.upper():
            continue

        ts = datetime.datetime.fromtimestamp(v.timestamp) if v.timestamp else None

        vehicles.append({
            "entity_id":      entity.id,
            "vehicle_id":     v.vehicle.id,
            "vehicle_label":  v.vehicle.label,
            "route_id":       route_id,
            "trip_id":        v.trip.trip_id if v.HasField("trip") else "",
            "direction_id":   v.trip.direction_id if v.HasField("trip") else "",
            "latitude":       v.position.latitude,
            "longitude":      v.position.longitude,
            "bearing":        v.position.bearing,
            "speed_mph":      round(v.position.speed * 2.23694, 1) if v.position.speed else None,
            "stop_id":        v.stop_id,
            "stop_status":    STOP_STATUS.get(v.current_status, "UNKNOWN"),
            "timestamp":      ts.strftime("%Y-%m-%d %H:%M:%S") if ts else "N/A",
        })

    return vehicles


def print_vehicles(vehicles: List[dict]) -> None:
    if not vehicles:
        print("No active vehicles found.")
        return

    print(f"\n{'─'*80}")
    print(f"  RTD Active Vehicles  ({len(vehicles)} total)")
    print(f"{'─'*80}")
    fmt = "{:<12} {:<10} {:<10} {:<10} {:<12} {:<9} {:<8} {}"
    print(fmt.format("VEHICLE", "ROUTE", "STATUS", "STOP", "SPEED (mph)", "LAT", "LON", "LAST UPDATE"))
    print("─"*80)
    for v in vehicles:
        speed = str(v["speed_mph"]) if v["speed_mph"] is not None else "—"
        print(fmt.format(
            v["vehicle_id"][:12],
            v["route_id"][:10],
            v["stop_status"][:10],
            str(v["stop_id"])[:10],
            speed,
            f"{v['latitude']:.4f}",
            f"{v['longitude']:.4f}",
            v["timestamp"],
        ))
    print()


# ---------------------------------------------------------------------------
# Trip Updates (arrival/departure predictions)
# ---------------------------------------------------------------------------

def get_trip_updates(route_filter: Optional[str] = None) -> List[dict]:
    """Return real-time arrival/departure predictions per stop."""
    feed = fetch_feed("trips")
    updates = []

    for entity in feed.entity:
        if not entity.HasField("trip_update"):
            continue
        tu = entity.trip_update
        route_id = tu.trip.route_id

        if route_filter and route_id.upper() != route_filter.upper():
            continue

        stop_times = []
        for stu in tu.stop_time_update:
            arrival_delay   = stu.arrival.delay   if stu.HasField("arrival") else None
            departure_delay = stu.departure.delay if stu.HasField("departure") else None

            arrival_time = (
                datetime.datetime.fromtimestamp(stu.arrival.time).strftime("%H:%M:%S")
                if stu.HasField("arrival") and stu.arrival.time else None
            )
            departure_time = (
                datetime.datetime.fromtimestamp(stu.departure.time).strftime("%H:%M:%S")
                if stu.HasField("departure") and stu.departure.time else None
            )

            stop_times.append({
                "stop_sequence":    stu.stop_sequence,
                "stop_id":          stu.stop_id,
                "arrival_time":     arrival_time,
                "arrival_delay_s":  arrival_delay,
                "departure_time":   departure_time,
                "departure_delay_s": departure_delay,
            })

        updates.append({
            "entity_id":   entity.id,
            "trip_id":     tu.trip.trip_id,
            "route_id":    route_id,
            "direction_id": tu.trip.direction_id,
            "vehicle_id":  tu.vehicle.id if tu.HasField("vehicle") else "",
            "stop_times":  stop_times,
        })

    return updates


def print_trip_updates(updates: List[dict]) -> None:
    if not updates:
        print("No trip updates found.")
        return

    print(f"\n{'─'*80}")
    print(f"  RTD Trip Updates  ({len(updates)} trips)")
    print(f"{'─'*80}")

    for u in updates[:25]:  # cap output at 25 trips
        print(f"\n  Trip {u['trip_id']}  |  Route {u['route_id']}  |  Vehicle {u['vehicle_id']}")
        print(f"  {'STOP':<12} {'SEQ':<6} {'ARRIVAL':<12} {'DELAY(s)':<10} {'DEPARTURE':<12} {'DELAY(s)'}")
        print(f"  {'─'*72}")
        for st in u["stop_times"][:6]:  # show first 6 stops per trip
            arr   = st["arrival_time"]   or "—"
            dep   = st["departure_time"] or "—"
            a_del = str(st["arrival_delay_s"])   if st["arrival_delay_s"]   is not None else "—"
            d_del = str(st["departure_delay_s"]) if st["departure_delay_s"] is not None else "—"
            print(f"  {st['stop_id']:<12} {st['stop_sequence']:<6} {arr:<12} {a_del:<10} {dep:<12} {d_del}")
        if len(u["stop_times"]) > 6:
            print(f"  ... ({len(u['stop_times']) - 6} more stops)")

    if len(updates) > 25:
        print(f"\n  (showing 25 of {len(updates)} trips — use --route to narrow results)")
    print()


# ---------------------------------------------------------------------------
# Service Alerts
# ---------------------------------------------------------------------------

def get_alerts() -> List[dict]:
    """Return all active service alerts."""
    feed = fetch_feed("alerts")
    alerts = []

    for entity in feed.entity:
        if not entity.HasField("alert"):
            continue
        a = entity.alert

        header   = next((t.text for t in a.header_text.translation if t.language in ("en", "")), "")
        desc     = next((t.text for t in a.description_text.translation if t.language in ("en", "")), "")
        url      = next((t.text for t in a.url.translation if t.language in ("en", "")), "")

        active_periods = [
            {
                "start": datetime.datetime.fromtimestamp(ap.start).strftime("%Y-%m-%d %H:%M") if ap.start else None,
                "end":   datetime.datetime.fromtimestamp(ap.end).strftime("%Y-%m-%d %H:%M")   if ap.end   else None,
            }
            for ap in a.active_period
        ]

        affected = [
            {"route_id": ie.route_id, "stop_id": ie.stop_id, "trip_id": ie.trip.trip_id}
            for ie in a.informed_entity
        ]

        alerts.append({
            "entity_id":      entity.id,
            "header":         header,
            "description":    desc,
            "url":            url,
            "cause":          ALERT_CAUSES.get(a.cause, f"CAUSE_{a.cause}"),
            "effect":         ALERT_EFFECTS.get(a.effect, f"EFFECT_{a.effect}"),
            "active_periods": active_periods,
            "affected":       affected,
        })

    return alerts


def print_alerts(alerts: List[dict]) -> None:
    if not alerts:
        print("No active service alerts.")
        return

    print(f"\n{'─'*80}")
    print(f"  RTD Service Alerts  ({len(alerts)} active)")
    print(f"{'─'*80}")

    for i, a in enumerate(alerts, 1):
        print(f"\n[{i}] {a['header']}")
        print(f"    Effect : {a['effect']}  |  Cause: {a['cause']}")
        if a["description"]:
            # Wrap description at 72 chars
            words, line = a["description"].split(), ""
            for word in words:
                if len(line) + len(word) + 1 > 72:
                    print(f"    {line}")
                    line = word
                else:
                    line = (line + " " + word).strip()
            if line:
                print(f"    {line}")
        for period in a["active_periods"]:
            start = period["start"] or "now"
            end   = period["end"]   or "ongoing"
            print(f"    Active : {start} → {end}")
        affected_routes = {e["route_id"] for e in a["affected"] if e["route_id"]}
        if affected_routes:
            print(f"    Routes : {', '.join(sorted(affected_routes))}")
        if a["url"]:
            print(f"    Info   : {a['url']}")
    print()


# ---------------------------------------------------------------------------
# GTFS Static Download
# ---------------------------------------------------------------------------

def download_gtfs(output_dir: str = ".") -> None:
    """Download the RTD static GTFS schedule ZIP file."""
    dest = Path(output_dir) / "rtd_google_transit.zip"
    print(f"Downloading RTD static GTFS schedule → {dest} ...")

    try:
        with requests.get(GTFS_STATIC_URL, stream=True, timeout=60) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            downloaded = 0
            with open(dest, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total:
                        pct = downloaded / total * 100
                        print(f"\r  {pct:.1f}%  ({downloaded:,} / {total:,} bytes)", end="", flush=True)
        print(f"\nDone. Saved to {dest}")
    except requests.RequestException as exc:
        print(f"Error downloading GTFS: {exc}", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Denver RTD GTFS-RT client — query real-time transit data",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    sub = p.add_subparsers(dest="command", required=True)

    vp = sub.add_parser("vehicles", help="Show active vehicle positions")
    vp.add_argument("--route", metavar="ROUTE_ID", help="Filter by route (e.g. W, D, 15L, FF1)")

    tp = sub.add_parser("trips", help="Show real-time trip arrival/departure predictions")
    tp.add_argument("--route", metavar="ROUTE_ID", help="Filter by route")

    sub.add_parser("alerts", help="Show active service alerts")

    dg = sub.add_parser("download-gtfs", help="Download static GTFS schedule ZIP")
    dg.add_argument("--output-dir", default=".", metavar="DIR",
                    help="Directory to save the ZIP (default: current dir)")

    return p


def main() -> None:
    args = build_parser().parse_args()

    if args.command == "vehicles":
        vehicles = get_vehicles(route_filter=args.route)
        print_vehicles(vehicles)

    elif args.command == "trips":
        updates = get_trip_updates(route_filter=args.route)
        print_trip_updates(updates)

    elif args.command == "alerts":
        alerts = get_alerts()
        print_alerts(alerts)

    elif args.command == "download-gtfs":
        download_gtfs(output_dir=args.output_dir)


if __name__ == "__main__":
    main()
