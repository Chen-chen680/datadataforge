"""Open-Meteo pulls over a ~0.1 deg point grid covering the bbox (T06).

Main: Previous Runs API, *_previous_day1 (issued >= 24 h before the target hour).
Reference only: Historical Weather (ERA5) and Historical Forecast APIs (R1, rain-slice labels).
Request in GMT with wind_speed_unit=ms; cache raw JSON in data/raw/openmeteo_*/.
"""
