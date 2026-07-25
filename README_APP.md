# Denver RTD Live Data Explorer - Desktop Application

A PyQt6 desktop application for viewing real-time Denver Regional Transportation District (RTD) transit data.

## Features

- **🚍 Vehicle Positions**: View live GPS locations for all active RTD vehicles
- **⏱️ Trip Updates**: Real-time arrival and departure predictions per stop
- **🚨 Service Alerts**: Active detours, closures, and disruptions
- **🗓️ Route Schedule**: View scheduled trips between any two stations on a route

## Requirements

- Python 3.9 or higher
- PyQt6
- requests
- gtfs-realtime-bindings
- pandas

## Installation

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Ensure the `rtd_client.py` module is in the same directory or in `~/Documents/rtdk/`

## Usage

Run the application:
```bash
python rtd_explorer_app.py
```

## Tabs Overview

### Vehicle Positions
- View all active RTD vehicles with their current status
- Filter by specific route ID (e.g., A, W, D, FF1, 15L)
- Color-coded status indicators:
  - Red: Stopped at stop
  - Green: In transit
  - Orange: Incoming at stop

### Trip Updates
- Real-time arrival/departure predictions
- Filter by route
- Shows delay information with color coding:
  - Red: Late (>2 minutes)
  - Green: Early (>30 seconds)
  - Yellow: On time

### Service Alerts
- View all active service alerts
- Click on any alert to see full details
- Color-coded by effect type (no service, detour, delays, etc.)

### Route Schedule
- Select any RTD route
- Choose origin and destination stations
- View all scheduled trips between those stations
- Shows departure, arrival times, direction, and trip ID

## Data Sources

The application uses Denver RTD's public GTFS-RT feeds:
- Vehicle Positions: Live GPS for every active RTD vehicle
- Trip Updates: Real-time arrival & departure predictions per stop
- Service Alerts: Active detours, closures, and disruptions
- GTFS Static: Schedule data for route planning

No API key required.

## License

Data from Denver RTD is subject to their GTFS-RT license agreement:
https://www.rtd-denver.com/open-records/open-spatial-information/gtfs-realtime-license-agreement

## Notes

- The application loads GTFS static data on startup for the Route Schedule tab
- If the local GTFS file is not found, it will download from RTD's server
- Real-time data updates every ~60-120 seconds from RTD feeds
