#!/usr/bin/env python3
"""
Denver RTD Live Data Explorer - Desktop Application
A PyQt6 desktop application for viewing real-time RTD transit data.
"""

import sys
import os
from datetime import datetime
from typing import Optional

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTabWidget, QLabel, QPushButton, QComboBox, QTableWidget,
    QTableWidgetItem, QHeaderView, QSplitter, QTextEdit,
    QGroupBox, QFormLayout, QLineEdit, QSpinBox, QMessageBox,
    QStatusBar, QProgressBar, QFrame
)
from PyQt6.QtCore import Qt, QTimer, QThread, pyqtSignal, QUrl
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWebEngineWidgets import QWebEngineView

# Add the rtdk folder to import rtd_client
RTD_DIR = os.path.expanduser('~/Documents/rtdk')
if RTD_DIR not in sys.path:
    sys.path.insert(0, RTD_DIR)

import rtd_client as rtd


# Route type filtering (from notebook)
ROUTE_TYPE_GROUPS = {
    'bus': {3},
    'rail': {0, 2},
}

_route_type_map = None

def get_route_type_map():
    """Load route type mapping from GTFS static data."""
    global _route_type_map
    if _route_type_map:
        return _route_type_map
    
    import io
    import zipfile
    import requests
    import pandas as pd
    
    local_zip = os.path.join(RTD_DIR, 'rtd_google_transit.zip')
    try:
        if os.path.exists(local_zip):
            zf = zipfile.ZipFile(local_zip)
        else:
            resp = requests.get(rtd.GTFS_STATIC_URL, timeout=30)
            resp.raise_for_status()
            zf = zipfile.ZipFile(io.BytesIO(resp.content))
        
        with zf:
            routes = pd.read_csv(zf.open('routes.txt'), dtype={'route_id': str, 'route_type': str})
        routes = routes[['route_id', 'route_type']].dropna()
        _route_type_map = {str(row.route_id): int(row.route_type) for row in routes.itertuples(index=False)}
        return _route_type_map
    except Exception as e:
        print(f"Failed to load route type map: {e}")
        return {}

def route_target(route_id):
    """Get target mode (bus/rail) for a route."""
    route_type_map = get_route_type_map()
    route_type = route_type_map.get(str(route_id), None)
    if route_type in ROUTE_TYPE_GROUPS['bus']:
        return 'bus'
    if route_type in ROUTE_TYPE_GROUPS['rail']:
        return 'rail'
    return 'other'

def matches_target(route_id, target='all'):
    """Check if route matches target mode."""
    target = (target or 'all').lower()
    if target == 'all':
        return True
    return route_target(route_id) == target

def filter_by_mode(items, target='all'):
    """Filter items by route mode."""
    if not target or target.lower() == 'all':
        return items
    return [item for item in items if matches_target(item.get('route_id'), target)]


class DataFetchThread(QThread):
    """Background thread for fetching RTD data."""
    data_ready = pyqtSignal(dict)
    error_occurred = pyqtSignal(str)
    
    def __init__(self, fetch_type: str, route_filter: Optional[str] = None):
        super().__init__()
        self.fetch_type = fetch_type
        self.route_filter = route_filter
    
    def run(self):
        try:
            if self.fetch_type == 'vehicles':
                data = {'vehicles': rtd.get_vehicles(route_filter=self.route_filter)}
            elif self.fetch_type == 'trips':
                data = {'trips': rtd.get_trip_updates(route_filter=self.route_filter)}
            elif self.fetch_type == 'alerts':
                data = {'alerts': rtd.get_alerts()}
            else:
                data = {}
            
            self.data_ready.emit(data)
        except Exception as e:
            self.error_occurred.emit(str(e))


class VehiclePositionsTab(QWidget):
    """Tab for displaying vehicle positions."""
    
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.setup_ui()
        self.current_data = []
        
    def setup_ui(self):
        layout = QVBoxLayout()
        
        # Controls
        controls_layout = QHBoxLayout()
        
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.fetch_data)
        controls_layout.addWidget(self.refresh_btn)
        
        controls_layout.addStretch()
        self.last_update_label = QLabel("Last update: Never")
        controls_layout.addWidget(self.last_update_label)
        
        layout.addLayout(controls_layout)
        
        # Summary
        self.summary_label = QLabel("No data loaded")
        self.summary_label.setStyleSheet("font-weight: bold; padding: 5px;")
        layout.addWidget(self.summary_label)
        
        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels([
            "Vehicle ID", "Label", "Route", "Status", "Stop", 
            "Speed (mph)", "Lat", "Lon", "Timestamp"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table)
        
        self.setLayout(layout)
    
    def apply_filters(self):
        """Apply current filters and refresh data."""
        self.fetch_data()
    
    def fetch_data(self):
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("Loading...")
        
        filters = self.main_window.get_current_filters()
        route_filter = filters['route'] if filters['route'] else None
        
        self.fetch_thread = DataFetchThread('vehicles', route_filter)
        self.fetch_thread.data_ready.connect(self.on_data_ready)
        self.fetch_thread.error_occurred.connect(self.on_error)
        self.fetch_thread.start()
    
    def on_data_ready(self, data):
        self.current_data = data['vehicles']
        
        # Apply mode filter
        filters = self.main_window.get_current_filters()
        if filters['mode'] != 'all':
            self.current_data = filter_by_mode(self.current_data, filters['mode'])
        
        self.update_table()
        self.last_update_label.setText(f"Last update: {datetime.now().strftime('%H:%M:%S')}")
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("Refresh")
    
    def on_error(self, error_msg):
        self.summary_label.setText(f"Error: {error_msg}")
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("Refresh")
    
    def update_table(self):
        self.table.setRowCount(len(self.current_data))
        
        route_count = len(set(v['route_id'] for v in self.current_data))
        self.summary_label.setText(f"{len(self.current_data)} vehicles across {route_count} routes")
        
        for row, vehicle in enumerate(self.current_data):
            self.table.setItem(row, 0, QTableWidgetItem(vehicle['vehicle_id'][:12]))
            self.table.setItem(row, 1, QTableWidgetItem(vehicle.get('vehicle_label') or '—'))
            self.table.setItem(row, 2, QTableWidgetItem(vehicle['route_id']))
            self.table.setItem(row, 3, QTableWidgetItem(vehicle['stop_status']))
            self.table.setItem(row, 4, QTableWidgetItem(str(vehicle['stop_id'])))
            self.table.setItem(row, 5, QTableWidgetItem(str(vehicle['speed_mph']) if vehicle['speed_mph'] else '—'))
            self.table.setItem(row, 6, QTableWidgetItem(f"{vehicle['latitude']:.4f}"))
            self.table.setItem(row, 7, QTableWidgetItem(f"{vehicle['longitude']:.4f}"))
            self.table.setItem(row, 8, QTableWidgetItem(vehicle['timestamp']))
            
            # Color code status
            status_item = self.table.item(row, 3)
            if vehicle['stop_status'] == 'STOPPED_AT':
                status_item.setBackground(QColor('#FFCDD2'))
            elif vehicle['stop_status'] == 'IN_TRANSIT_TO':
                status_item.setBackground(QColor('#C8E6C9'))
            elif vehicle['stop_status'] == 'INCOMING_AT':
                status_item.setBackground(QColor('#FFE0B2'))


class TripUpdatesTab(QWidget):
    """Tab for displaying trip updates and predictions."""
    
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.setup_ui()
        self.current_data = []
    
    def setup_ui(self):
        layout = QVBoxLayout()
        
        # Controls
        controls_layout = QHBoxLayout()
        
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.fetch_data)
        controls_layout.addWidget(self.refresh_btn)
        
        controls_layout.addStretch()
        self.last_update_label = QLabel("Last update: Never")
        controls_layout.addWidget(self.last_update_label)
        
        layout.addLayout(controls_layout)
        
        # Summary
        self.summary_label = QLabel("No data loaded")
        self.summary_label.setStyleSheet("font-weight: bold; padding: 5px;")
        layout.addWidget(self.summary_label)
        
        # Trips table
        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels([
            "Trip ID", "Route", "Vehicle", "Stops", "Next Stop", "Next Arrival"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table)
        
        self.setLayout(layout)
    
    def apply_filters(self):
        """Apply current filters and refresh data."""
        self.fetch_data()
    
    def fetch_data(self):
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("Loading...")
        
        filters = self.main_window.get_current_filters()
        route_filter = filters['route'] if filters['route'] else None
        
        self.fetch_thread = DataFetchThread('trips', route_filter)
        self.fetch_thread.data_ready.connect(self.on_data_ready)
        self.fetch_thread.error_occurred.connect(self.on_error)
        self.fetch_thread.start()
    
    def on_data_ready(self, data):
        self.current_data = data['trips']
        
        # Apply mode filter
        filters = self.main_window.get_current_filters()
        if filters['mode'] != 'all':
            self.current_data = filter_by_mode(self.current_data, filters['mode'])
        
        self.update_table()
        self.last_update_label.setText(f"Last update: {datetime.now().strftime('%H:%M:%S')}")
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("Refresh")
    
    def on_error(self, error_msg):
        self.summary_label.setText(f"Error: {error_msg}")
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("Refresh")
    
    def update_table(self):
        self.table.setRowCount(len(self.current_data))
        self.summary_label.setText(f"{len(self.current_data)} active trips with predictions")
        
        for row, trip in enumerate(self.current_data):
            self.table.setItem(row, 0, QTableWidgetItem(trip['trip_id']))
            self.table.setItem(row, 1, QTableWidgetItem(trip['route_id']))
            self.table.setItem(row, 2, QTableWidgetItem(trip.get('vehicle_id') or 'N/A'))
            self.table.setItem(row, 3, QTableWidgetItem(str(len(trip['stop_times']))))
            
            if trip['stop_times']:
                next_stop = trip['stop_times'][0]
                self.table.setItem(row, 4, QTableWidgetItem(next_stop['stop_id']))
                self.table.setItem(row, 5, QTableWidgetItem(next_stop.get('arrival_time') or '—'))
                
                # Color code delay
                delay = next_stop.get('arrival_delay_s')
                if delay:
                    delay_item = self.table.item(row, 5)
                    if delay > 120:
                        delay_item.setBackground(QColor('#FFCDD2'))
                    elif delay < -30:
                        delay_item.setBackground(QColor('#C8E6C9'))
            else:
                self.table.setItem(row, 4, QTableWidgetItem('—'))
                self.table.setItem(row, 5, QTableWidgetItem('—'))


class ServiceAlertsTab(QWidget):
    """Tab for displaying service alerts."""
    
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.setup_ui()
        self.current_data = []
    
    def setup_ui(self):
        layout = QVBoxLayout()
        
        # Controls
        controls_layout = QHBoxLayout()
        
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.fetch_data)
        controls_layout.addWidget(self.refresh_btn)
        
        controls_layout.addStretch()
        self.last_update_label = QLabel("Last update: Never")
        controls_layout.addWidget(self.last_update_label)
        
        layout.addLayout(controls_layout)
        
        # Summary
        self.summary_label = QLabel("No data loaded")
        self.summary_label.setStyleSheet("font-weight: bold; padding: 5px;")
        layout.addWidget(self.summary_label)
        
        # Alerts table
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels([
            "Effect", "Cause", "Routes", "Header", "Expires"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table)
        
        # Detail view
        self.detail_text = QTextEdit()
        self.detail_text.setReadOnly(True)
        self.detail_text.setMaximumHeight(150)
        layout.addWidget(self.detail_text)
        
        self.table.itemClicked.connect(self.show_alert_detail)
        
        self.setLayout(layout)
    
    def fetch_data(self):
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("Loading...")
        
        self.fetch_thread = DataFetchThread('alerts')
        self.fetch_thread.data_ready.connect(self.on_data_ready)
        self.fetch_thread.error_occurred.connect(self.on_error)
        self.fetch_thread.start()
    
    def on_data_ready(self, data):
        self.current_data = data['alerts']
        self.update_table()
        self.last_update_label.setText(f"Last update: {datetime.now().strftime('%H:%M:%S')}")
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("Refresh")
    
    def on_error(self, error_msg):
        self.summary_label.setText(f"Error: {error_msg}")
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("Refresh")
    
    def update_table(self):
        self.table.setRowCount(len(self.current_data))
        self.summary_label.setText(f"{len(self.current_data)} active alerts")
        
        effect_colors = {
            'NO_SERVICE': '#FFCDD2',
            'DETOUR': '#FFE0B2',
            'SIGNIFICANT_DELAYS': '#FFF9C4',
            'REDUCED_SERVICE': '#BBDEFB',
        }
        
        for row, alert in enumerate(self.current_data):
            routes = ', '.join(sorted({e['route_id'] for e in alert['affected'] if e['route_id']})) or '—'
            expires = 'ongoing'
            if alert['active_periods'] and alert['active_periods'][0]['end']:
                expires = alert['active_periods'][0]['end']
            
            self.table.setItem(row, 0, QTableWidgetItem(alert['effect']))
            self.table.setItem(row, 1, QTableWidgetItem(alert['cause']))
            self.table.setItem(row, 2, QTableWidgetItem(routes))
            self.table.setItem(row, 3, QTableWidgetItem(alert['header'][:50]))
            self.table.setItem(row, 4, QTableWidgetItem(expires))
            
            # Color code effect
            effect_item = self.table.item(row, 0)
            bg_color = effect_colors.get(alert['effect'], '')
            if bg_color:
                effect_item.setBackground(QColor(bg_color))
    
    def show_alert_detail(self, item):
        row = item.row()
        alert = self.current_data[row]
        
        detail = f"<b>{alert['header']}</b><br><br>"
        detail += f"<b>Effect:</b> {alert['effect']}<br>"
        detail += f"<b>Cause:</b> {alert['cause']}<br><br>"
        detail += f"<b>Description:</b><br>{alert['description']}<br><br>"
        
        if alert['active_periods']:
            period = alert['active_periods'][0]
            start = period['start'] or 'now'
            end = period['end'] or 'ongoing'
            detail += f"<b>Active:</b> {start} → {end}<br>"
        
        routes = ', '.join(sorted({e['route_id'] for e in alert['affected'] if e['route_id']}))
        if routes:
            detail += f"<b>Routes:</b> {routes}<br>"
        
        if alert.get('url'):
            detail += f"<b>More Info:</b> <a href='{alert['url']}'>{alert['url']}</a>"
        
        self.detail_text.setHtml(detail)


class RouteScheduleTab(QWidget):
    """Tab for viewing route schedules between stations."""
    
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.setup_ui()
        self.gtfs_data = None
    
    def setup_ui(self):
        layout = QVBoxLayout()
        
        # Controls
        controls_group = QGroupBox("Select Route and Stations")
        controls_layout = QFormLayout()
        
        self.route_combo = QComboBox()
        self.route_combo.currentTextChanged.connect(self.on_route_changed)
        controls_layout.addRow("Route:", self.route_combo)
        
        self.origin_combo = QComboBox()
        controls_layout.addRow("From:", self.origin_combo)
        
        self.dest_combo = QComboBox()
        controls_layout.addRow("To:", self.dest_combo)
        
        self.show_schedule_btn = QPushButton("Show Schedule")
        self.show_schedule_btn.clicked.connect(self.show_schedule)
        controls_layout.addRow("", self.show_schedule_btn)
        
        controls_group.setLayout(controls_layout)
        layout.addWidget(controls_group)
        
        # Schedule table
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels([
            "Departure", "Arrival", "Direction", "Trip ID"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table)
        
        self.setLayout(layout)
        
        # Load GTFS data
        self.load_gtfs_data()
    
    def load_gtfs_data(self):
        """Load GTFS static data."""
        import io
        import zipfile
        import requests
        import pandas as pd
        
        local_zip = os.path.join(RTD_DIR, 'rtd_google_transit.zip')
        
        try:
            if os.path.exists(local_zip):
                zf = zipfile.ZipFile(local_zip)
            else:
                # Download if not available
                resp = requests.get(rtd.GTFS_STATIC_URL, timeout=30)
                resp.raise_for_status()
                zf = zipfile.ZipFile(io.BytesIO(resp.content))
            
            with zf:
                self.gtfs_data = {
                    'routes': pd.read_csv(zf.open('routes.txt'), dtype=str),
                    'stops': pd.read_csv(zf.open('stops.txt'), dtype=str),
                    'stop_times': pd.read_csv(zf.open('stop_times.txt'), dtype=str),
                    'trips': pd.read_csv(zf.open('trips.txt'), dtype=str),
                }
            
            # Populate routes
            routes = self.gtfs_data['routes'][['route_id', 'route_short_name', 'route_long_name']].copy()
            routes['label'] = routes['route_short_name'] + ' - ' + routes['route_long_name']
            routes = routes.sort_values('route_short_name')
            
            self.route_combo.clear()
            for _, row in routes.iterrows():
                self.route_combo.addItem(row['label'], row['route_id'])
            
        except Exception as e:
            QMessageBox.warning(self, "Error", f"Failed to load GTFS data: {e}")
    
    def on_route_changed(self, text):
        """Update stop dropdowns when route changes."""
        if not self.gtfs_data:
            return
        
        route_id = self.route_combo.currentData()
        if not route_id:
            return
        
        # Get stops for this route
        route_trips = self.gtfs_data['trips'][self.gtfs_data['trips']['route_id'] == route_id]
        if route_trips.empty:
            return
        
        trip_id = route_trips.iloc[0]['trip_id']
        trip_stops = self.gtfs_data['stop_times'][
            self.gtfs_data['stop_times']['trip_id'] == trip_id
        ].sort_values('stop_sequence')
        
        stops_with_info = trip_stops.merge(
            self.gtfs_data['stops'], on='stop_id', how='left'
        )
        
        self.origin_combo.clear()
        self.dest_combo.clear()
        
        for _, stop in stops_with_info.iterrows():
            label = f"{stop['stop_name']} ({stop['stop_id']})"
            self.origin_combo.addItem(label, stop['stop_id'])
            self.dest_combo.addItem(label, stop['stop_id'])
        
        # Set defaults
        if self.origin_combo.count() > 1:
            self.dest_combo.setCurrentIndex(self.dest_combo.count() - 1)
    
    def show_schedule(self):
        """Display schedule for selected route and stops."""
        if not self.gtfs_data:
            return
        
        route_id = self.route_combo.currentData()
        origin_id = self.origin_combo.currentData()
        dest_id = self.dest_combo.currentData()
        
        if not all([route_id, origin_id, dest_id]):
            QMessageBox.warning(self, "Warning", "Please select a route and both stations")
            return
        
        if origin_id == dest_id:
            QMessageBox.warning(self, "Warning", "Origin and destination cannot be the same")
            return
        
        # Get schedule
        route_trips = self.gtfs_data['trips'][self.gtfs_data['trips']['route_id'] == route_id]
        
        origin_times = self.gtfs_data['stop_times'][
            (self.gtfs_data['stop_times']['stop_id'] == origin_id) & 
            (self.gtfs_data['stop_times']['trip_id'].isin(route_trips['trip_id']))
        ][['trip_id', 'stop_sequence', 'departure_time']].rename(columns={
            'stop_sequence': 'origin_seq',
            'departure_time': 'origin_departure'
        })
        
        dest_times = self.gtfs_data['stop_times'][
            (self.gtfs_data['stop_times']['stop_id'] == dest_id) & 
            (self.gtfs_data['stop_times']['trip_id'].isin(route_trips['trip_id']))
        ][['trip_id', 'stop_sequence', 'arrival_time']].rename(columns={
            'stop_sequence': 'dest_seq',
            'arrival_time': 'dest_arrival'
        })
        
        schedule = origin_times.merge(dest_times, on='trip_id')
        schedule = schedule[schedule['origin_seq'] < schedule['dest_seq']]
        schedule = schedule.merge(route_trips[['trip_id', 'direction_id']], on='trip_id')
        
        # Update table
        self.table.setRowCount(len(schedule))
        
        for row, _, trip in schedule.iterrows():
            self.table.setItem(row, 0, QTableWidgetItem(trip['origin_departure'][:5]))
            self.table.setItem(row, 1, QTableWidgetItem(trip['dest_arrival'][:5]))
            direction = 'Outbound' if trip['direction_id'] == '0' else 'Inbound'
            self.table.setItem(row, 2, QTableWidgetItem(direction))
            self.table.setItem(row, 3, QTableWidgetItem(trip['trip_id']))


class MapViewerTab(QWidget):
    """Tab for viewing RTD routes and tracking vehicles on a map."""
    
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.setup_ui()
        self.rail_lines = []
        self.vehicles = []
        self.tracked_vehicle_id = None
        self.load_rail_routes()
    
    def setup_ui(self):
        layout = QVBoxLayout()
        
        # Controls
        controls_layout = QHBoxLayout()
        
        controls_layout.addWidget(QLabel("Track Vehicle:"))
        self.vehicle_combo = QComboBox()
        self.vehicle_combo.setEditable(True)
        self.vehicle_combo.setPlaceholderText("None (show all)")
        self.vehicle_combo.setMaximumWidth(200)
        self.vehicle_combo.currentTextChanged.connect(self.on_vehicle_changed)
        controls_layout.addWidget(self.vehicle_combo)
        
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.fetch_data)
        controls_layout.addWidget(self.refresh_btn)
        
        self.auto_refresh_check = QPushButton("Auto-refresh: OFF")
        self.auto_refresh_check.setCheckable(True)
        self.auto_refresh_check.clicked.connect(self.toggle_auto_refresh)
        controls_layout.addWidget(self.auto_refresh_check)
        
        controls_layout.addStretch()
        self.last_update_label = QLabel("Last update: Never")
        controls_layout.addWidget(self.last_update_label)
        
        layout.addLayout(controls_layout)
        
        # Vehicle info
        self.vehicle_info_label = QLabel("No vehicle selected")
        self.vehicle_info_label.setStyleSheet("font-weight: bold; padding: 5px; background: #E3F2FD;")
        layout.addWidget(self.vehicle_info_label)
        
        # Map view
        self.web_view = QWebEngineView()
        layout.addWidget(self.web_view)
        
        self.setLayout(layout)
        
        # Setup auto-refresh timer
        self.refresh_timer = QTimer()
        self.refresh_timer.timeout.connect(self.fetch_data)
        self.refresh_interval = 30  # seconds
    
    def load_rail_routes(self):
        """Load RTD rail routes from GTFS static data."""
        import io
        import zipfile
        import requests
        import pandas as pd
        import folium
        
        local_zip = os.path.join(RTD_DIR, 'rtd_google_transit.zip')
        
        try:
            if os.path.exists(local_zip):
                zf = zipfile.ZipFile(local_zip)
            else:
                resp = requests.get(rtd.GTFS_STATIC_URL, timeout=30)
                resp.raise_for_status()
                zf = zipfile.ZipFile(io.BytesIO(resp.content))
            
            with zf:
                routes = pd.read_csv(zf.open('routes.txt'), dtype=str,
                                   usecols=['route_id','route_short_name','route_long_name','route_type','route_color'])
                trips = pd.read_csv(zf.open('trips.txt'), dtype=str, usecols=['route_id','shape_id'])
                shapes = pd.read_csv(zf.open('shapes.txt'), dtype={'shape_id': str},
                                   usecols=['shape_id','shape_pt_lat','shape_pt_lon','shape_pt_sequence'])
            
            for col in ('shape_pt_sequence','shape_pt_lat','shape_pt_lon'):
                shapes[col] = pd.to_numeric(shapes[col], errors='coerce')
            
            rail = routes[routes['route_type'].isin(['0','1','2'])].copy()
            rep = (
                trips[trips['route_id'].isin(rail['route_id']) & trips['shape_id'].notna()]
                .drop_duplicates(['route_id','shape_id'])
                .groupby('route_id', as_index=False).first()
            )
            meta = rail.set_index('route_id').to_dict('index')
            
            for _, r in rep.iterrows():
                pts = shapes[shapes['shape_id'] == r['shape_id']].sort_values('shape_pt_sequence')
                coords = [(row.shape_pt_lat, row.shape_pt_lon) for row in pts.itertuples()
                         if pd.notna(row.shape_pt_lat)]
                if len(coords) < 2:
                    continue
                m = meta.get(r['route_id'], {})
                c = m.get('route_color', '').strip()
                self.rail_lines.append((coords, f'#{c}' if c else '#1E88E5',
                                       m.get('route_short_name') or r['route_id'],
                                       m.get('route_long_name') or 'RTD Rail'))
            
            print(f"Loaded {len(self.rail_lines)} rail corridors")
        except Exception as e:
            print(f"Failed to load rail routes: {e}")
    
    def on_vehicle_changed(self, text):
        """Handle vehicle selection change."""
        self.tracked_vehicle_id = text.strip() if text.strip() else None
        self.update_map()
    
    def toggle_auto_refresh(self):
        """Toggle auto-refresh on/off."""
        if self.auto_refresh_check.isChecked():
            self.auto_refresh_check.setText("Auto-refresh: ON")
            self.refresh_timer.start(self.refresh_interval * 1000)
        else:
            self.auto_refresh_check.setText("Auto-refresh: OFF")
            self.refresh_timer.stop()
    
    def apply_filters(self):
        """Apply current filters and refresh data."""
        self.fetch_data()
    
    def fetch_data(self):
        """Fetch vehicle data."""
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("Loading...")
        
        filters = self.main_window.get_current_filters()
        route_filter = filters['route'] if filters['route'] else None
        
        self.fetch_thread = DataFetchThread('vehicles', route_filter)
        self.fetch_thread.data_ready.connect(self.on_data_ready)
        self.fetch_thread.error_occurred.connect(self.on_error)
        self.fetch_thread.start()
    
    def on_data_ready(self, data):
        self.vehicles = data['vehicles']
        
        # Apply mode filter
        filters = self.main_window.get_current_filters()
        if filters['mode'] != 'all':
            self.vehicles = filter_by_mode(self.vehicles, filters['mode'])
        
        self.update_vehicle_combo()
        self.update_map()
        self.last_update_label.setText(f"Last update: {datetime.now().strftime('%H:%M:%S')}")
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("Refresh")
    
    def on_error(self, error_msg):
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("Refresh")
    
    def update_vehicle_combo(self):
        """Update vehicle dropdown with current vehicles."""
        current_text = self.vehicle_combo.currentText()
        self.vehicle_combo.clear()
        self.vehicle_combo.addItem("")  # Empty for "show all"
        
        for vehicle in self.vehicles:
            label = vehicle.get('vehicle_label') or vehicle['vehicle_id'][:12]
            self.vehicle_combo.addItem(f"{label} ({vehicle['route_id']})", vehicle['vehicle_id'])
        
        # Restore selection if possible
        index = self.vehicle_combo.findText(current_text)
        if index >= 0:
            self.vehicle_combo.setCurrentIndex(index)
    
    def update_map(self):
        """Update the map with current vehicle positions."""
        import folium
        
        # Create map centered on Denver
        m = folium.Map(location=[39.7392, -104.9903], zoom_start=11, tiles='CartoDB positron')
        
        # Add rail lines
        for coords, color, label, name in self.rail_lines:
            folium.PolyLine(coords, color=color, weight=4, opacity=0.75,
                           tooltip=f'Rail {label}: {name}').add_to(m)
        
        # Filter vehicles if tracking specific one
        display_vehicles = self.vehicles
        if self.tracked_vehicle_id:
            display_vehicles = [v for v in self.vehicles 
                               if str(v['vehicle_id']) == self.tracked_vehicle_id 
                               or str(v.get('vehicle_label', '')) == self.tracked_vehicle_id]
            
            if display_vehicles:
                v = display_vehicles[0]
                self.vehicle_info_label.setText(
                    f"Tracking: {v.get('vehicle_label') or v['vehicle_id'][:12]} | "
                    f"Route: {v['route_id']} | Status: {v['stop_status']} | "
                    f"Speed: {v['speed_mph']} mph" if v['speed_mph'] else 
                    f"Tracking: {v.get('vehicle_label') or v['vehicle_id'][:12]} | "
                    f"Route: {v['route_id']} | Status: {v['stop_status']}"
                )
                # Center map on tracked vehicle
                m.location = [v['latitude'], v['longitude']]
                m.zoom_start = 14
            else:
                self.vehicle_info_label.setText(f"Vehicle '{self.tracked_vehicle_id}' not found")
        else:
            self.vehicle_info_label.setText(f"Showing {len(self.vehicles)} vehicles")
        
        # Add vehicle markers
        status_colors = {
            'STOPPED_AT': '#F44336',
            'IN_TRANSIT_TO': '#4CAF50',
            'INCOMING_AT': '#FF9800'
        }
        
        for vehicle in display_vehicles:
            color = status_colors.get(vehicle['stop_status'], '#9E9E9E')
            spd = f"{vehicle['speed_mph']} mph" if vehicle['speed_mph'] else 'N/A'
            
            popup = (
                f"<b>Vehicle:</b> {vehicle['vehicle_id']}<br>"
                f"<b>Label:</b> {vehicle.get('vehicle_label') or '—'}<br>"
                f"<b>Route:</b> {vehicle['route_id']}<br>"
                f"<b>Status:</b> {vehicle['stop_status']}<br>"
                f"<b>Stop:</b> {vehicle['stop_id']}<br>"
                f"<b>Speed:</b> {spd}<br>"
                f"<b>Updated:</b> {vehicle['timestamp']}"
            )
            
            folium.CircleMarker(
                location=[vehicle['latitude'], vehicle['longitude']],
                radius=8 if self.tracked_vehicle_id else 5,
                color=color,
                fill=True,
                fill_opacity=0.9,
                popup=folium.Popup(popup, max_width=260),
                tooltip=f"{vehicle['route_id']} — {vehicle['stop_status']}",
            ).add_to(m)
        
        # Add legend
        legend_html = '''
        <div style="position:fixed;bottom:30px;left:30px;z-index:9999;background:white;
                    padding:10px 15px;border-radius:8px;box-shadow:2px 2px 6px rgba(0,0,0,.3);font-size:13px">
          <b>Vehicle Status</b><br>
          <span style="color:#4CAF50">●</span> In Transit &nbsp;
          <span style="color:#FF9800">●</span> Incoming &nbsp;
          <span style="color:#F44336">●</span> Stopped<br>
          <span style="color:#1E88E5">━</span> RTD rail corridors
        </div>
        '''
        m.get_root().html.add_child(folium.Element(legend_html))
        
        # Save to temp file and load in web view
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.html', delete=False) as f:
            f.write(m._repr_html_())
            temp_path = f.name
        
        self.web_view.setUrl(QUrl.fromLocalFile(temp_path))


class MainWindow(QMainWindow):
    """Main application window."""
    
    def __init__(self):
        super().__init__()
        self.current_mode = 'all'  # 'all', 'bus', 'rail'
        self.current_route = None  # specific route filter
        self.active_routes = set()
        self.setup_ui()
        self.setup_auto_refresh()
        self.load_active_routes()
    
    def setup_ui(self):
        self.setWindowTitle("Denver RTD Live Data Explorer")
        self.setGeometry(100, 100, 1200, 800)
        
        # Central widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        # Main layout
        main_layout = QVBoxLayout()
        central_widget.setLayout(main_layout)
        
        # Header
        header_label = QLabel("🚌 Denver RTD Live Data Explorer")
        header_label.setFont(QFont("Arial", 16, QFont.Weight.Bold))
        main_layout.addWidget(header_label)
        
        # Mode and route selection controls
        controls_layout = QHBoxLayout()
        
        controls_layout.addWidget(QLabel("Mode:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["All", "Bus", "Rail"])
        self.mode_combo.currentTextChanged.connect(self.on_mode_changed)
        controls_layout.addWidget(self.mode_combo)
        
        controls_layout.addWidget(QLabel("Route:"))
        self.route_combo = QComboBox()
        self.route_combo.setEditable(True)
        self.route_combo.setPlaceholderText("All active routes")
        self.route_combo.setMaximumWidth(150)
        self.route_combo.currentTextChanged.connect(self.on_route_changed)
        controls_layout.addWidget(self.route_combo)
        
        controls_layout.addStretch()
        self.active_count_label = QLabel("Loading active routes...")
        controls_layout.addWidget(self.active_count_label)
        
        main_layout.addLayout(controls_layout)
        
        # Tab widget
        self.tab_widget = QTabWidget()
        
        # Create tabs
        self.vehicle_tab = VehiclePositionsTab(self)
        self.trip_tab = TripUpdatesTab(self)
        self.alert_tab = ServiceAlertsTab(self)
        self.schedule_tab = RouteScheduleTab(self)
        self.map_tab = MapViewerTab(self)
        
        self.tab_widget.addTab(self.vehicle_tab, "🚍 Vehicle Positions")
        self.tab_widget.addTab(self.trip_tab, "⏱️ Trip Updates")
        self.tab_widget.addTab(self.alert_tab, "🚨 Service Alerts")
        self.tab_widget.addTab(self.schedule_tab, "🗓️ Route Schedule")
        self.tab_widget.addTab(self.map_tab, "🗺️ Live Map")
        
        main_layout.addWidget(self.tab_widget)
        
        # Status bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Ready")
    
    def load_active_routes(self):
        """Load currently active routes from vehicle data."""
        def fetch_active():
            try:
                vehicles = rtd.get_vehicles()
                active = set(v['route_id'] for v in vehicles if v['route_id'])
                return active
            except Exception as e:
                print(f"Error loading active routes: {e}")
                return set()
        
        # Run in background thread
        self.active_thread = DataFetchThread('vehicles')
        self.active_thread.data_ready.connect(lambda data: self.on_active_routes_loaded(data))
        self.active_thread.error_occurred.connect(lambda e: print(f"Error: {e}"))
        self.active_thread.start()
    
    def on_active_routes_loaded(self, data):
        """Handle active routes data."""
        vehicles = data['vehicles']
        self.active_routes = set(v['route_id'] for v in vehicles if v['route_id'])
        
        # Filter by current mode
        if self.current_mode != 'all':
            self.active_routes = {
                r for r in self.active_routes 
                if matches_target(r, self.current_mode)
            }
        
        # Update route combo
        self.update_route_combo()
        self.active_count_label.setText(f"{len(self.active_routes)} active routes")
        
        # Refresh all tabs
        self.refresh_all_tabs()
    
    def update_route_combo(self):
        """Update route dropdown with active routes."""
        current_text = self.route_combo.currentText()
        self.route_combo.clear()
        self.route_combo.addItem("")  # Empty for "all routes"
        
        for route_id in sorted(self.active_routes):
            self.route_combo.addItem(route_id, route_id)
        
        # Restore selection if possible
        if current_text:
            index = self.route_combo.findText(current_text)
            if index >= 0:
                self.route_combo.setCurrentIndex(index)
    
    def on_mode_changed(self, text):
        """Handle mode selection change."""
        mode_map = {"All": "all", "Bus": "bus", "Rail": "rail"}
        self.current_mode = mode_map.get(text, "all")
        
        # Reload active routes with new filter
        self.load_active_routes()
    
    def on_route_changed(self, text):
        """Handle route selection change."""
        self.current_route = text.strip() if text.strip() else None
        self.refresh_all_tabs()
    
    def refresh_all_tabs(self):
        """Refresh all tabs with current filters."""
        self.vehicle_tab.apply_filters()
        self.trip_tab.apply_filters()
        self.map_tab.apply_filters()
    
    def get_current_filters(self):
        """Get current mode and route filters."""
        return {
            'mode': self.current_mode,
            'route': self.current_route
        }
    
    def setup_auto_refresh(self):
        """Setup auto-refresh timer."""
        self.refresh_timer = QTimer()
        self.refresh_timer.timeout.connect(self.auto_refresh)
        self.refresh_interval = 30  # seconds
        self.auto_refresh_enabled = False
    
    def auto_refresh(self):
        """Auto-refresh current tab."""
        current_tab = self.tab_widget.currentWidget()
        
        if isinstance(current_tab, VehiclePositionsTab):
            current_tab.fetch_data()
        elif isinstance(current_tab, TripUpdatesTab):
            current_tab.fetch_data()
        elif isinstance(current_tab, ServiceAlertsTab):
            current_tab.fetch_data()
        
        self.status_bar.showMessage(f"Auto-refreshed at {datetime.now().strftime('%H:%M:%S')}")


def main():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    
    window = MainWindow()
    window.show()
    
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
