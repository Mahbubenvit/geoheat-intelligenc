# Methodology: from rasters to the heat vulnerability index (Stages 6–7)

This page describes how GeoHeat Intelligence turns the open data fetched in Stage 5 into indicators. It also
covers what the resulting numbers can and cannot be used for. The code lives in `backend/app/gis/`:

| File | What it does |
|---|---|
| `masks.py` | quality masks |
| `indicators.py` | physical conversions and scaling |
| `grid.py` | the common grid |
| `pipeline.py` | per-dataset processing |

`backend/app/services/analysis.py` stores the results. Every step is covered by tests in
`backend/tests/test_analysis.py`, which use a synthetic city with known answers.

> **Three caveats that apply to everything below**
> 1. **LST is not air temperature.** Land surface temperature (LST) is the radiative "skin" temperature of
>    roofs, roads, fields and tree canopies at the moment the satellite passes, around 10:00–10:30 local
>    time for Landsat and Terra. On a summer morning a dark roof can be 20 °C warmer than the air above it.
> 2. **Sentinel-2 has no thermal band.** It is used only for vegetation (NDVI). All temperatures come from
>    Landsat or MODIS.
> 3. **The UHVI is not validated.** It is an initial, conceptual index of *relative* heat vulnerability
>    *within one city*. Its weights have not been calibrated against health outcomes, and values are not
>    comparable between cities. Every result row stores its weights and `model_version`.

## 1. Analysis grid

Inputs arrive at different resolutions and in different projections:

| Dataset | Resolution | Projection |
|---|---|---|
| Sentinel-2 | 10 m | UTM |
| WorldCover | 10 m | WGS 84 |
| Landsat | 30 m (thermal is 100 m native) | UTM |
| WorldPop | about 100 m | WGS 84 |
| MODIS | about 1 km | sinusoidal |

The pipeline builds one grid in the city's **UTM zone**, with square **250 m cells** by default
(`resolution_m` can be set from 100 to 2000). A cell belongs to the city when its centre lies inside the OSM
boundary. Each input is processed at its native resolution first, masked to the boundary, and then
resampled onto the grid:

* **Means** (LST and NDVI) use area-weighted averaging. A cell gets a value from a scene only if at
  least **50 %** of its area had valid pixels. Otherwise it is *no data*, so a single clear pixel never
  stands in for a mostly cloudy cell.
* **Population** uses area-weighted **summation**, which preserves the total. The run reports
  `total_ratio`, the gridded total divided by the source total. For Dresden it is 0.992.

## 2. Land surface temperature

**Landsat 8/9 Collection 2 Level-2, ST_B10**

* **Conversion:** `K = DN × 0.00341802 + 149.0`, then `°C = K − 273.15`.
* **Masking:** `QA_PIXEL` removes fill, dilated cloud, cirrus, cloud, cloud shadow and snow (bits 0–5).
  Water is kept, because its surface temperature is real.
* **Plausibility:** values outside −60 to 80 °C are treated as retrieval failures.
* **Statistics** per scene: mean, minimum, maximum, median, and `valid_pixel_fraction`, which is the
  share of the city's pixels that were usable.
* **Baseline:** the median LST of **densely vegetated pixels** (NDVI ≥ 0.5, computed from the same
  scene's surface reflectance) inside the city. `anomaly = mean − baseline` therefore says how much
  warmer the city's surfaces are on average than its own green surfaces at the same moment. This is an
  intra-urban measure, not the classic urban–rural surface urban heat island (SUHI), which would need a
  rural reference ring.
* **Hotspots:** pixels hotter than the city mean plus *k* standard deviations, with *k* = 1 by default
  (`hotspot_k`). The run reports the area in km² and the threshold in °C.
* **Composite:** the per-cell **median** over all scenes. This is used for the heat component H.

**MODIS MOD11A1/MYD11A1, about 1 km, day and night**

* **Conversion:** `K = DN × 0.02`.
* **QC filter:** mandatory QA bits must be 00 or 01, and the LST error must be ≤ 2 K. A QC value of 0
  means "good quality", so the QC file's nodata flag of 0 is deliberately ignored.
* **What it adds:** night-time surface temperature, which Landsat does not provide in this pipeline.
* **Limits:** at 1 km resolution MODIS describes districts, not streets. It is stored as day and night
  statistics. It feeds H only when no Landsat scene is available, and the run says so (`heat_source`).

## 3. Vegetation: NDVI from Sentinel-2 L2A

* **Formula:** `NDVI = (B08 − B04) / (B08 + B04)` on surface reflectance.
* **Reflectance offset:** from processing baseline 04.00 (January 2022) onward,
  `reflectance = (DN − 1000) / 10000`. The pipeline applies this offset by baseline, or by acquisition
  date when the baseline isn't recorded. It was verified on the real Dresden scenes: only with the offset
  does water come out at about 2 % red reflectance. Without it, NDVI would be biased low by about 0.3.
* **Masking:** the SCL scene classification (20 m, mapped to 10 m by nearest neighbour) removes no-data,
  saturated pixels, cloud shadow, medium- and high-probability cloud, cirrus and snow.
* **Water** (SCL 6) is also excluded. Water has low NDVI, but it is not a "lack of vegetation" in the heat
  sense. Vegetation statistics therefore describe land surfaces.
* **Statistics:**
  * mean NDVI;
  * `vegetation_percentage`, the share of valid land pixels with NDVI ≥ 0.3 (configurable);
  * `low_vegetation_area_km2`;
  * `valid_pixel_fraction` relative to land pixels.

## 4. Population and built-up share

* **Population:** WorldPop people-per-pixel, constrained or unconstrained as fetched in Stage 5, is
  summed onto the grid and stored in `population_grids`. A cell with no source data is `NULL`, which is
  different from 0 people.
* **Built-up share:** the fraction of each cell classified as built-up (class 50) in ESA WorldCover. When
  a city spans several tiles, they are mosaicked first.

## 5. UHVI components and index

| Component | Input | Scaling to 0–100 |
|---|---|---|
| **H** heat exposure | Landsat LST composite | city's 2nd percentile → 0, 98th → 100 (clipped) |
| **P** population | people per km² | same percentile scaling |
| **G** lack of vegetation | NDVI composite | same, **inverted** (low NDVI → high G) |
| **B** built-up | WorldCover built-up share | absolute: % of the cell |
| **S** social sensitivity *(optional)* | an imported indicator such as the share aged 65+ | percentile scaling (inverted if lower = worse) |

The index is `UHVI = w_H·H + w_P·P + w_G·G + w_B·B + w_S·S`. The default weights are 0.40, 0.30, 0.20, 0.10
and 0, so S is off. The weights can be changed per run but must sum to 1. Named presets are available from
`GET /api/analysis/uhvi-model`:

| Preset | H | P | G | B | S |
|---|---|---|---|---|---|
| `default` | 0.40 | 0.30 | 0.20 | 0.10 | 0 |
| `equal` | 0.25 | 0.25 | 0.25 | 0.25 | 0 |
| `heat_focused` | 0.60 | 0.20 | 0.10 | 0.10 | 0 |
| `with_social` | 0.35 | 0.20 | 0.15 | 0.10 | 0.20 |

None of these presets is validated. They are starting points for comparison.

Percentile scaling (2–98) is used instead of min–max so that one extreme pixel, such as a smelter roof,
doesn't compress everyone else's score.

**Missing data:** if a component with a non-zero weight is missing for a cell, that cell's UHVI and class
are `NULL`. The index is never computed from the remaining components, and never defaults to 0. Typical
causes are cells mostly covered by cloud in every scene, and cells that are mostly water (no NDVI).

**Main driver:** for each cell, the API and exports report the component that contributes most to its
index (the largest w·score). This tells a planner *why* a cell ranks high, whether that is heat, people or
missing greenery, and each calls for a different response.

**Reading the result:** because H, P, G and S are scaled *within the city*, "Very High" means "among the most
exposed and most populated parts of *this* city". It does not mean "dangerous in absolute terms". The
population weight also means dense districts rank high by construction, so the "population in High/Very
High cells" figure should be read with the weights in mind. For Dresden, 2026, with the default weights,
that figure is about 54 % of residents.

### 5a. Class breaks (Stage 7)

| Method | Breaks | Use it when |
|---|---|---|
| `equal_interval` (default) | fixed 20 / 40 / 60 / 80 | comparing runs, weightings or years: the same value always gets the same class |
| `quantile` | the run's 20th, 40th, 60th and 80th percentiles | ranking: each class holds a fifth of the cells |
| `jenks` | Fisher–Jenks natural breaks, which minimise the variance within classes | the distribution has real clusters |

Fisher–Jenks is solved exactly by dynamic programming on up to 2,000 quantile points of the data, so the
result is deterministic.

The breaks used are stored with every result row (`classification_method`, `class_breaks`) and shown in
the map legend. Quantile and Jenks breaks depend on the run's own distribution, so the same UHVI value can
fall into different classes in two runs.

For Dresden with the default weights:

| Method | Breaks | Very High cells |
|---|---|---|
| equal interval | 20 / 40 / 60 / 80 | 263 |
| quantile | 15.3 / 35.9 / 49.2 / 64.7 | 1,050 |
| Jenks | 17.7 / 36.0 / 52.3 / 69.5 | 755 |

The choice of breaks changes the "Very High" area more than any plausible change of weights does (see 5c).

### 5b. Social sensitivity S (Stage 7)

Heat harms some people more than others: older residents, infants, people living alone, and people with
low income or poor housing. Free *global* grids don't resolve this inside a city. WorldPop's age/sex
structures, for example, take each census region's age profile and spread it over the population grid
([Pezzulo et al. 2017](https://www.nature.com/articles/sdata201789)). Inside one city the share of residents
aged 65+ is then nearly constant, and using it would only look like a social analysis.

S is therefore an **import**. It takes a **rate or share** (never a count) from a source that does vary
within the city:

* a census grid, for example Germany's Zensus 2022 100 m grid or the Eurostat GEOSTAT 1 km census grid;
* a city's district statistics, for example the share of residents aged 65+ per district.

It can be a raster, or polygons with a numeric column. Polygons are rasterised at 50 m in the city's UTM
zone. The import rejects indicators that are constant across the city. Name, source, year and licence are
stored as provenance. Use `--social-lower-is-worse` for indicators such as income, where higher values
mean *less* vulnerable. S only enters the index when its weight is above 0.

### 5c. Weight sensitivity (Stage 7)

The weights are a judgement, so every run can be tested against them (`sensitivity` job, or
`scripts.analyze --sensitivity`). The test has two parts:

* **Monte Carlo:** 500 weight vectors are drawn from a Dirichlet distribution centred on the chosen
  weights. A concentration of 50 lets a weight of 0.4 typically move by about ±0.07. Every cell is
  recomputed and reclassified with the run's method, and each cell gets a **class stability**: the share
  of draws that keep its class. This is stored in `class_stability` and shown as the *Class robustness*
  map layer.
* **One at a time:** each weight is raised and lowered by 0.1, with the other weights rescaled to keep the
  sum at 1. The test reports the share of cells that change class, which shows the **most influential
  weight**.

Results for Dresden, default weights, Jenks breaks:

| Measure | Result |
|---|---|
| Mean class stability | 93 % |
| Cells keeping their class in ≥ 80 % of draws | 85 % |
| Rank correlation with the original (median Spearman ρ) | 0.998 |
| High / Very High cells that stay High / Very High | 97 % |
| Most influential weight | population, P (±0.1 changes the class of 11–12 % of cells) |
| Then | heat (7–8 %), vegetation (7 %), built-up (4–5 %) |

The *ranking* of places is therefore robust. The exact class boundaries are less so. Cells with low
robustness lie near a class break and should be read as "between two classes".

## 6. Outputs and reproducibility

| Table / file | Contents |
|---|---|
| `temperature_statistics` | one row per Landsat / MODIS-day / MODIS-night scene (real rows replace earlier real rows for the same scene) |
| `vegetation_statistics` | one row per Sentinel-2 scene |
| `population_grids` | WorldPop on the analysis grid (`source = 'WorldPop'`) |
| `vulnerability_results` | one row per cell: H, P, G, B, S, UHVI, class, weights, `model_version`, `classification_method`, `class_breaks`, `class_stability`, job id. Each run is kept |
| `data/rasters/<CITY>/analysis/<run>/*.tif` | COGs in the city's UTM CRS (float32, NaN = no data): `lst_day_c`, `ndvi`, `population`, `builtup_pct`, `score_h/p/g/b/s`, `uhvi` |
| `…/cells.geojson` | every cell with its inputs, scores, UHVI, class, main driver and the caveats |

Real results always take precedence over sample (synthetic) rows in the API and dashboard.

## 6a. Dashboard statistics (Stage 8)

The dashboard computes everything from the stored cells of the latest run. Nothing is estimated, and cells
without a value are left out and counted.

* **LST vs. NDVI:** an ordinary least-squares fit over all cells with both values. It is shown as the
  change in surface temperature for **+0.1 NDVI**, with r and R². This is an *association between cells*,
  not a measured effect of planting. Shade, water, soil moisture and building materials all vary together
  with NDVI.
* **LST by built-up share:** the mean and interquartile range of cell LST in 10 % bands of WorldCover
  built-up share.
* **Residents by class:** the sum of cell population per UHVI class. It depends on the weights and the
  class breaks, which the chart states.
* **What makes a class high:** the mean `w·score` per component in each class. The segments add up to the
  class's mean UHVI.
* **City comparison:** the UHVI is left out on purpose, because it is relative within each city. LST is
  shown with its date, since scenes from different days and weather aren't directly comparable. The
  "surface heat vs. green areas" anomaly (mean minus vegetated baseline) is less date-sensitive.

## 6b. Climate Action Planner (Stage 9)

**Priority zones** are groups of the city's most vulnerable cells that share an edge. By default these are the
**top 10 % of scored cells by UHVI**. A percentile is used rather than the High and Very High classes because:

* classes depend on the class-break method;
* with natural breaks, High and Very High covered 36 % of Dresden and merged the whole inner city into a
  single 91 km² zone.

With the top 10 %, Dresden yields 34 zones (largest 10.7 km², about 40,500 residents), which is neighbourhood
scale. Zones need at least two cells.

**Ranking:** zones are ranked by *vulnerability-weighted residents*, Σ (residents × UHVI / 100) over the
zone's cells. This favours large, dense and very exposed areas over small or empty ones.

**Main driver and measures:** each zone's main driver is the component with the largest summed `w·score`.
Its measures are standard heat-adaptation categories from WHO heat–health action planning and US EPA heat
island guidance, matched to that driver:

| Driver | Measures |
|---|---|
| H | cool surfaces, shade, outdoor-worker protection |
| G | trees, green roofs, protecting existing green |
| B | unsealing, water-sensitive design, air flow |
| P | cooling places, warnings that reach people, busy routes first |
| S | outreach, health and care services |

Two extra measures can be added:

* the second driver's first measure, when that driver contributes at least 75 % as much as the main one;
* tree planting, when the zone's mean NDVI is below 0.2.

They are **options to examine**. GeoHeat does not estimate any measure's cooling effect, cost or local
feasibility.

## 7. Known limitations

* Two to three summer scenes describe *typical clear-sky summer mornings*, not heatwave extremes or nights.
* Landsat's thermal band is natively 100 m and resampled to 30 m by USGS, so detail finer than about
  100 m is not real.
* LST depends on surface emissivity. Collection 2 ST products already correct for it using ASTER GED,
  which carries its own uncertainty, typically 1–2 K.
* WorldPop is a model (census disaggregation), not a count. Its reference year can be several years older
  than the satellite scenes.
* Without an imported indicator, social vulnerability (age, income, health) is not represented. P is
  population density only.
* Class stability only measures sensitivity to the *weights*. It does not cover uncertainty in the inputs
  (LST retrieval, the WorldPop model) or in the choice of components itself.
