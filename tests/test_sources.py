from __future__ import annotations

import pytest

from ispra_idrogeo import (
    ITALY,
    LANDSLIDE_LAYERS,
    PROVINCES,
    REGION_NAMES,
    REGIONS,
    iffi_areas,
    mosaic,
    opendata,
    region_area,
    region_code,
    region_name,
    sensor_data,
)


def test_national_shapefile_url() -> None:
    d = opendata("frane_poly")
    assert d.url == ("https://idrogeo.isprambiente.it/opendata/frane/frane_poly_ispra_opendata.zip")
    assert d.filename == "frane_poly_ispra_opendata.zip"
    assert d.stem == "frane_poly_ispra_opendata"


def test_regional_geojson_and_events() -> None:
    d = opendata("frane_piff", "puglia", "geojson")
    assert d.url.endswith("/opendata/frane/frane_piff_puglia_opendata.json.zip")
    assert d.stem == "frane_piff_puglia_opendata"
    assert opendata("eventi").url.endswith("/opendata/eventi/eventi_ispra_opendata.zip")
    assert "/opendata/segnalazioni/" in opendata("segnalazioni", "bolzano").url


def test_unknown_layer_or_area() -> None:
    with pytest.raises(ValueError, match="unknown layer"):
        opendata("iffi")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unknown area"):
        opendata("frane_piff", "trentino-alto-adige")


def test_mosaics_and_sensor_data() -> None:
    d = mosaic("pai_frane")
    assert d.url.endswith(
        "/opendata/wms/Mosaicatura_ISPRA_2020_2021_aree_pericolosita_frana_PAI.zip"
    )
    assert d.stem == "Mosaicatura_ISPRA_2020_2021_aree_pericolosita_frana_PAI"
    with pytest.raises(ValueError, match="unknown mosaic"):
        mosaic("valanghe")  # type: ignore[arg-type]
    s = sensor_data()
    assert s.url.endswith("/opendata/monitoraggio/idrogeo_sensor_data.csv.bz2")
    assert s.stem == "idrogeo_sensor_data"


def test_areas() -> None:
    assert region_area(16) == "puglia"
    with pytest.raises(KeyError):
        region_area(4)  # Trentino-Alto Adige publishes per province
    assert {"bolzano", "trento"} <= set(PROVINCES.values())
    assert len(REGIONS) == 19
    assert ITALY == "ispra"
    assert len(LANDSLIDE_LAYERS) == 5


def test_stem_of_a_plain_file() -> None:
    from ispra_idrogeo import Dataset

    assert Dataset(url="u", filename="readme.txt").stem == "readme.txt"


def test_region_names_both_ways() -> None:
    assert len(REGION_NAMES) == 20
    assert region_name(2) == "Valle d'Aosta"
    assert region_name(4) == "Trentino-Alto Adige"  # no file of its own, but a name
    for code, name in REGION_NAMES.items():
        assert region_code(name) == code
    # the file names work too, and so does any case or separator
    for code, area in REGIONS.items():
        assert region_code(area) == code
    assert region_code("VALLE D AOSTA") == 2
    assert region_code(" friuli venezia giulia ") == 6
    with pytest.raises(KeyError, match="Atlantide"):
        region_code("Atlantide")
    with pytest.raises(KeyError):
        region_name(21)


def test_iffi_areas_of_regions() -> None:
    # the answers of Limen's aree_iffi (limen.integrations.idrogeo.geodati)
    assert iffi_areas([1]) == ("piemonte",)
    assert iffi_areas([4]) == ("bolzano", "trento")  # no regional file: its two provinces
    assert iffi_areas([3, 4, 20]) == ("lombardia", "bolzano", "trento", "sardegna")
    assert iffi_areas([99, 16]) == ("puglia",)  # an unknown code gives nothing
    assert iffi_areas([]) == ()
    assert iffi_areas(iter(REGIONS)) == tuple(REGIONS.values())
