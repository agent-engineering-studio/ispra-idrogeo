"""ISPRA IdroGEO: IFFI landslide inventory, hazard mosaics and events.

Pure URL builders (:mod:`~ispra_idrogeo.sources`), API requests and parsers
(:mod:`~ispra_idrogeo.api`), a persistent download folder with conditional
GETs (:mod:`~ispra_idrogeo.cache`), an async client over them, and
:func:`~ispra_idrogeo.offline.init` to download everything needed offline.
"""

from importlib.metadata import version

from ispra_idrogeo.api import (
    API_URL,
    CODE_FIELDS,
    LOOKUPS,
    Level,
    Lookup,
    Summary,
    level_codes,
    lookup_params,
    parse,
    parse_list,
    search_params,
    since_filter,
    summary_path,
    within,
)
from ispra_idrogeo.cache import (
    ENV_DATA_DIR,
    ENV_DATA_ROOT,
    Validators,
    default_directory,
    extract,
    read_json,
    read_validators,
    write_json,
    write_validators,
)
from ispra_idrogeo.client import LANDSLIDE_FIELDS, Download, FileState, IdroGEO
from ispra_idrogeo.codes import CODE_DICTIONARIES, Language, decode, parse_labels
from ispra_idrogeo.errors import IdrogeoError
from ispra_idrogeo.filters import event_filter, landslide_filter, site_filter
from ispra_idrogeo.offline import InitResult, init, init_with
from ispra_idrogeo.sources import (
    BASE_URL,
    EVENT_LAYERS,
    ITALY,
    LANDSLIDE_LAYERS,
    MOSAICS,
    PROVINCES,
    REGION_NAMES,
    REGIONS,
    Dataset,
    EventLayer,
    Format,
    LandslideLayer,
    Layer,
    Mosaic,
    iffi_areas,
    mosaic,
    opendata,
    region_area,
    region_code,
    region_name,
    sensor_data,
)
from ispra_idrogeo.wms import WMS_URL, PointHazard, distance_m

__version__ = version("ispra-idrogeo")

__all__ = [
    "API_URL",
    "BASE_URL",
    "CODE_DICTIONARIES",
    "CODE_FIELDS",
    "ENV_DATA_DIR",
    "ENV_DATA_ROOT",
    "EVENT_LAYERS",
    "ITALY",
    "LANDSLIDE_FIELDS",
    "LANDSLIDE_LAYERS",
    "LOOKUPS",
    "MOSAICS",
    "PROVINCES",
    "REGIONS",
    "REGION_NAMES",
    "WMS_URL",
    "Dataset",
    "Download",
    "EventLayer",
    "FileState",
    "Format",
    "IdroGEO",
    "IdrogeoError",
    "InitResult",
    "LandslideLayer",
    "Language",
    "Layer",
    "Level",
    "Lookup",
    "Mosaic",
    "PointHazard",
    "Summary",
    "Validators",
    "__version__",
    "decode",
    "default_directory",
    "distance_m",
    "event_filter",
    "extract",
    "iffi_areas",
    "init",
    "init_with",
    "landslide_filter",
    "level_codes",
    "lookup_params",
    "mosaic",
    "opendata",
    "parse",
    "parse_labels",
    "parse_list",
    "read_json",
    "read_validators",
    "region_area",
    "region_code",
    "region_name",
    "search_params",
    "sensor_data",
    "since_filter",
    "site_filter",
    "summary_path",
    "within",
    "write_json",
    "write_validators",
]
