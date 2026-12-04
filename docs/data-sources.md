# Data sources and ingestion (Stage 5)

Every source is free and needs no account or API key. Ingestion stores **inputs only**: it fetches,
clips to the city boundary and registers each product with its provenance. Indicators such as LST in °C,
NDVI, the population grid and the UHVI are computed from these inputs by the processing pipeline in Stage 6.

| Step | Source | What is stored | Licence / attribution |
|---|---|---|---|
| `boundary` | OpenStreetMap via **Nominatim**; if that fails, **Overpass** (the admin area containing the city point whose name matches) | `cities.geometry` and a system `analysis_areas` row (`city_boundary`) | ODbL 1.0 – © OpenStreetMap contributors |
| `green_spaces` | OpenStreetMap via **Overpass API** | `green_spaces` polygons clipped to the city, with type and public/private flag | ODbL 1.0 |
| `satellite` › `landsat` | **Landsat 8/9 Collection 2 Level-2** (Planetary Computer `landsat-c2-l2`) | `lwir11` (ST_B10), `qa_pixel`, `red`, `nir08` as COGs; product `LST` | Public domain (USGS) |
| `satellite` › `sentinel2` | **Sentinel-2 L2A** (`sentinel-2-l2a`) | `B04`, `B08`, `SCL` as COGs; product `SURFACE_REFLECTANCE` (for NDVI only – no thermal band) | Copernicus open data |
| `satellite` › `modis` | **MODIS MOD11A1 v061** (`modis-11A1-061`) | `LST_Day_1km`, `LST_Night_1km`, QC bands; products `LST_DAY`, `LST_NIGHT` | NASA open data |
| `satellite` › `worldcover` | **ESA WorldCover** 2021 v200 / 2020 v100 (`esa-worldcover`) | `map` (class 50 = built-up); product `LAND_COVER` | CC BY 4.0 |
| `population` | **WorldPop** Global per country 2000–2020, 100 m (`wpgp`) | Population raster clipped to the city; product `POPULATION` | CC BY 4.0 |

## Running it

Run this on a machine with internet access (your Mac). Microsoft Planetary Computer signs asset URLs
anonymously and for free.

```bash
cd backend && source .venv/bin/activate
pip install -r requirements.txt                       # adds httpx, pystac-client, planetary-computer
python -m scripts.ingest --search dresden             # find the city code
python -m scripts.ingest --city DEU-DRESDEN           # all steps, default date range
```

Useful options:

| Option | Meaning |
|---|---|
| `--steps boundary,green_spaces` | Run only some steps. The boundary must come first. |
| `--datasets landsat,sentinel2` | Only some satellite products. |
| `--start 2025-06-01 --end 2025-08-31` | Date range. The default is the city's last hot season: June–August in the north, December–February in the south, the last 12 months in the tropics. |
| `--max-cloud 15` | Maximum scene cloud cover in % (default 20). |
| `--max-scenes 3` | Scenes per dataset. |
| `--population-year 2019` | Choose a WorldPop year. |
| `--population-file deu_ppp_2020.tif` | Use a WorldPop file you downloaded manually. |

The same steps run as background jobs. Use `POST /api/analysis/run` with `job_type` set to
`ingest_boundary`, `ingest_green_spaces`, `ingest_satellite`, `ingest_population` or `ingest_all`, or
click **Fetch open data for this city** in the app (analyst role). Progress lines appear in
`result_summary.progress`.

### When the boundary is not the city

OpenStreetMap sometimes matches a city name to a larger administrative unit. Dhaka, for example, returns
Dhaka *District* (about 1,440 km², mostly rural) instead of the city, which is split into two municipal
corporations. Ingestion prints a note when a boundary exceeds 1,000 km². Two options:

```bash
python -m scripts.ingest --city BGD-DHAKA --steps boundary,green_spaces \
  --boundary-name "Dhaka North City Corporation" --boundary-name "Dhaka South City Corporation"
python -m scripts.ingest --city BGD-DHAKA --steps boundary,green_spaces --boundary-file dhaka_city.geojson
```

* `--boundary-name` looks up each area and merges them. Repeat the option once per area.
* `--boundary-file` uses your own polygon instead.

Satellite and population rasters already cover the old, larger area, so they need not be fetched again.
Re-running `scripts.analyze` clips everything to the new boundary.

## How scenes are chosen

1. A STAC search covers the city's bounding box and the date range.
2. Landsat is restricted to Landsat 8/9, which carry the TIRS thermal sensor. Landsat 7 is excluded.
3. A scene must cover at least **95 % of the city boundary**, so mosaicking half-scenes is avoided.
4. The scene's `eo:cloud_cover` must be at or below `--max-cloud`.
5. Candidates are ranked least-cloudy first, then newest. Ingestion works down the list, and a
   candidate that fails (for example a missing asset) is reported and the next one is used.
6. WorldCover is static: ingestion takes every tile of the newest year that together covers the city.

The report for each dataset records how many items were found, filtered, chosen and stored, plus any
errors. "No suitable scenes" is reported explicitly, never silently.

## What gets stored

* **Raster files.** Stored as Cloud-Optimized GeoTIFFs (tiled, DEFLATE, overviews) under
  `GEOHEAT_RASTER_STORAGE_URL`, at `<CITY>/<dataset>/<scene>/<asset>.tif`.
  * Each file keeps the **source projection and resolution**. Common-grid resampling happens in Stage 6.
  * Pixels outside the boundary are set to nodata.
  * Only the city window is read from the remote file, using HTTP range requests, so a full Landsat
    scene is never downloaded.
* **`satellite_observations` rows.** One row per product, idempotent by
  `(city, source_dataset, scene_id, product_type)`, so re-running updates rather than duplicates. Each row records:
  * the platform and sensor;
  * acquisition date(s) and scene cloud cover;
  * the footprint;
  * `band_information`: per asset, the file URL, role, scale/offset/unit, dtype, nodata, CRS,
    resolution, shape, **valid-pixel fraction inside the city** and the original (unsigned) source href;
  * `metadata`: the STAC item, the fraction of the city covered, ingestion time and dataset notes.
* **HTTP responses.** Cached under `GEOHEAT_HTTP_CACHE_DIR`. This is required by the Nominatim usage
  policy and makes re-runs fast. Delete the folder to force fresh downloads.

## Social indicator (Stage 7, optional, user-supplied)

UHVI component S needs an indicator of social sensitivity that **varies within the city**. No free global
grid does this; see [methodology.md § 5b](methodology.md). You therefore import one from a source you
trust:

| Example source | Coverage | Typical indicator |
|---|---|---|
| A national census grid, such as Germany's Zensus 2022 (100 m) | one country | share of residents aged 65+ |
| Eurostat GEOSTAT census grid (1 km) | EU / EFTA | share aged 65+ |
| City open-data portals (district statistics) | one city | share aged 65+, share living alone, income |

Check each source's licence and terms yourself before using it. Then import it:

```bash
python -m scripts.ingest --city DEU-DRESDEN --steps social --social-file districts.gpkg \
  --social-attribute share_65plus --social-name "Share aged 65+" --social-source "City of Dresden, 2023" \
  --social-year 2023 --social-license "dl-de/by-2-0"
```

Analysts can also upload the file in the API (`POST /api/cities/{id}/social-indicator`).

* **Accepted files:** GeoTIFF; GeoPackage, GeoJSON or Shapefile with polygons. Any CRS works.
* **The value must be a rate or share, not a count.**
* **Storage:** the indicator is clipped to the city and stored as a COG, with its name, source, year and
  licence recorded as provenance (`product_type = 'SOCIAL'`).

## Etiquette and limits

* **Nominatim:** at most 1 request per second, with an identifying User-Agent and caching. Every
  request is sent as `GeoHeat-Intelligence/<version> (contact: <GEOHEAT_CONTACT_EMAIL>)`. OSM requests
  are refused locally if no real contact is configured; placeholder `example.*` addresses are rejected.
  Don't run boundary lookups in bulk for thousands of cities.
* **Overpass:** queries are limited to the city's bounding box. On HTTP 429, wait a few minutes.
* **WorldPop:** files are read over HTTPS from `data.worldpop.org`. The 100 m product is 2020-based;
  newer WorldPop releases can be added as another alias.

## Scientific notes

* **Landsat ST_B10.** The thermal sensor's native resolution is 100 m; the product is delivered
  resampled to 30 m. Kelvin = DN × 0.00341802 + 149, and °C = K − 273.15. Overpass is around 10:30
  local time, so it measures daytime surface temperature only.
* **MODIS.** Gives day and night LST at 1 km resolution. Use it for night-time heat and time series,
  not for neighbourhood detail.
* **Clouds.** Scene-level `eo:cloud_cover` is only a filter. Per-pixel masking (QA_PIXEL bits for
  cloud, shadow and cirrus; Sentinel-2 SCL) is applied in Stage 6 (see [methodology.md](methodology.md)), and the valid fraction is reported
  with every statistic.
* **LST is not air temperature.** It measures how hot surfaces are: roofs, roads and ground.
