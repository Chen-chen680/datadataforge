# Plan review: is JinanFlow on-topic (切题)?

> **Update 2026-12-08 (Beijing).** Gate 1 failed for Jinan, so the main study now runs on NYC (see `PLAN.md` §0). The design, rules and stage structure below still apply; Jinan-specific sources and H3 cells are replaced by NYC sources and TLC taxi zones. The final requirement-to-evidence checklist is the appendix of `docs/技术报告.md`.

Reviewed `PLAN.md` (2026-12-07) and `项目预案.md` against every requirement in `参赛说明.md`.

**Verdict: on-topic.** The core of the plan matches the track's own example task: hourly pickups per region, predicted one hour ahead, a trip-history-only baseline, and a source-by-source ablation. Nothing needs a change of direction. The review found **14 gaps**, all fixable within the window:
- **4 high:** a missing ablation group; no semantic alignment; static data that postdates the forecast time; a holiday group with nothing to evaluate.
- **6 medium** and **4 low.**

Fixes for all of them are now in `PLAN.md` and `DEV_PLAN.md`.

The rules text in `参赛说明.md` breaks off at "建议至少包含下列四组". The full text was not found online. Read the platform page to confirm the four groups (see H1).

---

## 1. Traceability matrix

✅ covered · ⚠️ partial before review (now fixed) · ❌ missing before review (now fixed)

### Task statement
| Requirement | Where addressed | Status |
|---|---|---|
| Cross-domain fusion of trip, weather/environment and geo-facility data | PLAN §2 | ✅ |
| Alignment in **time, space and semantics** (时间、空间和语义) | Time and space: PLAN §3.1. Semantics: none before review | ❌ → PLAN §3.10 semantic layer |
| Region-level fused dataset; city chosen by the team | PLAN §3.3 | ✅ |
| Example target: next-hour pickups per region | PLAN §3.1 | ✅ exact match |
| Analyze each domain's contribution | Ablation PLAN §3.7 | ✅, plus grouped SHAP (§3.11) |

### Specific tasks
| Requirement | Where | Status |
|---|---|---|
| 1. Handle field differences (字段差异) | — | ❌ → semantic layer: units, codes, taxonomy |
| 1. Timezone conversion | §3.1 | ✅, plus the alignment matrix (§3.10) |
| 1. Spatial matching | H3, GCJ-02 check | ✅ |
| 1. Missing values and abnormal records | §3.2, DEV_PLAN S2 | ✅ |
| 1. Unified spatial unit and time granularity, **with rationale** (说明选择依据) | Choice only, no evidence | ⚠️ → scale-sensitivity experiment (§3.12) |
| 2. Predict from history + external features | §3.4–3.5 | ✅ |
| 2. Analyze changes at peak, weekend and rain | §3.8 slices + descriptive analysis | ✅ |
| 3. Baseline = trip history + timestamp features only | §3.4 G0 | ✅ (holiday excluded) |
| 3. Add each external source to the baseline | §3.7 | ✅ |
| 3. "Add **or remove**" sources | leave-one-out | ✅ |
| 3. At least four groups when both weather and geo are fused | Only G0, +W, +G and ALL | ⚠️ → explicit **G0+W+G** added (H1) |

### 需求目标 and encouraged innovations
| Requirement | Status |
|---|---|
| Traceable sources | ✅ `provenance/sources.yaml` + SHA-256 |
| Clear cross-domain association | ⚠️ → alignment matrix with join keys and availability lag per source |
| Reusable dataset | ✅ aligned values plus a field dictionary; features are rebuilt by code |
| Reference value for 交通服务配置 (transport-service planning) | ⚠️ → governance section in the analysis (L1) |
| Innovation: aligning time granularity and spatial scale | ⚠️ → scale sensitivity (M1) |
| Innovation: handling missing information | ✅ source-missing vs true zero; outage robustness test |
| Innovation: **source reliability** | ❌ → reliability profile + forecast-vs-station skill (M2) |
| Innovation: interpreting fusion results | ⚠️ → grouped SHAP by source and slice (M3) |

### Data rights (数据权限 1–5)
| Rule | Status |
|---|---|
| 1. Check the license before use | ✅ P-steps; per-source license recorded |
| 2. Attribution and citation | ✅ PLAN §7 |
| 3. Derived data follows the source license | ✅ ODbL share-alike stated. Conditional data must not be published (the repo is public: see DEV_PLAN §9) |
| 4. Record version, time, URL and join method | ✅ |
| 5. Protect raw records | ✅ aggregates only; raw stays git-ignored |
| Trip data is the basis, plus at least one other domain | ✅ (weather alone already qualifies) |

### Basic requirements (一)
| # | Requirement | Status |
|---|---|---|
| 1 | Data description content | ✅ |
| 2 | Chronological split, test after train | ✅ |
| 3 | Only information available at forecast time | ⚠️ static facility snapshots are dated after the forecast time (H3) → fixed. Weather ✅ (day-ahead). AQ ✅ (t−1). |
| 4 | Same config, test range and metrics; MAE reported | ✅ prefix-based groups under one frozen config |
| 5 | Typical success and failure cases | ✅, now keyed so they can be checked against the data (L2) |
| 6 | QC covers gaps, spatial matching, time alignment, missing values and leakage; missing ≠ zero | ✅, plus validation of the GPS-derived target (M5) |

### Review dimensions (二)
| Dimension | Status |
|---|---|
| Data fusion | ✅ after the H2 and M1 fixes |
| Data quality | ✅ |
| Prediction effect: baseline, consistency, overall + per-condition results, conclusions supported by evidence | ✅; small slices helped by rolling-origin backtests (M6) |
| Reproducibility | ⚠️ reviewers can't get the raw data, and conditional data isn't redistributable → two-level reproduction (M4) |

### Deliverables 1–6
All six are mapped (PLAN §6). The tech report needs an architecture figure (L3).

---

## 2. Findings

### High
**H1. The four recommended ablation groups aren't all present.** With weather and geo both fused, the truncated rule almost certainly expects G0, G0+W, G0+G and G0+W+G. The plan had ALL (W+A+G) but no G0+W+G.
- *Fix:* the main table now has all four, plus G0+A and ALL. Leave-one-out stays.

**H2. No semantic alignment.** The task asks for association in "时间、空间和语义". Field differences (字段差异) are named explicitly in task 1. The plan only handled time and space.
- *Fix:* add a semantic layer, `configs/semantic_map.yaml`, covering:
  - one functional taxonomy for parking categories, OSM tags and bus/metro → L1 classes (transport, commercial, food, residential, education, medical, office, leisure/scenic, public service)
  - canonical units (km/h → m/s; CO in mg/m³)
  - code dictionaries: GPS `state`, `aqi_level`, district codes in GB/T 2260 form
- It is documented as a table in the data description.

**H3. Some static geo data was published after the forecast time.** 停车场 and 地铁出入口 are snapshots from 2025-06 to 2026-05, and a current OSM extract is from 2026. For a June–July 2025 period, these were not available at forecast time, which strictly violates rule (一)3.
- *Fix:* the main geo group uses only:
  - 济南市公交站点, snapshot 2025-04
  - the dated OSM extract `china-250101.osm.pbf` (Geofabrik, 1.29 GB, confirmed downloadable)
- The later snapshots go into a labeled reference experiment.

**H4. The holiday group has nothing to test in a June–July window.** 端午 2025 is May 31 – Jun 2. A Jul 18–31 test window has no holidays, so G0+H would just repeat G0.
- *Fix:* H leaves the main ablation. It comes back only if the final period contains holidays in the test range. The holiday table is still built and documented.

### Medium
**M1. No evidence for the choice of H3 resolution 7 / 1 h.** The rules require stating the rationale, and alignment across scales is an encouraged innovation.
- *Fix:* run G0 and ALL at H3 resolutions 6, 7 and 8. Report the zero ratio, WAPE and the fusion gain at each scale. This shows where external data helps (expected: sparser, finer cells).

**M2. Source reliability is missing, and one domain leaked into another.** The AQ dataset also carries station meteorology (temperature, RH, wind, pressure). Putting that in the AQ group would mix two domains in one ablation.
- *Fix:*
  - Station meteorology moves to the weather group as `wobs` (t−1 observations), beside the day-ahead forecast `wfc`.
  - Add a reliability profile per source: completeness, latency, and consistency.
  - Score forecast skill of `wfc` against the in-situ `wobs`.
  - Outage test: blank one group in the test set and measure how much worse MAE gets.

**M3. Interpretation stopped at ablation deltas.**
- *Fix:* LightGBM `pred_contrib` (TreeSHAP), summed by group prefix and reported overall and per slice (rain vs dry, peak vs off-peak).

**M4. Reviewers can't reproduce from raw data.** Raw trip records can't be submitted, and conditional data can't be redistributed.
- *Fix:* two-level reproduction.
  - (a) `--from-panel`: the submitted fused dataset reproduces every metric exactly.
  - (b) raw → panel: download scripts plus SHA-256 verification for anyone who obtains the same raw files.

**M5. The target is inferred, but the inference is never validated.** Tier A pickups come from GPS state transitions, not from trip records.
- *Fix:* QC section on pickup detection:
  - distributions of trips per vehicle per day, trip duration and trip distance
  - daily profile shape
  - share of transitions with an uncertain gap
  - if Tier B is approved, compare against the order counts

**M6. Small test window.** Two weeks may hold only a few dozen rainy or polluted hours.
- *Fix:* keep the main test window. Add a supplementary rolling-origin backtest: 3 chronological folds, each test fold after its own training data, with the same config for every group. Report it separately.

### Low
**L1. Governance use.** Add a short section to the analysis: cells where rain or peak demand surges, translated into dispatch and taxi-stand implications (服务配置).

**L2. Cases must be checkable.** Every case is listed with `cell_id`, `hour_start`, actual, predicted, and the input values behind it.

**L3. Architecture figure** in the tech report (the 架构说明 requirement).

**L4. Tier C (NYC) is allowed but weaker.** Its zones are already aggregated, so spatial matching becomes trivial and the fusion dimension scores lower. It also departs from the registered Jinan proposal. Use it only as a last resort, and state the change and the reason.

---

## 3. What is fine and should stay
- **Air quality as a domain.** "气象环境" covers environmental data.
- **LightGBM as the main model.** The rules say complex models are not required.
- **The pollution slice.** It is not required, but it is relevant. In summer it is O3-driven and small, so report its size.

## 4. Scope to avoid (off the critical path)
- STGNN before everything else is frozen.
- The 1.2 B-row conditional GPS dataset.
- The taxi-mounted 走航 sensor data (1.65 B rows). Interesting, but not required.
- Dashboards or interactive demos. The rules don't score them.
