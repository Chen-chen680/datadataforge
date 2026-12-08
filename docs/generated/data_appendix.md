# 数据说明附录（自动生成，勿手改）

## A. 融合数据集文件

```json
{
 "file": "nyc_taxi_fused_panel_v1.0.parquet",
 "version": "1.0",
 "license": "ODbL 1.0 (see docs/数据说明.md §3)",
 "rows_study_period": 1142209,
 "rows_total_including_warmup": 1192705,
 "columns": 46,
 "cells": 263,
 "hours_study_period": 4343,
 "time_range_local": [
  "2025-01-01 00:00:00-05:00",
  "2025-06-30 23:00:00-04:00"
 ],
 "time_range_utc": [
  "2025-01-01 05:00:00+00:00",
  "2025-07-01 03:00:00+00:00"
 ],
 "warmup_utc": [
  "2024-12-24 05:00:00+00:00",
  "2025-01-01 05:00:00+00:00"
 ],
 "sha256": "56a4bc8a84b7e21367c9aa4ee7122499d8d4760846441fa103d3965d83b89775",
 "bytes": 67921617,
 "cells_file": "nyc_taxi_zones_cells_v1.0.geojson",
 "cells_sha256": "29eeb6d42129b0a5356c88b23a436400ebfedd83dedd6a11d7cf0badfe807300"
}
```

## B. 字段字典

| 字段 | 类型 | 单位 | 含义 | 来源 | 缺失规则 | 缺失率(研究期) |
|---|---|---|---|---|---|---|
| cell_id | int64 | - | TLC 出租车分区编号（LocationID，1–263），空间单元主键 | nyc_taxi_zones | 不缺失 | 0.00% |
| hour_utc | datetime64[ns, UTC] | UTC 时刻 | 小时起点（UTC，tz-aware），时间主键之一 | derived | 不缺失 | 0.00% |
| pickups | float64 | 次/小时 | 该分区该小时上客量（yellow+green），预测目标 | nyc_tlc_trips | 数据源缺失小时为 NaN（不填 0）；真实 0 记为 0 | 0.00% |
| yellow | float64 | 次/小时 | 黄色出租车上客量 | nyc_tlc_trips | 同 pickups | 0.00% |
| green | float64 | 次/小时 | 绿色出租车上客量 | nyc_tlc_trips | 同 pickups | 0.00% |
| pickups_status | str | 枚举 | observed / source_missing：全市小时总量低于同一当地周内小时中位数 10% 判为数据源缺失 | derived | 不缺失 | 0.00% |
| fc_precip_mm | float64 | mm/h | 前一日起报的降水预报（precipitation_previous_day1），最近格点；为 [h, h+1) 累计量（Open-Meteo 以小时末标记，已前移 1 小时对齐） | openmeteo_previous_runs | 接口缺测为 NaN，不插补 | 0.00% |
| fc_temp_c | float64 | °C | 前一日起报的 2 m 气温预报 | openmeteo_previous_runs | 同上 | 0.00% |
| fc_apparent_temp_c | float64 | °C | 前一日起报的体感温度预报 | openmeteo_previous_runs | 同上 | 0.00% |
| fc_rh | int64 | % | 前一日起报的相对湿度预报 | openmeteo_previous_runs | 同上 | 0.00% |
| fc_wind_ms | float64 | m/s | 前一日起报的 10 m 风速预报 | openmeteo_previous_runs | 同上 | 0.00% |
| oracle_precip_mm | float64 | mm/h | ERA5 再分析降水（仅参考实验 R1，预测时不可得）；同样前移 1 小时为 [h, h+1) 累计 | openmeteo_historical_weather | 同上 | 0.00% |
| oracle_temp_c | float64 | °C | ERA5 再分析气温（仅参考实验） | openmeteo_historical_weather | 同上 | 0.00% |
| oracle_apparent_temp_c | float64 | °C | ERA5 再分析体感温度（仅参考实验） | openmeteo_historical_weather | 同上 | 0.00% |
| oracle_rh | int64 | % | ERA5 再分析相对湿度（仅参考实验） | openmeteo_historical_weather | 同上 | 0.00% |
| oracle_wind_ms | float64 | m/s | ERA5 再分析 10 m 风速（仅参考实验） | openmeteo_historical_weather | 同上 | 0.00% |
| obs_temp_c | float64 | °C | KNYC/KLGA/KJFK 例行 METAR 气温，反距离加权到分区质心 | iem_asos_nyc | 该小时无站点报告则 NaN，obs_missing=True | 0.09% |
| obs_n_stations | int16 | 个 | 该小时参与加权且有报告的气象站数 | derived | 不缺失 | 0.00% |
| obs_rh | float64 | % | 站点相对湿度（IDW） | iem_asos_nyc | 同上 | 0.09% |
| obs_wind_ms | float64 | m/s | 站点风速（节→m/s，IDW） | iem_asos_nyc | 同上 | 0.09% |
| obs_pressure_hpa | float64 | hPa | 海平面气压（IDW；KNYC 不报，由 LGA/JFK 加权） | iem_asos_nyc | 同上 | 0.09% |
| obs_precip_mm | float64 | mm/h | 过去 1 小时降水（p01i，英寸→mm，微量记 0，IDW）；也作为雨天评估切片标签 | iem_asos_nyc | 同上 | 0.09% |
| obs_missing | bool | bool | 任一气象变量无可用站点 | derived | 不缺失 | 0.00% |
| aq_pm25 | float64 | µg/m³ | AirNow 小时 PM2.5，25 km 内最近 4 站 IDW | airnow_hourly | 该小时无站点报告则 NaN，aq_missing=True | 0.01% |
| aq_n_stations | int16 | 个 | 该小时参与加权且报告 PM2.5 的监测站数 | derived | 不缺失 | 0.00% |
| aq_o3 | float64 | ppb | AirNow 小时臭氧（IDW） | airnow_hourly | 同上 | 0.30% |
| aq_no2 | float64 | ppb | AirNow 小时 NO2（IDW） | airnow_hourly | 同上 | 5.55% |
| aq_missing | bool | bool | 任一污染物无可用站点 | derived | 不缺失 | 0.00% |
| cell_name | str | - | 分区名称 | nyc_taxi_zones | 不缺失 | 0.00% |
| group | str | - | 所属行政区（borough） | nyc_taxi_zones | 不缺失 | 0.00% |
| n_transport | int64 | 个 | 交通设施数（公交站、停车场、车站等，OSM 2025-01-01 快照） | osm_newyork_20250101 | 无设施记 0 | 0.00% |
| n_commercial | int64 | 个 | 商业设施数（shop=*、银行） | osm_newyork_20250101 | 无设施记 0 | 0.00% |
| n_food | int64 | 个 | 餐饮设施数 | osm_newyork_20250101 | 无设施记 0 | 0.00% |
| n_residential | int64 | 个 | 居住类要素数 | osm_newyork_20250101 | 无设施记 0 | 0.00% |
| n_education | int64 | 个 | 教育设施数 | osm_newyork_20250101 | 无设施记 0 | 0.00% |
| n_medical | int64 | 个 | 医疗设施数 | osm_newyork_20250101 | 无设施记 0 | 0.00% |
| n_office | int64 | 个 | 办公要素数 | osm_newyork_20250101 | 无设施记 0 | 0.00% |
| n_leisure_scenic | int64 | 个 | 休闲/旅游设施数 | osm_newyork_20250101 | 无设施记 0 | 0.00% |
| n_public_service | int64 | 个 | 公共服务设施数 | osm_newyork_20250101 | 无设施记 0 | 0.00% |
| n_subway_stations | int64 | 个 | 地铁站数（station=subway） | osm_newyork_20250101 | 无设施记 0 | 0.00% |
| area_km2 | float64 | km² | 分区面积（UTM 18N 计算） | nyc_taxi_zones | 不缺失 | 0.00% |
| dist_center_km | float64 | km | 分区质心到时报广场的球面距离 | derived | 不缺失 | 0.00% |
| hour_start | datetime64[ns, America/New_York] | America/New_York 时刻 | 小时起点的当地时间（含夏令时，tz-aware） | derived | 不缺失 | 0.00% |
| local_date | object | date | 当地日期 | derived | 不缺失 | 0.00% |
| is_holiday | bool | bool | 当地日期是否为美国联邦假日 | us_federal_holidays_2025 | 不缺失 | 0.00% |
| in_period | bool | bool | 是否属于研究期（False 为 8 天特征预热期，不参与训练/评估） | derived | 不缺失 | 0.00% |

## C. 数据源

| source_id | 名称 | 发布方 | 用途 | 角色 | 许可 | 引用格式 | 获取地址 |
|---|---|---|---|---|---|---|---|
| openmeteo_previous_runs | Open-Meteo Previous Runs API (previous_day1) | Open-Meteo | main | weather | CC BY 4.0 (free API for non-commercial use) | Weather data by Open-Meteo.com (CC BY 4.0); values resampled to H3 cells | https://open-meteo.com/en/docs/previous-runs-api |
| openmeteo_historical_weather | Open-Meteo Historical Weather API (ERA5 reanalysis) | Open-Meteo | reference | weather | CC BY 4.0 (free API for non-commercial use) | Weather data by Open-Meteo.com (CC BY 4.0) | https://open-meteo.com/en/docs/historical-weather-api |
| openmeteo_historical_forecast | Open-Meteo Historical Forecast API | Open-Meteo | reference | weather | CC BY 4.0 (free API for non-commercial use) | Weather data by Open-Meteo.com (CC BY 4.0) | https://open-meteo.com/en/docs/historical-forecast-api |
| nyc_tlc_trips | NYC TLC Trip Record Data (yellow + green taxi) | NYC Taxi & Limousine Commission | main | target | NYC Open Data Terms of Use (public data, attribution requested) | NYC Taxi & Limousine Commission, TLC Trip Record Data | https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page |
| nyc_taxi_zones | NYC TLC Taxi Zones (shapefile + lookup) | NYC Taxi & Limousine Commission | main | spatial_unit | NYC Open Data Terms of Use | NYC Taxi & Limousine Commission, Taxi Zone Shapefile | https://d37ci6vzurychx.cloudfront.net/misc/taxi_zones.zip |
| iem_asos_nyc | ASOS hourly METAR observations (KNYC Central Park, KLGA, KJFK) via IEM | Iowa Environmental Mesonet (Iowa State University); observations by NWS/FAA | main | station_meteorology+rain_labels | public domain observations; IEM requests acknowledgement | Iowa Environmental Mesonet ASOS archive (mesonet.agron.iastate.edu) | https://mesonet.agron.iastate.edu/request/download.phtml |
| airnow_hourly | EPA AirNow hourly observation files (HourlyData) and monitoring site locations | U.S. EPA AirNow | main | air_quality | U.S. government work, public domain; data are preliminary and unvalidated | U.S. EPA AirNow (www.airnow.gov) | https://files.airnowtech.org/airnow/ |
| osm_newyork_20250101 | OpenStreetMap New York State extract, 2025-01-01 snapshot | OpenStreetMap contributors (via Geofabrik) | main | geo | ODbL 1.0 | © OpenStreetMap contributors | https://download.geofabrik.de/north-america/us/new-york-250101.osm.pbf |
| us_federal_holidays_2025 | U.S. federal holidays 2025 (OPM) | U.S. Office of Personnel Management | main | holiday | U.S. government work, public domain | U.S. Office of Personnel Management, Federal Holidays 2025 | https://www.opm.gov/policy-data-oversight/pay-leave/federal-holidays/ |

## D. 原始文件与 SHA-256

| source_id | 文件 | 版本 | 获取时间 | 字节 | SHA-256 |
|---|---|---|---|---|---|
| airnow_hourly | data/raw/airnow_hourly/airnow_hourlydata_2024-12.zip | 2024-12: 192 hourly files, 0 missing | 2026-12-08T11:50:21+08:00 | 14990540 | 1d007e6d0e1455b7c307e7625c313e21730523e54d459e3ab24eac21c46da2e2 |
| airnow_hourly | data/raw/airnow_hourly/airnow_hourlydata_2025-01.zip | 2025-01: 744 hourly files, 0 missing | 2026-12-08T11:52:20+08:00 | 56094700 | c14c729c48e0cba078b3ba9220fb15431dab908afefd4ef137ff3da15418af0b |
| airnow_hourly | data/raw/airnow_hourly/airnow_hourlydata_2025-02.zip | 2025-02: 672 hourly files, 0 missing | 2026-12-08T11:54:03+08:00 | 51222224 | 8465cd302128c0af60ec1f838f521b2d0867c106b4268a51b809957baad87e08 |
| airnow_hourly | data/raw/airnow_hourly/airnow_hourlydata_2025-03.zip | 2025-03: 744 hourly files, 0 missing | 2026-12-08T10:32:04+08:00 | 58026181 | 16c6fb5dd252fe394e2110763623da1e2cb54bbc2dce45ce256d753702d3e29f |
| airnow_hourly | data/raw/airnow_hourly/airnow_hourlydata_2025-04.zip | 2025-04: 720 hourly files, 0 missing | 2026-12-08T10:33:57+08:00 | 55866910 | dcf3a5fe58e798bb2f5e6e5ed57394751bc9b465234bde88ea5714b7c5411681 |
| airnow_hourly | data/raw/airnow_hourly/airnow_hourlydata_2025-05.zip | 2025-05: 744 hourly files, 0 missing | 2026-12-08T10:35:55+08:00 | 57619334 | 2f4f4bdb4cf1bc2344a45a8ebcf376a1eebf767690990fc8b8aacb9fa00cc3f8 |
| airnow_hourly | data/raw/airnow_hourly/airnow_hourlydata_2025-06.zip | 2025-06: 720 hourly files, 0 missing | 2026-12-08T10:37:48+08:00 | 55780357 | 7aec3bcc81dddd140bfe6ad2706ba37e99aa885d4fb4520dfee04a0393120df5 |
| airnow_hourly | data/raw/airnow_hourly/airnow_hourlydata_2025-07.zip | 2025-07: 24 hourly files, 0 missing | 2026-12-08T10:37:55+08:00 | 2463991 | 33723f6907c88354fe973b26913807c05e5efedf3a4438857106123590e82a6d |
| iem_asos_nyc | data/raw/iem_asos_nyc/asos_2024-12-24_2025-07-01.csv | routine METAR 2024-12-24..2025-07-01 | 2026-12-08T11:49:48+08:00 | 1005034 | fd9859d78eb6c004e1b41f98cb4f80a4ad54a305d7dc1e3a33b293836f1fe018 |
| nyc_taxi_zones | data/raw/nyc_taxi_zones/taxi_zone_lookup.csv | taxi_zone_lookup.csv | 2026-12-08T10:25:07+08:00 | 12331 | 1a99e105092230f8620f301edcca7f80d3080642ff404d28ed957d3fa222c8ed |
| nyc_taxi_zones | data/raw/nyc_taxi_zones/taxi_zones.zip | taxi_zones.zip | 2026-12-08T10:25:07+08:00 | 1022574 | f6d711917bb4340f8f644d5366c51665489eb2d426dd1a4a55677721ae5adf17 |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/green_tripdata_2025-01.parquet | green 2025-01 | 2026-12-08T11:49:44+08:00 | 1178451 | 84f3a121667157efcbf012c3566a6065df6f8e0312c678cb2f29cd72cc9c0f10 |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/green_tripdata_2025-02.parquet | green 2025-02 | 2026-12-08T11:49:45+08:00 | 1117474 | b3ffe16a96ba0c68c8a8f8b10f049294ae6eb8d21f2e13b3fdbd452fa2e3498e |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/green_tripdata_2025-03.parquet | green 2025-03 | 2026-12-08T10:26:03+08:00 | 1253510 | d58e8d08e5e8a34c12f0d3f5ea049ae25c7c8215218a6af7bf6b8124ecde1c79 |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/green_tripdata_2025-04.parquet | green 2025-04 | 2026-12-08T10:26:04+08:00 | 1269227 | 6cf7ca2a4dd8907437e2e4b4728f62b353712ff09b322223a61e01aecee02411 |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/green_tripdata_2025-05.parquet | green 2025-05 | 2026-12-08T10:26:04+08:00 | 1338798 | dcbf4afce26d1adc544a89ee1bdac88089b1bbaa300685144d31eee646da58bb |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/green_tripdata_2025-06.parquet | green 2025-06 | 2026-12-08T10:26:05+08:00 | 1212934 | 451bc9f29382cca5dc33db05ff399cb137735d19c7449bbaa8b3348b0824f8e3 |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/yellow_tripdata_2025-01.parquet | yellow 2025-01 | 2026-12-08T11:49:32+08:00 | 59158238 | 9af277e4c0d3f9deb30644da822981e1e7df6af58313170fd3aa8a474485488a |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/yellow_tripdata_2025-02.parquet | yellow 2025-02 | 2026-12-08T11:49:44+08:00 | 60343086 | 037cba555a73663f3a51a2c27816e40e3feb364769942bdf122b9da31e377bd3 |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/yellow_tripdata_2025-03.parquet | yellow 2025-03 | 2026-12-08T10:25:21+08:00 | 69964745 | 20c4b77cce457b7cfdae77c5069ca7dc91c167f876a41467f4502ab69487a186 |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/yellow_tripdata_2025-04.parquet | yellow 2025-04 | 2026-12-08T10:25:34+08:00 | 67352824 | 6f98938de9380a3f85600533816f0dc0e6d9b5b210e485d623952bac599bbe28 |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/yellow_tripdata_2025-05.parquet | yellow 2025-05 | 2026-12-08T10:25:49+08:00 | 77837865 | 7ef46bcd0fceee7f8c0bb38a532be05bceefabb512d4bb0b32a7727dd862b15c |
| nyc_tlc_trips | data/raw/nyc_tlc_trips/yellow_tripdata_2025-06.parquet | yellow 2025-06 | 2026-12-08T10:26:03+08:00 | 73542954 | 1bea7f5b09c744414451fa7fef09fbc5a393ffb1621c859be6ba0df23a14e1b6 |
| openmeteo_historical_weather | data/raw/openmeteo_historical_weather/nyc_2024-12-24_2025-07-01.json | oracle; 35 points; 2024-12-24..2025-07-01 | 2026-12-08T11:55:37+08:00 | 6638438 | 386fa9c7013f47905f20a45599a47780da871ad3d9c62bf38d74f9ed1206bea4 |
| openmeteo_previous_runs | data/raw/openmeteo_previous_runs/nyc_2024-12-24_2025-07-01.json | fc_d1; 35 points; 2024-12-24..2025-07-01 | 2026-12-08T11:55:24+08:00 | 6651923 | 7c95d926827e85480f365e1df0634be3b1b24c6e81d942419321172cb76b44e8 |
| osm_newyork_20250101 | data/raw/osm_newyork_20250101/new-york-250101.osm.pbf | Geofabrik dated extract 2025-01-01 | 2026-12-08T10:29:35+08:00 | 458548655 | 918bcd164fb4f95c94ef9d647c4e02478ab4a65f6eb7d12c6f954fc222f6b933 |
