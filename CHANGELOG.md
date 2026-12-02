# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `ispra_idrogeo.calibration`: `calibration_set` gives the dated landslides
  to fit a rainfall threshold or run a backtest on, with their trigger, in
  three groups: `landslides` (the triggers asked for, rain by default),
  `unknown` (no trigger stated, every event: kept apart, never dropped) and
  `excluded` (another stated trigger). Dated to the day or the hour by
  default, twins counted once, each with the precision of its date and
  point, source and region; `by_region` counts the groups per region and
  `too_few` lists the regions under `min_per_region`; `criteria` is the
  selection as asked. `build_calibration_set` does the same on data already
  read. ([#50](https://github.com/agent-engineering-studio/ispra-idrogeo/issues/50))
- `Reliability.common()`: an area on the reliability scale the Limen
  libraries share (`limen_common.Reliability`). Always *not measured*, with
  the notes and what is not measured as reasons: the area report has no 0-1
  score, and none is invented.

### Changed

- The retry policy, the data folder and the reliability scale come from
  [limen-common](https://github.com/agent-engineering-studio/limen-common),
  shared by every Limen library; `limen-common[http]` is a new dependency.
  ([#51](https://github.com/agent-engineering-studio/ispra-idrogeo/issues/51))
  - **Retry**: the same statuses (429, 500, 502, 503, 504) and the same
    doubling from `backoff_s`, but a `Retry-After` header in seconds is now
    honoured, and no wait is longer than 30 s.
  - **Data folder**: `ISPRA_IDROGEO_DATA_DIR`, the name every Limen library
    uses, is read first. `IDROGEO_DATA_DIR` is still read after it and will
    go in a future minor release. With neither variable nor `DATA_ROOT`, the
    folder stays `~/.cache/ispra-idrogeo` (limen-common would say `./data`).
- The Mappa dei dati has a simpler page. One blue bar with the search and
  the link to the bulletin, the "not an alert" note under it. The panel
  answers first: two cards with the predisposition class, a five-step scale
  and a plain sentence, then residents, buildings and cultural heritage
  exposed with a landslide/flood switch. The four tabs become four questions
  that open in place and are remembered. The legend is always on the map,
  one checkbox per layer, and a bar shows the layers loading. On a phone the
  map fills the screen and the panel slides up from the bottom. A search
  with no match says so. The API is unchanged.

## [0.17.0] - 2026-11-29

### Removed

- The MCP server `idrogeo-mcp` (`ispra_idrogeo.mcp_server`), its `mcp`
  extra, its container service, `make up` / `make health` / `make shell`,
  and the agent eval built on it (`evals/`, the `evals` group, `make eval`).
  The library handles data only; a tool server lives elsewhere and calls the
  functions below. **Breaking**: `pip install "ispra-idrogeo[mcp]"` and the
  `idrogeo-mcp` command are gone.

### Added

- `ispra_idrogeo.facts`: every tool of the removed server as a typed public
  function, each answer with `source` and `retrieved_at`: `find_area`,
  `area_risk`, `area_landslides`, `landslide_record`, `search_landslides`,
  `search_events`, `monitoring_sites`, `webcams`, `code_list`, `hazard_at`,
  `landslides_near`, `rank_areas`, `compare_areas`, `warehouse_schema`,
  `warehouse_sql`, `data_freshness`, `data_reliability`, `check_answer`,
  `download_dataset`, `dataset_catalogue`, `area_profile_prompt`,
  `recent_events_prompt`, and `fold` (names without accents). Bad arguments
  raise `ValueError`, IdroGEO's refusals `IdrogeoError`.
- `ANSWER_RULES`: the server's instructions, for whoever builds an assistant
  or a tool server on these functions; `INDICATOR_GUIDE`, what the indicator
  keys mean; `DEFAULT_INDICATORS`. All exported from `ispra_idrogeo`.

### Changed

- The `app` container image runs `idrogeo` (the command line); the `cli`
  service builds it. `starlette` is now in the `dev` group (it came with
  `mcp`), for the tests of the page.

### Fixed

- *Mappa dei dati*: the dated landslides no longer hold the page when IdroGEO
  is slow. One reading of all of Italy, shared by every request and kept for
  an hour; a request waits at most 20 seconds, then hears "non ancora
  disponibile" (503) while the reading goes on. Before, each region read the
  whole inventory again, after asking IdroGEO for the municipality's panel,
  with no limit: on 28 November 2026 a request waited more than 280 seconds.
- *Mappa dei dati*: when loading the IFFI inventory and the hazard map fails
  (IdroGEO dropped the connection), the page tries again after 30 seconds,
  then longer, then every 10 minutes, instead of staying without its layers
  until restarted. The page shows the next try.

## [0.16.0] - 2026-11-28

### Added

- `ispra_idrogeo.triggers`: what IFFI says set a dated landslide off.
  `triggers(idrogeo)` reads the causes of every dated record in one request
  and gives a `Trigger` per IFFI id: a `label` (`rain`, `earthquake`,
  `works`, `other`, `unknown`), `rain_only`, the triggering `codes` and
  `origin` (`"coded"`: no model). `trigger_of(causes)` reads one list,
  `triggering(causes)` the codes marked as triggering, `summary` counts by
  label. On 28 November 2026, 43% of the IFFI landslides dated to the day
  mark a triggering cause, rain in four out of five; the events have none.
- Known traps: `innescante` is a boolean in some records and the text
  `"true"` / `"false"` in others; code `65` is not in the code list.

### Fixed

- *Mappa dei dati*: when IdroGEO does not answer (a timeout, a dropped
  connection) the page's API says 502 with "IdroGEO non risponde", not 500.

## [0.15.0] - 2026-11-28

### Added

- `ispra_idrogeo.dated.instant_utc(landslide)`: the instant a dated landslide
  stands for, in UTC, by the convention of every library of the family. A
  time is read as Europe/Rome; with no time, the end of its day in Rome (an
  interval: the end of its last day). Takes a `DatedLandslide` or its plain
  record. `RECORD_KEYS` does not change.
- `ispra_idrogeo.dated.twin_records(records)`: the rule of `twins` on plain
  records of any catalogue: two records of different sources, dated to the
  day, at most one day and 1 km apart.
- `ispra_idrogeo.dated.as_record(landslide)` and `DatedLandslide.as_record()`:
  a dated landslide as an event of the schema `opendata-record/v2`, the
  shape shared by the libraries of the family (source and licence, the time
  and how wide it is, the place and how wide it is, the codes as named
  values). The tests validate it against a copy of the schema.
- `make init` (download what Limen uses), `make demo` (the *Mappa dei dati*
  in a container) and `make docker` (build the images).

### Changed

- Jupyter of `make notebooks` answers on port 8882, not 8888, so it does not
  clash with the other libraries. `IDROGEO_JUPYTER_PORT` still changes it.

## [0.14.0] - 2026-11-28

### Added

- `REGION_NAMES`, `region_name(cod_reg)` and `region_code(name)`: the twenty
  regions by ISTAT code, both ways. `region_code` ignores case, spaces,
  hyphens and apostrophes, so the file names of `REGIONS` work too.
- `ispra_idrogeo.dated.RECORD_KEYS`: the keys of `DatedLandslide.as_dict()`,
  now documented as the contract for code that must not know this library's
  classes (a plain record: lon, lat, the day or interval, the precision of
  the date and of the point). The module is in the API reference.
- `iffi_areas(cod_reg)`: the areas with IFFI files of their own for some
  ISTAT region codes; Trentino-Alto Adige (4) gives Bolzano and Trento.
- `ispra_idrogeo.exposure`: `from_indicators(data)` reads the indicators of
  a municipality into a typed `Exposure` (residents, residents in landslide
  hazard P3+P4 and in flood scenario P2, buildings, businesses). Parsing
  only.
- `Reliability.thin` (also in `as_dict()`), `Reliability.judged` and
  `Reliability.reading("it" | "en")`: whether the inventory is thin for the
  hazard mapped, the figures that say so (a municipality is judged by its
  province), and one sentence to put next to an IFFI figure.
  `reliability.NOT_MEASURED_IT` is `NOT_MEASURED` in Italian; it moved from
  `report`, where it still answers. The sentences are the ones Limen wrote
  until now, but for one landslide the English says "1 landslide", not
  "1 landslides".

### Changed

- `NOT_MEASURED` and `NOT_MEASURED_IT`: whether an event and an IFFI record
  are the same landslide is still not measured, and the item now says that
  `twins` is only a rule (at most one day and 1 km apart), not a check.
- A test that no module imports `dpc_radar`, `rainfall_thresholds`,
  `egms_client` or Limen: the library stands alone.

## [0.13.0] - 2026-11-28

### Added

- `twins(found)` (`ispra_idrogeo.dated`): the pairs (IFFI record, event) that
  are probably the same landslide, by a rule: both dated to the day, at most
  one day and 1 km apart, each in one pair at most. 120 pairs on 28 November
  2026. `dated_landslides(..., drop_twins=True)` and `idrogeo dated
  --drop-twins` leave out the IFFI record of each pair; `distance_m` is the
  distance the rule uses.
- `Warehouse.records_near(event)`: the IFFI records within the accuracy an
  event states (at least 100 m).
- `reliability`: `hazard_land_km2`, `landslides_per_hazard_km2`,
  `italy_per_hazard_km2` and `vs_italy`: the IFFI landslides per km² of land
  in landslide hazard P3+P4, and that as a share of Italy's. Under `THIN`
  (0.2) a note says that a low density may mean little surveyed. A
  municipality is judged by its province (`province_per_hazard_km2`,
  `province_vs_italy`). The *Mappa dei dati* and `idrogeo report` show the
  note in Italian. The table shipped with the package was rebuilt on 28
  November 2026 with the new column.

### Changed

- *Mappa dei dati*: the map fills the window and the panel beside it keeps
  the two predisposition classes in view, with the rest in four tabs
  (Esposti, Frane, Dati, Assistenti AI). The exposure figures are one table,
  landslide and flood side by side; the legend is in the layer control; the
  panel closes to leave the whole width to the map. "Non è un'allerta" stays
  on screen in every state. The new tab says how to ask the same data to an
  AI agent through `idrogeo-mcp`; the page still calls no model. The `iframe`
  example is now 700 px high.

## [0.12.0] - 2026-11-25

### Added

- `init()` (`ispra_idrogeo.offline`) and `idrogeo init`: the national data
  needed to work offline, in one call: by default what Limen uses, the IFFI
  inventory area by area (5 layers × 21 areas), the PAI landslide mosaic
  2020-2021, the flood mosaic, the ISTAT boundaries 2023 and CORINE Land
  Cover 2018. Every file goes through `IdroGEO.download` (an unchanged one
  costs a 304; ISTAT and CORINE are not asked for again once on disk), a
  file that fails is listed in `InitResult.failed` without stopping the
  others, and a client and `retries=0` can be passed to run it inside your
  own retry policy. `init_with(idrogeo, …)` takes a client you already have.
- `DATA_ROOT`: when set, the download folder is `$DATA_ROOT/ispra-idrogeo`,
  the root shared with Limen and the other libraries
  (`ENV_DATA_ROOT`).

### Changed

- `IDROGEO_DATA_DIR` still wins when set, for compatibility, but is no longer
  the documented way: set `DATA_ROOT`.
- The containers keep the data in `$DATA_ROOT/ispra-idrogeo` on the host
  (`./data/ispra-idrogeo` when `DATA_ROOT` is unset), mounted at
  `/data/ispra-idrogeo`, instead of the named volume `<NAME>-data`; the images
  set `DATA_ROOT=/data`. `make clean` no longer deletes the data. Data
  downloaded before is still in the old volume: copy it over, or let
  `idrogeo init` download it again.

## [0.11.0] - 2026-11-23

### Added

- `check_claims(text, facts)`: the numbers of an answer said of a known
  indicator (residents, people or land in flood or landslide hazard,
  buildings, all landslides) that do not match it. It catches a real number
  said of the wrong thing ("Bari ha 4.038 residenti"), which `check_text`
  cannot see. Each number is read with its own words, from the number before
  to the number after; with several places in the facts, a number that
  matches any of them passes.
- `check_answer` (MCP) also returns `misquoted`; `ok` is false when either
  list has a number. The server instructions and the tool now say to call it
  before every answer with a number, even one.
- `benchmarks/faithful.py`: 18 hand-labeled answers in six classes
  (faithful, approximate, question, rounded, invented, swapped), scored
  offline with no model. `check_text` alone catches 0/6 swaps;
  with `check_claims`, 5/6, and no false alarm on the 8 good answers. It
  runs in CI (`--check`) and in `make benchmark`.
- Evals: `checked_answer` per case (whether `check_answer` was called before
  `submit_answer`) and "checks its answer: x/y" in the report.
- Typed outputs: every MCP tool publishes an output schema
  (`ispra_idrogeo.outputs`: `Grounded`, `Results`, `HazardAt`,
  `Reliability`, `Checked`, …). The keys named there are stable; the API's
  own fields still come along.
- `idrogeo report <comune>` (`ispra_idrogeo.report`): a page in Italian on
  one municipality from a template, no model: residents, land and buildings
  in hazard, predisposition classes, IFFI landslides, how far to trust them,
  what nobody measured, the sources. Every number is checked before the text
  is returned. `--summary` adds a short summary by a model (extra `ai`,
  `ANTHROPIC_API_KEY`, paid), checked too: a summary with a number the
  figures do not back is refused and nothing is written.
- `idrogeo digest` (`ispra_idrogeo.digest`): the files, records and events
  changed since the last digest, by region, in a few lines or as JSON. It
  keeps its own state, apart from `watch` and `freshness`.
- `idrogeo check` also returns `misquoted`.

### Changed

- The Italian texts of the *Mappa dei dati* (notes, what is not measured,
  the predisposition rule) now live in `ispra_idrogeo.report`, so the page
  and the report say the same.

## [0.10.1] - 2026-11-23

### Added

- A screenshot of the *Mappa dei dati* on Sarno (`docs/images/mappa-sarno.jpg`)
  in the README and in `publiccode.yml`.
- README in plainer words: what the library does in six lines, "In one
  picture", three schemes (where the data comes from, the libraries and
  Limen, how the map page works) and two new charts generated from the data
  (`dates.svg`: landslides dated to the day by region; `classes.svg`: the
  7,899 towns by predisposition step); the sizes chart lists the 2024 mosaic;
  updated figures. The site's home and roadmap (0.10.0) follow.
- `make start` builds every image and starts the MCP server, the map and
  Jupyter in one command, printing their addresses; `make stop` stops them.

### Changed

- README (traps), the `MOSAICS` comment and the 0.9.0 entry of this file say
  to name the mosaics one by one: since 0.9.0 `MOSAICS` holds
  `pai_frane_2024` too, and a loop over it downloads 790 MB more.

### Fixed

- The map: where an IFFI point and a dated landslide fall on the same spot
  (the Casamicciola event of 26 November 2022), the IFFI point took the
  click; the dated landslides now have their own pane above the IFFI points.
- The map: the PAI polygons covered the landslide points, so a click on a
  dated landslide opened the polygon underneath; the points now have a pane
  of their own above the polygons. The flood citation in "Fonti e licenze"
  is in Italian, like the rest of the page, and so are the precision labels
  of a dated landslide (ora, giorno, intervallo).
- The map's files are served with `Cache-Control: no-cache`: after an update
  a browser revalidates them and shows the new page at once, instead of a
  cached old one.

## [0.10.0] - 2026-11-22

### Added

- `app/`: the **Mappa dei dati su frane e pericolo** for public bodies (#22),
  a page in Italian with Bootstrap Italia and Leaflet served without CDN and
  a small Starlette API over the library. For one municipality: the PAI 2024
  landslide hazard polygons and the IFFI points from a local warehouse
  loaded at start, flood hazard and the boundary from IdroGEO's WMS, the
  dated landslides with their precision, a predisposition class (no rain,
  not an alert), exposure, landslides by type, how far to trust the data,
  the live state of the contract with IdroGEO, sources, licences and CSV or
  GeoJSON downloads. `make app`, `make app-up` (container `<NAME>-app`, port
  3002), `docs/riuso.md` and `publiccode.yml`, validated in CI.
- `ispra_idrogeo.predisposition`: the landslide and flood predisposition
  classes of an area from `summary("pir", …)`, five fixed steps on the
  official share of land in hazard (P3+P4 of the 2024 mosaic; flood
  scenario P2), with the counts of the 7,899 municipalities.

### Fixed

- Two `Warehouse(read_only=True)` on the same file in one process (two MCP
  calls at once, two requests of the page) failed: the second tried to set
  up and lock the configuration the first had already locked.
- `make help` printed "Makefile" instead of the command names when a `.env`
  file was there.

### Added

- `IdroGEO.head(dataset)` and `FileState`: a file's date, ETag and size
  without downloading it. `ispra_idrogeo.freshness`: `freshness()` asks
  about every published file (IFFI layers, events, reports, mosaics) and,
  with a saved `state`, says which changed since last time; `summary()`.
  `idrogeo freshness`, MCP tool `data_freshness`.
- `skills/ispra-idrogeo/SKILL.md`, an agent skill for coding assistants, and
  `tools/build_llms.py`, which publishes `llms-full.txt` (the whole README)
  and the skill on the site after the build.

### Changed

- The live contract tests run every day, not every Monday: #9 went unseen
  for a week.

### Added

- `benchmarks/`: known cases with known answers (Sarno P4, Venice P3, the
  plain of Foggia, Casamicciola 26/11/2022, Melito di Porto Salvo
  10/10/2026, Trivento, the #9 contract, the reliability map), 8 cases and
  14 checks. IdroGEO's real answers are recorded once
  (`python -m benchmarks.record`, 260 kB in `benchmarks/cassettes/`) and
  replayed offline by `python -m benchmarks.run --check`, which CI runs and
  which fails on any change against `benchmarks/results.json`. A constant
  method shows each check can fail. `make benchmark`, `make
  benchmark-record`.

## [0.9.0] - 2026-11-22

> **Note (added after the release):** `MOSAICS` gained `pai_frane_2024`. Code
> that loops over every entry of `MOSAICS` now downloads 790 MB more at each
> sync; name the mosaics you need instead (`mosaic("pai_frane")`,
> `mosaic("idraulica")`). Limen did so in limen#673.

### Added

- `mosaic("pai_frane_2024")`: the PAI landslide hazard mosaic v. 5.0 (2024),
  0.79 GB, a File Geodatabase, **CC BY 4.0** (its licence PDF). The
  warehouse loads it (`idrogeo sync pai_frane_2024`; File Geodatabases are
  read like shapefiles, the geometry found by type) and `hazard_at` prefers
  it to the 2020-2021 mosaic, naming the one used in `landslide_mosaic`.
  `warehouse.SOURCES` has its citation. Checked on the real file: 1,060,084
  polygons in 132 s, areas within 0.1% of the API's `ar_fr_*` per class. This
  explains the trap of the "10–20% more" areas: the API uses the 2024 mosaic.
- `ispra_idrogeo.dated`: `dated_landslides()` gathers the dated landslides
  of IFFI (API, one request) and of the events file, each with `start`/`end`,
  `time`, `precision` (hour, day, interval), `interval_days`, `position_m`
  (the stated accuracy of the point), `lon`/`lat` and its citation; filters
  by dates, region, `max_interval_days` and `max_position_m`; `summary()`
  counts them. `parse_period` reads partial dates (`"1979"`, `"1983-07"`) as
  intervals and leaves impossible ones out; `utm32n_to_lonlat` converts the
  events' EPSG:32632 points (Krüger series, under a millimetre from PROJ
  across Italy). `idrogeo dated` from the shell. Measured on 22 November
  2026: 28,076 of 721,457 IFFI records have a date (10,822 to the day), and
  every IFFI record says its position is "esatta"; README, traps, live test.

- `ispra_idrogeo.reliability`: how far IFFI and the events can be trusted in
  each region, province and municipality, from a table shipped with the
  package (`data/reliability.json`, 354 kB, built by
  `tools/build_reliability.py` from the live service): landslides and
  density, share dated and dated to the day, landslides dated since 2018
  (IFFI and events, points known to 1 km), share of records edited since
  2021, notes in plain words and what is not measured. `idrogeo
  reliability`, MCP tool `data_reliability`. Checked: per-region counts equal
  the API's, dated totals equal `dated_landslides`.

### Changed

- `.claude/hillclimb/` (eval results) is ignored by git.

### Fixed

- `dated_landslides` missed the IFFI records that have only
  `data_incerta_max` (1,475): the server filter now asks for any of the three
  date fields. IFFI records with a date: 28,076, not 26,601.

## [0.8.0] - 2026-11-22

### Added

- `ispra_idrogeo.grounding`: `check_text(text, facts, question)` lists the
  numbers and dates of a text that match no figure of the facts (rounded as
  written, Italian and English formats, scale words, dates); `SOURCES` and
  `grounded()` give each kind of data its citation and licence. `idrogeo
  check facts.json` and the MCP tool `check_answer` do the same.
- README "AI: where it helps": what is ready (`idrogeo-mcp`, `llms.txt`,
  `evals/`), who it helps and how, where AI must not be used, how to use an
  Anthropic key from `.env` with `make eval`, and what comes next. The
  Makefile exports `ANTHROPIC_API_KEY` from `.env`; only `make eval` uses it.
- `evals/`: an eval of Claude as an agent on `idrogeo-mcp`. 31 questions in
  Italian and English with their ground truth computed live, programmatic
  grading, a runner that starts the real server over stdio and resumes, and a
  `report.md`. `make eval` runs it (API key from `--api-key` or
  `ANTHROPIC_API_KEY`); `make check` tests the grader and runner offline.

### Changed

- Every `idrogeo-mcp` answer carries `source` (citation and licence: IFFI and
  events CC BY-SA 4.0, risk indicators CC BY 4.0) and `retrieved_at` (UTC).
  **Breaking for code that parses the MCP JSON:** tools that answered a list
  now answer `{"results": [...], "count": n, "source": ..., "retrieved_at":
  ...}`. The instructions ask the agent to take
  every number from a tool, cite the source, never read null as zero, say
  nothing is an alert, and call `check_answer` on its draft.

## [0.7.1] - 2026-11-22

### Added

- `examples/00-test-the-library.ipynb`: every feature once against the live
  service, 23 checks, a table of results; `make test-notebooks` runs it and
  fails when a check fails. Dependency group `notebooks`.
- Containers: `Dockerfile` (targets `app` and `notebooks`), `compose.yaml`,
  `.env.example`. `make up` starts `idrogeo-mcp` on port 8767, `make
  notebooks` Jupyter on 8888, `make cli ARGS=…` runs a command, `make
  docker-test-notebooks` the test notebook. Every container, image, volume
  and network starts with `NAME` (default `ispra-idrogeo`), so copies never
  clash. `make help` lists every command.
- README: a "Jump to what you need" table of every example, "Run it in
  containers", how precise the dates of the events are, and the licence of
  each dataset.

### Fixed

- The IFFI inventory and its events are **CC BY-SA 4.0**, not CC BY 4.0: the
  licence PDFs linked from IdroGEO's open-data page say so, region by region.
  `warehouse.SOURCES["iffi"]`, the MCP instructions, prompts and the
  `idrogeo://datasets` resource now say it; only the risk indicators are
  CC BY 4.0.

- Landslide searches (`search_landslides`, `iter_landslides`, the MCP tool
  `search_landslides` and `idrogeo landslides` without `--select`) answered
  HTTP 400 since November 2026: IdroGEO's default fields embed `regioni_2022`,
  a relation it removed. The library now always names the fields, by default
  `LANDSLIDE_FIELDS`, which adds the dates and the position accuracy (#9).

### Changed

- The documentation site is built with Zensical (`zensical.toml`) instead of
  MkDocs Material; same pages, theme and API reference.

## [0.7.0] - 2026-11-04

### Added

- Extra `[warehouse]` (DuckDB) and `ispra_idrogeo.warehouse.Warehouse`: the
  layers in one local DuckDB file, R-tree indexed, all in EPSG:32632, for
  work offline, many places at once and SQL of your own. `sync()` loads only
  the layers whose download changed, in one transaction; `query()` runs one
  read-only SELECT (geometries as WKT), with file and network access shut
  off when the warehouse is opened read-only; `hazard_at()`,
  `landslides_near()` and `landslides_in()` answer the client's questions
  offline. The flood mosaic is reprojected from EPSG:3035; IFFI text is read
  as the ISO-8859-1 its `.cst` file says.
- `idrogeo sync` and `idrogeo sql`; MCP tools `warehouse_schema` and
  `warehouse_sql`.
- MCP tools `rank_areas` (top or bottom areas by any indicator, inside a
  region or province, summaries kept on disk 30 days) and `compare_areas`
  (up to 20 areas side by side); both carry the source and licence.
- MCP resources `idrogeo://indicators` (what the indicator keys mean),
  `idrogeo://datasets` and `idrogeo://codes/{name}`; prompts `area_profile`
  and `recent_events`.
- `summaries()` and `municipalities()` take `region` and `province`, and
  `idrogeo municipalities` `--region` and `--province`, to ask only for the
  areas inside them; `within(items, region=, province=)` filters a list.
- Documentation site on GitHub Pages (MkDocs Material, API reference from the
  docstrings), built and deployed by the `docs` workflow; `make docs` and
  `make docs-serve`. Pages reuse the README sections, so there is one source.
- A Roadmap & AI page: improvements and AI features, prioritised.
- `llms.txt` on the site, for AI coding assistants.
- `tests/live/`: 51 contract tests against the live IdroGEO service (every
  layer and area published, the `304`, the fields the library reads, the
  traps of the README still being traps), excluded from `make check`;
  `make live` runs them. The `live` workflow runs them every Monday and opens
  (or updates) an issue labelled `live-contract` when one fails.

### Changed

- README: the two hazard mosaics are CC BY-SA 4.0 (their licence PDF), not
  CC BY 4.0; the flood mosaic is in EPSG:3035; the API's landslide hazard
  areas do not add up like the downloadable mosaic.
- `find_area` matches names without accents and apostrophes (`forli` finds
  Forlì) and answers an unknown name with "did you mean" suggestions instead
  of an empty list.

## [0.6.0] - 2026-11-03

### Added

- `IdroGEO.hazard_at(lat, lon)`: the PAI landslide hazard class, the flood
  scenarios, the municipality and the slope of a point, in one request to
  IdroGEO's public WMS (`GetFeatureInfo`); `lithology=True` adds the rock
  type (slower). `idrogeo hazard`, and the MCP tool `hazard_at`.
- `IdroGEO.landslides_near(lat, lon, radius_m)`: the IFFI landslides around a
  point, nearest first, with the distance to their real outline.
  `idrogeo near`, and the MCP tool `landslides_near`.
- `IdroGEO.iter_landslides_in(region=, province=, municipality=)`: every
  IFFI landslide of an area, checked on each record's own area fields since
  the search has no reliable area filter; exact counts (Campania 55,254).
  `idrogeo landslides --region/--province/--municipality`, and area
  arguments on the MCP tool `search_landslides`.
- `idrogeo watch`: prints the landslides, events and monitoring sites that
  change, once per change, resuming from `<dir>/watch.json`; `--once` for
  cron. `ispra_idrogeo.watch` (`changes`, `Mark`, `load_marks`,
  `save_marks`) is the engine.
- `progress=callback(done, total)` on `download` and `fetch`, and a progress
  bar in `idrogeo fetch` (on stderr, when it is a terminal).
- `idrogeo-mcp --transport streamable-http --host --port`: the MCP server
  over HTTP at `/mcp`, with `GET /health`; every option also reads
  `IDROGEO_MCP_TRANSPORT`, `IDROGEO_MCP_HOST`, `IDROGEO_MCP_PORT` and
  `IDROGEO_MCP_ALLOWED_HOSTS` (DNS rebinding protection). stdio stays the
  default.
- `ispra_idrogeo.wms`: the pure request builders and parsers behind them,
  and `distance_m` from a point to any GeoJSON geometry.

- `examples/`: three notebooks run on the live service (a town and its
  landslides, Italy in numbers, what changed).

### Fixed

- README: IdroGEO's GeoServer is public over WMS; only the WFS asks for a
  login.

## [0.5.0] - 2026-11-03

### Added

- `IdroGEO.labels(name, lang)` and `IdroGEO.code_labels(fields, lang)`: the
  API's code lists as `{code: label}`, in Italian, English, French or German.
- `decode(record, labels)`: a copy of a record (API, site or shapefile row)
  with `<field>_label` next to each coded field; `CODE_DICTIONARIES` says
  which code list decodes which field.
- Extra `[geo]` (geopandas, pyarrow) and `ispra_idrogeo.geo`: `read` opens a
  downloaded file or folder as a GeoDataFrame, `frame` turns API rows into
  one in their own CRS (EPSG:4326 points, EPSG:32632 landslides, EPSG:3857
  webcams), `add_labels` adds `<column>_label` columns; `.to_parquet` writes
  GeoParquet.
- `landslide_filter`, `event_filter`, `site_filter`: search filters by
  movement, activity, district, area (ISTAT codes) and dates, in the syntax
  each search wants.
- Extra `[mcp]` and the `idrogeo-mcp` server (MCP SDK 2.x, stdio): 10
  tools for AI agents (`find_area`, `area_risk`, `area_landslides`,
  `landslide`, `search_landslides`, `search_events`, `monitoring_sites`,
  `webcams`, `code_list`, `download_dataset`), codes decoded, answers capped
  at `limit` rows.
- `IdroGEO.lookup(kind, text, limit)` and `idrogeo lookup`: text search in
  the reference lists (geological units, aerial survey flights,
  bibliography, institutions, professional bodies, funding sources).
- The `idrogeo` command: `fetch`, `summary`, `municipalities`, `landslides`,
  `events`, `sites`, `webcams`, `landslide`, `labels`, `dictionaries`,
  `lookup`;
  downloads print their path, the rest prints JSON Lines.

### Fixed

- README: the code lists come in four languages, not five.

## [0.4.0] - 2026-11-03

### Added

- `modified_since` on `iter_landslides`, `iter_events` and `sites`: only the
  records changed since a time-zone-aware datetime, for incremental updates
  of a local copy (`select=["*"]` brings the geometry).
- `since_filter(filters, since)`: the pure filter behind it.

## [0.3.0] - 2026-11-03

### Added

- `IdroGEO.landslide(id_frana)`: the full record of a validated IFFI
  landslide; `IdrogeoError` for an unknown id (IdroGEO answers 401).
- `IdroGEO.iter_landslides` / `IdroGEO.iter_events`: async iterators over
  every matching record, page after page, in a stable order.
- `IdroGEO.sites`, `site(uid)`, `stations(uid)`: the 1,063 landslide
  monitoring sites, one site, and its stations with instruments and sensors.
- `IdroGEO.webcams`: the webcams pointed at landslides (coordinates in
  EPSG:3857).

### Fixed

- Search filters are typed `dict[str, Any]`: landslide filters take plain
  values (`{"tipo_movimento": 6}`), not only strings.
- `parse` returns `None` for a JSON `null` instead of raising "did not
  return JSON".

## [0.2.0] - 2026-11-03

### Added

- `IdroGEO.municipalities(summary="pir")` and `IdroGEO.summaries(summary,
  level)`: the summary of every municipality (7,899), province or region,
  `concurrency` calls at a time, saved one JSON per area under
  `<directory>/<summary>_<level>/` and asked again only when older than
  `max_age`; an interrupted run resumes.
- `level_codes`, `CODE_FIELDS`, `read_json`, `write_json`: the pure pieces
  behind it.

### Fixed

- README: `/api/frana/{id}` answers without a login; the detail endpoint
  that asks for one is `/api/evento/{id}`.

## [0.1.0] - 2026-11-03

### Added

- `opendata(layer, area, fmt)`, `mosaic(name)`, `sensor_data()`: the IdroGEO
  open-data downloads (IFFI layers, events, reports, PAI and flood hazard
  mosaics, monitoring CSV) for Italy or one region or province.
- `IdroGEO.download` / `IdroGEO.fetch`: streamed downloads into a persistent
  folder (`IDROGEO_DATA_DIR`), revalidated with ETag / Last-Modified, unpacked
  atomically.
- `IdroGEO.summary`, `dictionaries`, `dictionary`, `search_landslides`,
  `search_events`: the public REST API.
