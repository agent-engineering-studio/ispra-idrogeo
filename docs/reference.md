# API reference

## At a glance

--8<-- "README.md:api"

## The client

::: ispra_idrogeo.client.IdroGEO

::: ispra_idrogeo.client.Download

## Offline: everything at once

::: ispra_idrogeo.offline

## Sources: what there is to download

::: ispra_idrogeo.sources

## Dated landslides

Each landslide is also a plain record, `DatedLandslide.as_dict()`: built-in
types only, with the keys of `RECORD_KEYS`. That record is the contract for
code that must not import this package's classes.

::: ispra_idrogeo.dated

## What set a landslide off

::: ispra_idrogeo.triggers

## A calibration set for thresholds and backtests

::: ispra_idrogeo.calibration

## How far to trust the data

::: ispra_idrogeo.reliability

## Exposure of a municipality

::: ispra_idrogeo.exposure

## Search filters

::: ispra_idrogeo.filters

## Points: the public map service

::: ispra_idrogeo.wms

## Watching for changes

::: ispra_idrogeo.watch

## Code lists

::: ispra_idrogeo.codes

## GeoDataFrames (extra `[geo]`)

::: ispra_idrogeo.geo

## Answers for assistants

::: ispra_idrogeo.facts

## Low level: requests, parsers, cache

::: ispra_idrogeo.api

::: ispra_idrogeo.cache

::: ispra_idrogeo.errors
