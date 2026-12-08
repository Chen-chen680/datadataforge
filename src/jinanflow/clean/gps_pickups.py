"""Pickup events from GPS state transitions, in duckdb SQL (T11).

Dedupe (deviceno, datetime); drop null/out-of-bbox fixes and jumps > gps.max_speed_kmh;
decode `state` via semantic_map codes.gps_state; pickup = empty -> occupied within a device;
flag gaps > gps.max_transition_gap_min as uncertain; trip sanity per gps.* limits.
Outputs pickup_events (private, salted device hash) and gps_hourly_status (fixes, devices,
add_time - datetime latency).
"""
