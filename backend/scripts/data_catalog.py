"""Catalogue of external datasets used by GeoHeat (seeded into ``data_sources``).

This is reference metadata about real datasets – not analysis results.
Licences summarised here should be re-checked against the provider's page
before any redistribution of derived products.
"""

DATA_SOURCES: list[dict] = [
    {
        "name": "natural_earth_admin0",
        "provider": "Natural Earth",
        "dataset_name": "Admin 0 – Countries, 1:50m",
        "license": "Public domain",
        "update_frequency": "Irregular (versioned releases)",
        "documentation_url": "https://www.naturalearthdata.com/downloads/50m-cultural-vectors/",
        "metadata": {"role": "country boundaries (display scale, not cadastral)", "scale": "1:50m"},
    },
    {
        "name": "natural_earth_populated_places",
        "provider": "Natural Earth",
        "dataset_name": "Populated Places (simple), 1:10m",
        "license": "Public domain",
        "update_frequency": "Irregular (versioned releases)",
        "documentation_url": "https://www.naturalearthdata.com/downloads/10m-cultural-vectors/",
        "metadata": {
            "role": "global city gazetteer (points + agglomeration population estimates)",
            "population_field": "pop_max",
            "caveat": "pop_max is an urban-agglomeration estimate, not an administrative census count",
        },
    },
    {
        "name": "landsat_c2_l2",
        "provider": "USGS / NASA",
        "dataset_name": "Landsat 8-9 Collection 2 Level-2 (Surface Temperature ST_B10, Surface Reflectance)",
        "license": "Public domain (USGS)",
        "update_frequency": "16-day revisit per satellite (8-day combined)",
        "documentation_url": "https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products",
        "metadata": {
            "role": "primary daytime LST (~10:30 local overpass)",
            "thermal_native_resolution_m": 100,
            "delivered_resolution_m": 30,
            "st_scale": 0.00341802,
            "st_offset": 149.0,
            "units_after_scaling": "Kelvin",
            "cloud_mask": "QA_PIXEL bit flags",
        },
    },
    {
        "name": "sentinel2_l2a",
        "provider": "European Space Agency / Copernicus",
        "dataset_name": "Sentinel-2 MSI Level-2A Surface Reflectance",
        "license": "Copernicus Sentinel data – free, full and open (Copernicus data policy)",
        "update_frequency": "~5-day revisit (2 satellites)",
        "documentation_url": "https://dataspace.copernicus.eu/explore-data/data-collections/sentinel-data/sentinel-2",
        "metadata": {
            "role": "NDVI from B08 (NIR) and B04 (red) at 10 m",
            "thermal_band": None,
            "note": "Sentinel-2 has no thermal band and cannot measure land surface temperature",
            "cloud_mask": "SCL scene classification layer",
        },
    },
    {
        "name": "modis_lst_daily",
        "provider": "NASA LP DAAC",
        "dataset_name": "MODIS Terra/Aqua Land Surface Temperature Daily (MOD11A1 / MYD11A1 v061)",
        "license": "No restrictions (NASA Earth science data policy)",
        "update_frequency": "Daily",
        "documentation_url": "https://lpdaac.usgs.gov/products/mod11a1v061/",
        "metadata": {
            "role": "day and night LST time series, seasonal climatology",
            "resolution_m": 1000,
            "lst_scale": 0.02,
            "units_after_scaling": "Kelvin",
            "overpasses_local_time": {"terra": ["10:30", "22:30"], "aqua": ["13:30", "01:30"]},
        },
    },
    {
        "name": "esa_worldcover",
        "provider": "European Space Agency",
        "dataset_name": "ESA WorldCover 10 m 2021 v200",
        "license": "CC BY 4.0",
        "update_frequency": "Static product (2020 v100, 2021 v200)",
        "documentation_url": "https://esa-worldcover.org/en",
        "metadata": {"role": "land cover: tree cover, grassland, built-up, water", "resolution_m": 10},
    },
    {
        "name": "ghsl_built_s",
        "provider": "European Commission Joint Research Centre",
        "dataset_name": "GHS-BUILT-S R2023A (built-up surface)",
        "license": "CC BY 4.0",
        "update_frequency": "Epochs 1975–2030 in 5-year steps",
        "documentation_url": "https://human-settlement.emergency.copernicus.eu/",
        "metadata": {"role": "built-up intensity (UHVI component B)", "resolution_m": 100},
    },
    {
        "name": "worldpop",
        "provider": "WorldPop, University of Southampton",
        "dataset_name": "WorldPop Global population counts (constrained / unconstrained)",
        "license": "CC BY 4.0",
        "update_frequency": "Annual estimates",
        "documentation_url": "https://www.worldpop.org/",
        "metadata": {"role": "gridded population (UHVI component P)", "resolution_m": 100},
    },
    {
        "name": "openstreetmap",
        "provider": "OpenStreetMap contributors",
        "dataset_name": "OpenStreetMap (via Overpass / Nominatim)",
        "license": "ODbL 1.0",
        "update_frequency": "Continuous",
        "documentation_url": "https://www.openstreetmap.org/copyright",
        "metadata": {
            "role": "administrative boundaries, parks and green spaces, buildings",
            "attribution": "© OpenStreetMap contributors",
        },
    },
]
