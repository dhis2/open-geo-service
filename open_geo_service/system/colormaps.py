"""Colour stops for a colormap name, so the web app draws a template's colour scale as the map and the thumbnail do."""

from __future__ import annotations

import functools

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel

router = APIRouter(tags=["System"])


class ColormapStops(BaseModel):
    """Colours evenly sampled through a colormap, low end first."""

    name: str
    colors: list[str]


@router.get("/colormaps/{name}")
def colormap(name: str, response: Response, count: int = Query(default=5, ge=2, le=256)) -> ColormapStops:
    """A colormap's colours, for a name as a template's `display.colormap` gives it.

    Matched case-insensitively, with `_r` for reversed; `default` for a template that names
    none. An unknown name answers the default's colours, as the thumbnails and the map do.
    """
    response.headers["Cache-Control"] = "public, max-age=86400"
    return ColormapStops(name=name, colors=list(_stops(name, count)))


@functools.lru_cache(maxsize=64)
def _stops(name: str, count: int) -> tuple[str, ...]:
    from open_geo_service.shared.thumbnails import colormap_stops

    return tuple(colormap_stops(None if name == "default" else name, count=count))
