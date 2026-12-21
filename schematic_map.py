#!/usr/bin/env python3
"""
schematic_map.py — illustrated, storybook-style schematic tourist maps for any
city or neighbourhood in the world, grounded in real OpenStreetMap data.

Examples
  python schematic_map.py --place "Union Square, Manhattan, NY"
  python schematic_map.py --place "Covent Garden, London, UK" --theme pastel-storybook
  python schematic_map.py --point 48.8867,2.3431 --radius 350 --title "MONTMARTRE - PARIS"
  python schematic_map.py --place "Montmartre, Paris" --output maps/montmartre --open

Pipeline
  1. Resolve the area (Nominatim geocode → boundary polygon, or point + radius).
  2. Fetch buildings, streets, green/water areas, POIs/transit and trees from
     Overpass via osmnx (mirror rotation, retries, local pickle cache).
  3. Project to the local UTM zone (GeoDataFrame.estimate_utm_crs), detect the
     dominant street-grid orientation and rotate so grids read square.
  4. Soften geometry with Shapely (shrink/round buffers + gentle wobble), rank
     the top landmarks, place labels with bounding-box collision avoidance.
  5. Write a layered SVG (svgwrite) and a 2× PNG (cairosvg).

Map data © OpenStreetMap contributors, ODbL.
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import math
import os
import re
import subprocess
import sys
import time
import unicodedata
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
import svgwrite
from PIL import ImageFont
from shapely import affinity
from shapely.geometry import (
    GeometryCollection, LineString, MultiLineString, MultiPolygon, Point, Polygon, box,
)
from shapely.ops import linemerge, substring, unary_union

log = logging.getLogger("schematic-map")
HERE = Path(__file__).resolve().parent

# ==========================================================================
# Themes
# ==========================================================================
THEMES = {
    "primary-light": {
        "palette": {
            "paper": "#FFFCEE", "paper_dark": "#F4EDCF", "ground": "#FBF5DC",
            "street": "#FFFFFF", "street_line": "#3A4160", "lane": "#E8EDF7",
            "plaza": "#FDF7DE", "plaza_dot": "#EFE3B4",
            "park": "#BFE3A6", "park_light": "#D6EEC3", "park_line": "#5E9447", "path": "#FFFDF2",
            "water": "#A9CDF5", "water_line": "#3D6FB8", "water_wave": "#DCEBFB",
            "rail": "#3A4160", "tree": "#8FCB76", "tree_light": "#B7E09F", "tree_line": "#4C7F3A",
            "ink": "#2E3450", "ink_soft": "#5E6584", "shadow": "#4A5272", "halo": "#FFFFFF",
            "street_label": "#5A6386", "ribbon": "#E8524F", "ribbon_dark": "#BC3A38",
            "ribbon_fold": "#8E2926", "ribbon_text": "#FFFFFF", "transit": "#2C62C9",
            "bus": "#E8524F", "pill": "#FFFFFF",
        },
        "categories": {
            "retail": ("Retail & Shops", "#FFE27A", "#9C7A00"),
            "dining": ("Food, Drink & Hotels", "#FFA3A0", "#B8312D"),
            "civic": ("Civic & Culture", "#9EC5FF", "#2353AE"),
            "office": ("Offices", "#D3E3FA", "#4A6894"),
            "residential": ("Residential & Mixed", "#FFD3CF", "#9C4B46"),
        },
        "ink_w": 1.5, "street_w": 1.6, "park_w": 2.2, "pill_w": 2.0,
        "shadow": 0.18, "wobble": 0.45, "highlight": 0.25, "tint": 0.10,
    },
    "primary-bright": {
        "palette": {
            "paper": "#FFFBEA", "paper_dark": "#F3EACB", "ground": "#FAF3D8",
            "street": "#FFFFFF", "street_line": "#2E3450", "lane": "#E4EAF6",
            "plaza": "#FCF5DA", "plaza_dot": "#EADDA8",
            "park": "#8FD46E", "park_light": "#B0E295", "park_line": "#3F8A2C", "path": "#FFFDF2",
            "water": "#6FB0F2", "water_line": "#2A62B5", "water_wave": "#C8E0FA",
            "rail": "#2E3450", "tree": "#6DBE4E", "tree_light": "#98D67C", "tree_line": "#357A24",
            "ink": "#2A2F48", "ink_soft": "#565D7C", "shadow": "#40486A", "halo": "#FFFFFF",
            "street_label": "#4F5880", "ribbon": "#E8403B", "ribbon_dark": "#B72F2B",
            "ribbon_fold": "#86201D", "ribbon_text": "#FFFFFF", "transit": "#2563D6",
            "bus": "#E8403B", "pill": "#FFFFFF",
        },
        "categories": {
            "retail": ("Retail & Shops", "#FFD338", "#8C6A00"),
            "dining": ("Food, Drink & Hotels", "#FF6E66", "#A9221C"),
            "civic": ("Civic & Culture", "#5A9CFF", "#1B4699"),
            "office": ("Offices", "#9DC2FF", "#2F5694"),
            "residential": ("Residential & Mixed", "#FFA49C", "#93362F"),
        },
        "ink_w": 1.5, "street_w": 1.6, "park_w": 2.2, "pill_w": 2.0,
        "shadow": 0.18, "wobble": 0.45, "highlight": 0.20, "tint": 0.08,
    },
    "vintage-souvenir": {
        "palette": {
            "paper": "#F4E8CE", "paper_dark": "#E9D9B6", "ground": "#E6D2A8",
            "street": "#FBF3E0", "street_line": "#5E4A3A", "lane": "#E9D9B6",
            "plaza": "#EFE1C2", "plaza_dot": "#DCC8A0",
            "park": "#8DB257", "park_light": "#A6C46E", "park_line": "#4E6A2C", "path": "#F3E7C6",
            "water": "#8EC3C9", "water_line": "#3F6F78", "water_wave": "#C9E4E4",
            "rail": "#4A3A2C", "tree": "#5F8F3A", "tree_light": "#86B455", "tree_line": "#34501F",
            "ink": "#3B2E25", "ink_soft": "#6E5844", "shadow": "#5A4632", "halo": "#FFF8E8",
            "street_label": "#8A6C52", "ribbon": "#B94A3A", "ribbon_dark": "#87332A",
            "ribbon_fold": "#5E231C", "ribbon_text": "#FFF3DA", "transit": "#2F6E46",
            "bus": "#C0503F", "pill": "#FFF8E8",
        },
        "categories": {
            "retail": ("Retail & Shops", "#E4B440", "#8A6514"),
            "dining": ("Food, Drink & Hotels", "#EA8670", "#9B3F2E"),
            "civic": ("Civic & Culture", "#C5A6CB", "#6A4C7A"),
            "office": ("Offices", "#93B4BA", "#3F6670"),
            "residential": ("Residential & Mixed", "#D2906C", "#7A3E25"),
        },
        "ink_w": 1.6, "street_w": 1.8, "park_w": 2.4, "pill_w": 2.2,
        "shadow": 0.28, "wobble": 0.4, "highlight": 0.18, "tint": 0.12,
    },
    "pastel-storybook": {
        "palette": {
            "paper": "#FBF3EA", "paper_dark": "#F1E2D3", "ground": "#F2E4D6",
            "street": "#FFFCF6", "street_line": "#8A7486", "lane": "#EFE3EC",
            "plaza": "#F8ECE0", "plaza_dot": "#EBD6C6",
            "park": "#B5D8A0", "park_light": "#CBE6B8", "park_line": "#6F9A63", "path": "#FBF4E4",
            "water": "#B9DCEC", "water_line": "#6F99B5", "water_wave": "#E0F0F8",
            "rail": "#7A6478", "tree": "#93C47D", "tree_light": "#B7DDA0", "tree_line": "#5E8A55",
            "ink": "#5A4659", "ink_soft": "#8C7689", "shadow": "#9C7F94", "halo": "#FFFFFF",
            "street_label": "#9C7F94", "ribbon": "#E59AA6", "ribbon_dark": "#C97B88",
            "ribbon_fold": "#A65E6B", "ribbon_text": "#FFFFFF", "transit": "#6FA8A0",
            "bus": "#E59AA6", "pill": "#FFFFFF",
        },
        "categories": {
            "retail": ("Retail & Shops", "#F7D98C", "#9A7A26"),
            "dining": ("Food, Drink & Hotels", "#F5B3A3", "#A9584A"),
            "civic": ("Civic & Culture", "#CFBDE8", "#6E5A92"),
            "office": ("Offices", "#B3D6DF", "#4D7C88"),
            "residential": ("Residential & Mixed", "#EEC6AA", "#9A6646"),
        },
        "ink_w": 1.4, "street_w": 1.5, "park_w": 2.0, "pill_w": 1.8,
        "shadow": 0.16, "wobble": 0.55, "highlight": 0.22, "tint": 0.10,
    },
    "minimal-ink": {
        "palette": {
            "paper": "#FBFAF7", "paper_dark": "#EDEBE6", "ground": "#EFEDE8",
            "street": "#FFFFFF", "street_line": "#1F1F1F", "lane": "#D8D6D0",
            "plaza": "#F6F5F2", "plaza_dot": "#DDDAD3",
            "park": "#DCE5D2", "park_light": "#E9EFE2", "park_line": "#1F1F1F", "path": "#FFFFFF",
            "water": "#DCE6EC", "water_line": "#1F1F1F", "water_wave": "#F3F7F9",
            "rail": "#1F1F1F", "tree": "#C9D7BC", "tree_light": "#DCE5D2", "tree_line": "#1F1F1F",
            "ink": "#1F1F1F", "ink_soft": "#666666", "shadow": "#000000", "halo": "#FFFFFF",
            "street_label": "#555555", "ribbon": "#1F1F1F", "ribbon_dark": "#3A3A3A",
            "ribbon_fold": "#000000", "ribbon_text": "#FFFFFF", "transit": "#1F1F1F",
            "bus": "#1F1F1F", "pill": "#FFFFFF",
        },
        "categories": {
            "retail": ("Retail & Shops", "#F2E7C4", "#6B5A1E"),
            "dining": ("Food, Drink & Hotels", "#F2D8D0", "#7A3B2C"),
            "civic": ("Civic & Culture", "#E1DAEA", "#4E3E66"),
            "office": ("Offices", "#DCE6E8", "#33545C"),
            "residential": ("Residential & Mixed", "#ECE8E1", "#555049"),
        },
        "ink_w": 1.2, "street_w": 1.3, "park_w": 1.5, "pill_w": 1.5,
        "shadow": 0.0, "wobble": 0.0, "highlight": 0.0, "tint": 0.0,
    },
}

FONT_DIR = "/System/Library/Fonts"
# Futura/Avenir on macOS; Jost / Nunito Sans (free Google Fonts look-alikes) elsewhere
_FONT_STACK = "Futura, Jost, 'Avenir Next', 'Century Gothic', 'Trebuchet MS', 'DejaVu Sans', sans-serif"
_SMALL_STACK = "'Avenir Next', 'Nunito Sans', Futura, 'Segoe UI', 'Trebuchet MS', 'DejaVu Sans', sans-serif"
FONTS = {
    # role: (svg family stack, svg weight, [(font file, ttc index), ...] for measuring)
    "title": (_FONT_STACK, "bold", [(f"{FONT_DIR}/Supplemental/Futura.ttc", 2)]),
    "label": (_FONT_STACK, "bold", [(f"{FONT_DIR}/Supplemental/Futura.ttc", 2)]),
    "street": (_FONT_STACK, "500", [(f"{FONT_DIR}/Supplemental/Futura.ttc", 0)]),
    "small": (_SMALL_STACK, "600", [(f"{FONT_DIR}/Avenir Next.ttc", 2)]),
}

# ==========================================================================
# OSM tag normalisation (works across regional tagging habits)
# ==========================================================================
DINING_AMENITIES = {"restaurant", "cafe", "pub", "bar", "fast_food", "biergarten",
                    "ice_cream", "food_court", "wine_bar"}
CIVIC_AMENITIES = {"theatre", "cinema", "library", "arts_centre", "place_of_worship",
                   "townhall", "school", "college", "university", "community_centre",
                   "post_office", "police", "fire_station", "courthouse", "music_school",
                   "concert_hall", "exhibition_centre"}
CULTURE_TOURISM = {"artwork", "attraction", "museum", "gallery", "viewpoint"}
TRANSIT_RAILWAY = {"station", "halt", "subway_entrance", "tram_stop"}
RAIL_LINES = {"rail", "subway", "light_rail", "tram", "narrow_gauge", "monorail", "funicular"}

LAYERS = {
    "buildings": {"building": True},
    "streets": {"highway": True},
    "areas": {
        "leisure": ["park", "garden", "playground", "dog_park", "pitch", "common"],
        "landuse": ["grass", "recreation_ground", "village_green", "forest", "meadow",
                    "cemetery", "allotments"],
        "natural": ["water", "wood", "scrub", "grassland", "beach", "sand"],
        "water": True,
        "waterway": ["riverbank", "river", "canal", "dock"],
        "amenity": ["marketplace"],
        "place": ["square"],
    },
    "pois": {
        "shop": True,
        "amenity": sorted(DINING_AMENITIES | CIVIC_AMENITIES | {"marketplace", "pharmacy"}),
        "tourism": sorted(CULTURE_TOURISM | {"hotel"}),
        "historic": True,
        "memorial": True,
        "railway": sorted(TRANSIT_RAILWAY | RAIL_LINES),
        "public_transport": ["station"],
        "highway": ["bus_stop"],
    },
    "trees": {"natural": ["tree"]},
}

CIVIC_BUILDINGS = {"church", "chapel", "cathedral", "synagogue", "mosque", "temple", "shrine",
                   "school", "university", "college", "public", "civic", "government",
                   "fire_station", "train_station", "museum", "library", "theatre",
                   "transportation", "kindergarten", "basilica"}
RETAIL_BUILDINGS = {"retail", "supermarket", "kiosk"}
OFFICE_BUILDINGS = {"office", "commercial"}
DINING_BUILDINGS = {"hotel"}

STREET_WIDTHS = {  # metres; chunky right-of-way widths for a cartoon look
    "motorway": 26, "trunk": 24, "primary": 22, "primary_link": 11,
    "secondary": 19, "secondary_link": 10, "tertiary": 16, "tertiary_link": 9,
    "residential": 12, "unclassified": 11, "living_street": 9, "pedestrian": 8,
    "service": 0,
}
FOOTPATH_TYPES = {"footway", "path", "steps", "pedestrian", "cycleway", "bridleway"}
LABEL_HIGHWAYS = {"motorway", "trunk", "primary", "secondary", "tertiary", "residential",
                  "unclassified", "living_street", "pedestrian"}

NYC_SUBWAY_COLORS = {
    **dict.fromkeys("123", "#EE352E"), **dict.fromkeys("456", "#00933C"), "7": "#B933AD",
    **dict.fromkeys("ACE", "#0039A6"), **dict.fromkeys("BDFM", "#FF6319"), "G": "#6CBE45",
    **dict.fromkeys("JZ", "#996633"), "L": "#A7A9AC", **dict.fromkeys("NQRW", "#FCCC0A"),
    "S": "#808183",
}

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api",
    "https://maps.mail.ru/osm/tools/overpass/api",
    "https://overpass.private.coffee/api",
    "https://overpass.kumi.systems/api",
]


# ==========================================================================
# Helpers
# ==========================================================================
def s(v) -> str | None:
    if isinstance(v, list):
        return s(v[0]) if v else None
    return v if isinstance(v, str) and v.strip() else None


def col(df: pd.DataFrame, name: str) -> pd.Series:
    if name in df.columns:
        return df[name]
    return pd.Series([None] * len(df), index=df.index, dtype=object)


def slugify(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", t.lower()).strip("_") or "map"


def anchor_point(geom) -> Point:
    """Ground-truth anchor: the OSM point, or the polygon centroid (if it lies inside)."""
    if geom.geom_type == "Point":
        return geom
    if geom.geom_type in ("LineString", "MultiLineString"):
        return geom.interpolate(0.5, normalized=True)
    c = geom.centroid
    return c if geom.contains(c) else geom.representative_point()


def iter_polys(g):
    if g is None or g.is_empty:
        return
    if isinstance(g, Polygon):
        yield g
    elif isinstance(g, (MultiPolygon, GeometryCollection)):
        for part in g.geoms:
            yield from iter_polys(part)


def iter_lines(g):
    if g is None or g.is_empty:
        return
    if isinstance(g, LineString):
        yield g
    elif isinstance(g, (MultiLineString, GeometryCollection)):
        for part in g.geoms:
            yield from iter_lines(part)


def polys_only(g):
    return unary_union(list(iter_polys(g))) if g is not None else Polygon()


def lighten(hex_color: str, amt: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    if amt >= 0:
        r, g, b = (round(c + (255 - c) * amt) for c in (r, g, b))
    else:
        r, g, b = (round(c * (1 + amt)) for c in (r, g, b))
    return f"#{r:02X}{g:02X}{b:02X}"


class TextMeasurer:
    """Accurate label widths via PIL (falls back to matplotlib's DejaVu, then a heuristic)."""

    def __init__(self):
        self._cache: dict = {}
        try:
            import matplotlib
            self._fallback = str(Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSans-Bold.ttf")
        except Exception:
            self._fallback = None

    def _font(self, role, size):
        key = (role, round(size * 4))
        if key not in self._cache:
            font = None
            for path, idx in FONTS[role][2] + ([(self._fallback, 0)] if self._fallback else []):
                try:
                    font = ImageFont.truetype(path, size=max(4, round(size * 4)), index=idx)
                    break
                except OSError:
                    continue
            self._cache[key] = font
        return self._cache[key]

    def width(self, role: str, size: float, text: str, spacing: float = 0.0) -> float:
        font = self._font(role, size)
        w = font.getlength(text) / 4.0 if font else 0.6 * size * len(text)
        return w + spacing * max(0, len(text) - 1)


TM = TextMeasurer()


# ==========================================================================
# 1. Area resolution & data fetching
# ==========================================================================
@dataclass
class Area:
    label: str              # human name for the banner
    slug: str
    center: tuple           # (lat, lon)
    utm: object             # pyproj CRS
    polygon_m: object       # boundary polygon in UTM (or None)
    half_w: float           # frame half-extents (metres) before rotation fitting
    half_h: float
    fetch_dist: float       # metres, half-side of the Overpass bbox


def _title_from_place(place: str) -> str:
    parts = [p.strip() for p in place.split(",") if p.strip()]
    if not parts:
        return place.upper()
    t = parts[0].upper()
    if len(parts) > 1 and not re.fullmatch(r"[A-Z]{2}", parts[1]):
        t += " - " + parts[1].upper()
    return t


def _reverse_label(lat, lon) -> str | None:
    try:
        from osmnx import _nominatim
        res = _nominatim._nominatim_request(
            {"lat": lat, "lon": lon, "format": "json", "zoom": 16, "addressdetails": 1},
            request_type="reverse")
        addr = res.get("address", {}) if isinstance(res, dict) else {}
        hood = next((addr[k] for k in ("neighbourhood", "quarter", "suburb", "city_district")
                     if k in addr), None)
        city = next((addr[k] for k in ("city", "town", "village", "borough") if k in addr), None)
        bits = [b for b in (hood, city) if b]
        return " - ".join(bits).upper() if bits else None
    except Exception as e:
        log.debug("reverse geocode failed: %s", e)
        return None


def resolve_area(place: str | None, point: str | None, radius: float | None,
                 aspect: float, title: str | None) -> Area:
    import osmnx as ox

    poly_ll = None
    if point:
        lat, lon = (float(v) for v in point.split(","))
        label = title or _reverse_label(lat, lon) or f"{lat:.4f}, {lon:.4f}"
        slug = slugify(place or label)
    else:
        log.info("Geocoding %r …", place)
        lat = lon = None
        try:
            g = ox.geocode_to_gdf(place)
            geom = g.geometry.iloc[0]
            utm = g.estimate_utm_crs()
            area_km2 = g.to_crs(utm).geometry.iloc[0].area / 1e6
            c = g.to_crs(utm).geometry.iloc[0].centroid
            c_ll = gpd.GeoSeries([c], crs=utm).to_crs(4326).iloc[0]
            lat, lon = c_ll.y, c_ll.x
            kind = f"{g.get('class', pd.Series(['?'])).iloc[0]}={g.get('type', pd.Series(['?'])).iloc[0]}"
            log.info("  Nominatim hit: %s (%s, %.3f km²)", g["display_name"].iloc[0][:80], kind, area_km2)
            if radius is None and geom.geom_type in ("Polygon", "MultiPolygon") and 0.06 <= area_km2 <= 3.0:
                poly_ll = geom
            elif area_km2 > 3.0:
                log.info("  boundary too large for a neighbourhood map → using centre + radius")
            else:
                log.info("  boundary too small (a single park/building?) → using centre + radius")
        except Exception as e:
            log.info("  no boundary polygon (%s); falling back to point geocode", str(e)[:80])
            lat, lon = ox.geocode(place)
        label = title or _title_from_place(place)
        slug = slugify(place)

    center = (lat, lon)
    utm = gpd.GeoSeries([Point(lon, lat)], crs=4326).estimate_utm_crs()
    if poly_ll is not None:
        poly_m = gpd.GeoSeries([poly_ll], crs=4326).to_crs(utm).iloc[0]
        cx, cy = gpd.GeoSeries([Point(lon, lat)], crs=4326).to_crs(utm).iloc[0].coords[0]
        rmax = max(math.hypot(x - cx, y - cy) for p in iter_polys(poly_m) for x, y in p.exterior.coords)
        rmax = min(rmax, 1400)
        half_w = half_h = rmax
        fetch = rmax + 120
    else:
        poly_m = None
        r = radius or 320.0
        half_h, half_w = r, r * aspect
        fetch = math.hypot(half_w, half_h) + 80
    log.info("Area: %s  centre=(%.5f, %.5f)  UTM=%s  fetch half-side=%.0f m",
             label, lat, lon, utm.to_string(), fetch)
    return Area(label, slug, center, utm, poly_m, half_w, half_h, fetch)


def _overpass_features(center, dist, tags, label):
    import osmnx as ox
    from osmnx._errors import InsufficientResponseError

    delay, last_err = 4.0, None
    for attempt in range(len(OVERPASS_ENDPOINTS) * 2):
        url = OVERPASS_ENDPOINTS[attempt % len(OVERPASS_ENDPOINTS)]
        ox.settings.overpass_url = url
        ox.settings.overpass_rate_limit = False
        ox.settings.requests_timeout = 120
        try:
            log.info("  [%s] querying %s", label, url)
            return ox.features_from_point(center, tags, dist=dist)
        except InsufficientResponseError:
            log.warning("  [%s] no features returned", label)
            return gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
        except Exception as e:  # 429 / 502 / 504 / timeouts
            last_err = e
            log.warning("  [%s] %s failed (%s); retrying in %.0fs", label, url,
                        str(e).splitlines()[0][:110], delay)
            time.sleep(delay)
            delay = min(delay * 2, 45)
    raise RuntimeError(f"Overpass query '{label}' failed on all endpoints: {last_err}")


def load_osm(area: Area, cache_dir: Path, refresh: bool) -> dict[str, gpd.GeoDataFrame]:
    import osmnx as ox

    ox.settings.use_cache = True
    ox.settings.cache_folder = str(cache_dir / "http")
    ox.settings.log_console = False
    cache_dir.mkdir(parents=True, exist_ok=True)
    data = {}
    for name, tags in LAYERS.items():
        key = hashlib.sha1(repr((round(area.center[0], 5), round(area.center[1], 5),
                                 round(area.fetch_dist), sorted(tags.items()))).encode()).hexdigest()[:12]
        pkl = cache_dir / f"{area.slug}__{name}__{key}.pkl"
        if pkl.exists() and not refresh:
            data[name] = pd.read_pickle(pkl)
            log.info("Loaded %-9s from cache (%d features)", name, len(data[name]))
            continue
        log.info("Fetching %s …", name)
        gdf = _overpass_features(area.center, area.fetch_dist, tags, name)
        gdf.to_pickle(pkl)
        data[name] = gdf
        log.info("  -> %d features", len(gdf))
    return data


# ==========================================================================
# 2. Projection, grid alignment, framing
# ==========================================================================
@dataclass
class Frame:
    rot_deg: float
    origin: Point
    xmin: float
    ymin: float
    xmax: float
    ymax: float

    @property
    def box(self):
        return box(self.xmin, self.ymin, self.xmax, self.ymax)


def dominant_rotation(streets_m: gpd.GeoDataFrame, origin: Point, reach: float) -> tuple[float, float]:
    """Rotation (deg CCW) that squares up the local street grid, plus grid strength 0..1.

    Uses length-weighted 4θ averaging so perpendicular streets reinforce each other.
    """
    hw = col(streets_m, "highway").astype(str)
    mask = hw.isin(list(LABEL_HIGHWAYS - {"pedestrian"}))
    sx = sy = tot = 0.0
    zone = origin.buffer(reach)
    for g in streets_m[mask].geometry:
        if not g.intersects(zone):
            continue
        for line in iter_lines(g.intersection(zone)):
            c = np.asarray(line.coords)
            d = np.diff(c, axis=0)
            ln = np.hypot(d[:, 0], d[:, 1])
            a = np.arctan2(d[:, 1], d[:, 0])
            sx += float((ln * np.cos(4 * a)).sum())
            sy += float((ln * np.sin(4 * a)).sum())
            tot += float(ln.sum())
    if tot == 0:
        return 0.0, 0.0
    strength = math.hypot(sx, sy) / tot
    theta = math.degrees(math.atan2(sy, sx)) / 4.0  # in (-45, 45]
    return -theta, strength


def to_frame(gdf: gpd.GeoDataFrame, utm, rot: float, origin: Point) -> gpd.GeoDataFrame:
    if gdf.empty:
        return gdf
    out = gdf.to_crs(utm)
    if rot:
        out = out.set_geometry(out.geometry.rotate(rot, origin=origin))
    return out


# ==========================================================================
# 3. Stylised geometry
# ==========================================================================
def soften(g, shrink=0.7, r=1.6):
    """Storybook softening: close notches, shrink for gutters, round convex corners."""
    if g is None or g.is_empty:
        return g
    g = polys_only(g).simplify(0.5)
    out = (g.buffer(r * 0.6, quad_segs=4, join_style="round")
             .buffer(-(r * 0.6) - shrink - r, quad_segs=4, join_style="round")
             .buffer(r, quad_segs=4, join_style="round"))
    if out.is_empty:
        out = g.buffer(-min(shrink, 0.3), quad_segs=3, join_style="round")
    return out


def make_wobble(amp: float):
    """Deterministic positional noise → hand-drawn edges, consistent across shared walls."""
    if amp <= 0:
        return lambda g, amp_scale=1.0: g

    def wob(g, amp_scale=1.0, seg=3.5):
        if g is None or g.is_empty:
            return g
        a = amp * amp_scale

        def f(c):
            x, y = c[:, 0], c[:, 1]
            dx = a * (0.6 * np.sin(0.21 * x + 0.13 * y) + 0.4 * np.sin(0.53 * y - 0.07 * x + 1.3))
            dy = a * (0.6 * np.sin(0.19 * y - 0.11 * x + 2.1) + 0.4 * np.sin(0.47 * x + 0.05 * y + 0.4))
            return np.column_stack([x + dx, y + dy])

        out = shapely.transform(shapely.segmentize(g, seg), f)
        return out if out.is_valid else shapely.make_valid(out)

    return wob


def street_width(hw: str, row) -> float:
    w = STREET_WIDTHS.get(hw, 0)
    if not w:
        return 0
    lanes = pd.to_numeric(s(row.get("lanes")), errors="coerce")
    if lanes and not math.isnan(lanes) and hw in ("primary", "secondary", "tertiary", "trunk"):
        w = max(w, min(30, 6 + lanes * 4))
    return w


# ==========================================================================
# 4. Classification & landmark ranking
# ==========================================================================
def poi_category(row) -> str | None:
    amen, tour = s(row.get("amenity")), s(row.get("tourism"))
    if (s(row.get("railway")) in TRANSIT_RAILWAY or s(row.get("public_transport"))
            or s(row.get("highway")) == "bus_stop"):
        return "transit"
    if amen in DINING_AMENITIES or tour == "hotel":
        return "dining"
    if (amen in CIVIC_AMENITIES or s(row.get("historic")) or s(row.get("memorial"))
            or tour in ("artwork", "museum", "gallery", "viewpoint")):
        return "civic"
    if s(row.get("shop")) or amen in {"marketplace", "pharmacy"} or tour == "attraction":
        return "retail"
    return None


def classify_buildings(bld: gpd.GeoDataFrame, pois: gpd.GeoDataFrame) -> pd.Series:
    cats = pd.Series("residential", index=bld.index, dtype=object)
    btag = col(bld, "building").astype(str).str.lower()
    cats[btag.isin(OFFICE_BUILDINGS)] = "office"
    cats[btag.isin(DINING_BUILDINGS)] = "dining"
    cats[btag.isin(RETAIL_BUILDINGS)] = "retail"
    for idx, row in bld.iterrows():
        c = poi_category(row)
        if c in ("retail", "dining", "civic"):
            cats[idx] = c
    if not pois.empty:
        pts = pois.copy()
        pts["cat"] = [poi_category(r) for _, r in pts.iterrows()]
        pts = pts[pts["cat"].isin(["retail", "dining", "civic"])]
        if not pts.empty:
            pts = gpd.GeoDataFrame({"cat": pts["cat"].values},
                                   geometry=[anchor_point(g) for g in pts.geometry], crs=pois.crs)
            b2 = gpd.GeoDataFrame({"bidx": np.arange(len(bld))}, geometry=bld.geometry.values, crs=bld.crs)
            j = gpd.sjoin(pts, b2, predicate="within")
            if not j.empty:
                counts = j.groupby(["bidx", "cat"]).size().unstack(fill_value=0)
                for bi, r in counts.iterrows():
                    idx = bld.index[bi]
                    civ, ret, din = r.get("civic", 0), r.get("retail", 0), r.get("dining", 0)
                    if civ > 0 and civ >= max(ret, din):
                        cats[idx] = "civic"
                    elif ret >= din and ret > 0:
                        cats[idx] = "retail"
                    elif din > 0:
                        cats[idx] = "dining"
    cats[btag.isin(CIVIC_BUILDINGS)] = "civic"
    cats[col(bld, "amenity").astype(str).isin(CIVIC_AMENITIES)] = "civic"
    return cats


AMENITY_NAMES = {
    "restaurant": "Restaurant", "cafe": "Café", "pub": "Pub", "bar": "Bar", "fast_food": "Fast food",
    "biergarten": "Beer garden", "ice_cream": "Ice cream", "food_court": "Food court", "theatre": "Theatre",
    "cinema": "Cinema", "library": "Library", "arts_centre": "Arts centre", "marketplace": "Market",
    "place_of_worship": "Place of worship", "townhall": "Town hall", "concert_hall": "Concert hall",
    "university": "University", "college": "College", "school": "School", "pharmacy": "Pharmacy",
    "community_centre": "Community centre", "post_office": "Post office", "fire_station": "Fire station",
}
TOURISM_NAMES = {"museum": "Museum", "gallery": "Gallery", "artwork": "Public artwork",
                 "attraction": "Attraction", "hotel": "Hotel", "viewpoint": "Viewpoint"}
SHOP_NAMES = {"supermarket": "Supermarket", "convenience": "Convenience store", "books": "Bookshop",
              "department_store": "Department store", "mall": "Shopping centre", "clothes": "Clothing store",
              "shoes": "Shoe store", "bakery": "Bakery", "electronics": "Electronics store",
              "cosmetics": "Cosmetics", "chemist": "Pharmacy", "gift": "Gift shop", "jewelry": "Jeweller"}


def safe_url(v) -> str | None:
    """First http(s) URL in an OSM tag value, or None (rejects javascript:, mailto:, etc.)."""
    v = s(v)
    if not v:
        return None
    v = v.split(";")[0].strip()
    if v.lower().startswith("www."):
        v = "https://" + v
    return v if re.match(r"^https?://[^\s<>\"'`]+$", v, re.I) else None


def human_type(row, cat: str | None) -> str:
    amen, tour, shop, hist = (s(row.get(k)) for k in ("amenity", "tourism", "shop", "historic"))
    if s(row.get("railway")) in ("station", "halt") or s(row.get("public_transport")) == "station":
        sub = s(row.get("station")) == "subway" or s(row.get("subway")) == "yes"
        return "Subway / metro station" if sub else "Rail station"
    if s(row.get("memorial")) == "statue" or hist == "statue":
        return "Statue"
    if amen:
        return AMENITY_NAMES.get(amen, amen.replace("_", " ").capitalize())
    if tour:
        return TOURISM_NAMES.get(tour, tour.replace("_", " ").capitalize())
    if shop:
        return SHOP_NAMES.get(shop, shop.replace("_", " ").capitalize() + " shop")
    if hist:
        return {"memorial": "Memorial", "monument": "Monument"}.get(hist, "Historic site")
    lei = s(row.get("leisure"))
    if lei:
        return lei.replace("_", " ").capitalize()
    if s(row.get("highway")) == "pedestrian":
        return "Pedestrian plaza"
    b = s(row.get("building"))
    if b and b != "yes":
        return b.replace("_", " ").capitalize()
    return {"retail": "Shop", "dining": "Food & drink", "civic": "Civic & culture",
            "park": "Park", "plaza": "Plaza", "transit": "Transit"}.get(cat or "", "Building")


def feature_info(idx, row, cat: str | None) -> dict:
    """Everything the web version needs about one OSM feature (tags only, no network)."""
    if s(row.get("tourism")) == "hotel" or s(row.get("building")) == "hotel":
        cat = "dining"  # hotels belong with "Food, Drink & Hotels", whatever the building colour
    info = {"name": s(row.get("name")), "type": human_type(row, cat), "cat": cat}
    if isinstance(idx, tuple) and len(idx) == 2:
        info["osm_url"] = f"https://www.openstreetmap.org/{idx[0]}/{idx[1]}"
    web = safe_url(row.get("website")) or safe_url(row.get("contact:website")) or safe_url(row.get("url"))
    if web:
        info["website"] = web
    wp = s(row.get("wikipedia"))
    m = re.match(r"^([a-z][a-z\-]{1,11}):(.+)$", wp or "")
    if m:
        info["wikipedia"] = [m.group(1), m.group(2).strip()]
    for key, out in (("wikidata", "wikidata"), ("brand:wikidata", "brand_wikidata")):
        q = re.match(r"^Q\d+", s(row.get(key)) or "")
        if q:
            info[out] = q.group(0)
    if s(row.get("brand")):
        info["brand"] = s(row.get("brand"))
    for key, out in (("opening_hours", "hours"), ("phone", "phone"), ("contact:phone", "phone")):
        if s(row.get(key)) and out not in info:
            info[out] = s(row.get(key))[:160]
    cuisine = s(row.get("cuisine"))
    if cuisine:
        info["cuisine"] = ", ".join(c.replace("_", " ") for c in cuisine.split(";")[:3])
    addr = " ".join(x for x in (s(row.get("addr:housenumber")), s(row.get("addr:street"))) if x)
    if addr or s(row.get("addr:full")):
        info["address"] = addr or s(row.get("addr:full"))
    amen, tour = s(row.get("amenity")), s(row.get("tourism"))
    info["commercial"] = bool(cat in ("retail", "dining") and amen != "marketplace"
                              and not s(row.get("historic")) and tour not in CULTURE_TOURISM)
    return {k: v for k, v in info.items() if v not in (None, "")}


def _wiki_get(sess, url, params=None, tries=5):
    """GET with polite pacing + backoff on 429/5xx. Returns Response or None (never cached)."""
    delay = 1.5
    for _ in range(tries):
        time.sleep(0.15)
        try:
            r = sess.get(url, params=params, timeout=30)
        except Exception:
            r = None
        if r is not None and (r.ok or r.status_code == 404):
            return r
        ra = r.headers.get("retry-after") if r is not None else None
        wait = float(ra) if ra and ra.isdigit() else delay
        log.debug("wiki %s → %s; retrying in %.1fs", url[:60], getattr(r, "status_code", "error"), wait)
        time.sleep(min(wait, 30))
        delay *= 2
    return None


WIKI_HEADERS = {"User-Agent": "schematic-map/1.0 (OpenStreetMap illustrated map generator; python-requests)"}


def enrich_features(features: list[dict], cache_dir: Path) -> None:
    """Add Wikidata descriptions/official websites and Wikipedia summaries (cached).

    Commercial places (shops, restaurants) get a website link — from OSM, or the
    brand's official site via brand:wikidata — but no encyclopedia blurb.
    Landmarks get a short Wikipedia summary with attribution.
    """
    import json
    from urllib.parse import quote
    import requests

    cpath = cache_dir / "wiki_cache.json"
    try:
        cache = json.loads(cpath.read_text()) if cpath.exists() else {}
    except Exception:
        cache = {}
    sess = requests.Session()
    sess.headers.update(WIKI_HEADERS)

    qids = sorted({f[k] for f in features for k in ("wikidata", "brand_wikidata") if f.get(k)})
    need = [q for q in qids if f"wd:{q}" not in cache]
    for i in range(0, len(need), 50):
        chunk = need[i:i + 50]
        try:
            r = _wiki_get(sess, "https://www.wikidata.org/w/api.php", params=dict(
                action="wbgetentities", ids="|".join(chunk), props="sitelinks|descriptions|claims",
                languages="en", sitefilter="enwiki", format="json"))
            if r is None:
                raise RuntimeError("rate-limited")
            for q, e in r.json().get("entities", {}).items():
                web = None
                for c in e.get("claims", {}).get("P856", []):
                    web = safe_url(c.get("mainsnak", {}).get("datavalue", {}).get("value"))
                    if web:
                        break
                cache[f"wd:{q}"] = {"enwiki": e.get("sitelinks", {}).get("enwiki", {}).get("title"),
                                    "desc": e.get("descriptions", {}).get("en", {}).get("value"),
                                    "website": web}
        except Exception as ex:
            log.warning("Wikidata lookup failed (%s); continuing without it", str(ex)[:100])
            break
    log.info("Wikidata: %d entities (%d looked up, %d cached OK)", len(qids), len(need),
             sum(1 for q in qids if f"wd:{q}" in cache))

    n_sum = 0
    for f in features:
        wd = cache.get(f"wd:{f.get('wikidata')}", {}) if f.get("wikidata") else {}
        bwd = cache.get(f"wd:{f.get('brand_wikidata')}", {}) if f.get("brand_wikidata") else {}
        if wd.get("desc"):
            f["subtitle"] = wd["desc"]
        elif bwd.get("desc"):
            brand = f.get("brand")
            same = brand and slugify(brand) in slugify(f.get("name", ""))
            f["subtitle"] = bwd["desc"][:1].upper() + bwd["desc"][1:] if same or not brand else f"{brand}: {bwd['desc']}"
        if not f.get("website"):
            if wd.get("website"):
                f["website"] = wd["website"]
            elif bwd.get("website"):
                f["website"], f["website_note"] = bwd["website"], "brand website"
        lang, title = (f["wikipedia"] if f.get("wikipedia") else ("en", wd.get("enwiki")))
        if title:
            f["wikipedia_url"] = f"https://{lang}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
        if title and not f.get("commercial"):
            key = f"sum2:{lang}:{title}"
            if key not in cache:
                r = _wiki_get(sess, f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/"
                                    f"{quote(title.replace(' ', '_'), safe='')}")
                if r is not None:
                    j = r.json() if r.ok else {}
                    final = (j.get("titles", {}) or {}).get("canonical") or j.get("title") or ""
                    redirected = final.replace("_", " ").casefold() != title.replace("_", " ").casefold()
                    # a redirect usually lands on a broader article (e.g. a market → its
                    # neighbourhood); that blurb would describe the wrong thing, so skip it
                    cache[key] = "" if (redirected or j.get("type") == "disambiguation") else j.get("extract", "")
                    n_sum += 1
            ext = cache.get(key)
            if ext:
                sents = re.split(r"(?<=[.!?])\s+", ext.strip())
                out = ""
                for snt in sents:
                    if len(out) + len(snt) > 380 and out:
                        break
                    out = (out + " " + snt).strip()
                f["summary"] = out
    log.info("Wikipedia summaries: %d fetched, %d features described",
             n_sum, sum(1 for f in features if f.get("summary")))
    try:
        cpath.write_text(json.dumps(cache, ensure_ascii=False, indent=0))
    except Exception:
        pass


def landmark_score(row, kind: str, area_m2: float = 0.0) -> float:
    """Importance proxy from tag presence (OSM has no global 'importance' tag)."""
    sc = 0.0
    if s(row.get("wikidata")):
        sc += 3.0
    if s(row.get("wikipedia")):
        sc += 2.0
    tour, amen, hist = s(row.get("tourism")), s(row.get("amenity")), s(row.get("historic"))
    sc += {"museum": 3, "attraction": 3, "gallery": 2, "artwork": 1.5, "viewpoint": 1}.get(tour, 0)
    sc += {"theatre": 3, "marketplace": 3, "arts_centre": 2.2, "concert_hall": 2.5,
           "cinema": 1.5, "library": 1.5, "townhall": 2, "place_of_worship": 1.2,
           "pub": 0.8, "biergarten": 0.6}.get(amen, 0)
    if hist:
        sc += 2.0 + (0.5 if hist in ("monument", "memorial", "statue") else 0)
    if s(row.get("memorial")):
        sc += 0.5
    if s(row.get("heritage")) or s(row.get("listed_status")) or s(row.get("heritage:operator")):
        sc += 1.0
    if s(row.get("building")) in ("cathedral", "basilica", "church"):
        sc += 0.8
    if s(row.get("shop")) in ("department_store", "mall"):
        sc += 1.5
    if s(row.get("brand:wikidata")) or s(row.get("brand")):
        sc += 0.6
    if kind == "park":
        sc += 2.5 + min(2.0, math.log10(max(area_m2, 1000) / 1000))
    if kind == "plaza":
        sc += 2.0
    return sc


# ==========================================================================
# 5. Rendering primitives
# ==========================================================================
class Canvas:
    """Rotated-metric → SVG pixel transform plus SVG path builders."""

    def __init__(self, frame: Frame, scale: float, ox: float, oy: float):
        self.f, self.k, self.ox, self.oy = frame, scale, ox, oy

    def xy(self, x, y):
        return (x - self.f.xmin) * self.k + self.ox, (self.f.ymax - y) * self.k + self.oy

    def pt(self, p: Point):
        return self.xy(p.x, p.y)

    def _ring(self, coords, close=True):
        c = np.asarray(coords)[:, :2]
        if len(c) < 2:
            return ""
        px = (c[:, 0] - self.f.xmin) * self.k + self.ox
        py = (self.f.ymax - c[:, 1]) * self.k + self.oy
        parts = [f"M{px[0]:.1f} {py[0]:.1f}"] + [f"L{a:.1f} {b:.1f}" for a, b in zip(px[1:], py[1:])]
        if close:
            parts.append("Z")
        return "".join(parts)

    def poly_d(self, g) -> str:
        out = []
        for p in iter_polys(g):
            out.append(self._ring(p.exterior.coords))
            out += [self._ring(r.coords) for r in p.interiors]
        return "".join(out)

    def line_d(self, g) -> str:
        return "".join(self._ring(l.coords, close=False) for l in iter_lines(g))


class Collider:
    def __init__(self):
        self.rects: list[tuple] = []

    @staticmethod
    def hit(a, b, m=0.0):
        return not (a[2] + m <= b[0] or b[2] + m <= a[0] or a[3] + m <= b[1] or b[3] + m <= a[1])

    def free(self, r, m=2.0, bounds=None):
        if bounds and (r[0] < bounds[0] or r[1] < bounds[1] or r[2] > bounds[2] or r[3] > bounds[3]):
            return False
        return not any(self.hit(r, o, m) for o in self.rects)

    def add(self, r):
        self.rects.append(r)


@dataclass
class Label:
    text: str
    anchor: tuple            # px
    style: str               # category / park / transit / statue / market
    tier: int                # 0 = callout pill, 1/2 = small text
    icon: str | None = None
    routes: list = field(default_factory=list)
    score: float = 0.0
    icon_r: float = 0.0
    info: dict = field(default_factory=dict)   # OSM metadata for the web version
    fid: int = -1                              # index into the exported features list


class Painter:
    def __init__(self, dwg, theme):
        self.d, self.t, self.p = dwg, theme, theme["palette"]

    def text(self, x, y, text, role, size, fill, anchor="middle", spacing=0, halo=None,
             halo_w=3.5, rotate=None):
        fam, weight, _ = FONTS[role]
        kw = dict(insert=(round(x, 1), round(y, 1)), font_family=fam, font_size=f"{size:.1f}px",
                  font_weight=weight, text_anchor=anchor)
        if spacing:
            kw["letter_spacing"] = f"{spacing}px"
        if rotate:
            kw["transform"] = f"rotate({rotate:.2f} {x:.1f} {y:.1f})"
        els = []
        if halo:
            els.append(self.d.text(text, fill=halo, stroke=halo, stroke_width=halo_w,
                                   stroke_linejoin="round", **kw))
        els.append(self.d.text(text, fill=fill, **kw))
        return els

    def _disc(self, g, x, y, r, fill):
        if self.t["shadow"]:
            g.add(self.d.circle((x + 1.2, y + 1.4), r, fill=self.p["shadow"], opacity=self.t["shadow"]))
        g.add(self.d.circle((x, y), r, fill=fill, stroke=self.p["ink"], stroke_width=1.6))

    def transit_icon(self, g, x, y, r=7.0):
        d, c = self.d, self.p["transit"]
        self._disc(g, x, y, r, c)
        w, h = r * 0.95, r * 1.05
        g.add(d.rect((x - w / 2, y - h / 2 - r * 0.08), (w, h), rx=r * 0.25, fill="#FFFFFF"))
        g.add(d.rect((x - w / 2 + r * 0.14, y - h / 2 + r * 0.08), (w - r * 0.28, h * 0.38), rx=r * 0.1, fill=c))
        for dx in (-0.26, 0.26):
            g.add(d.circle((x + dx * r, y + h * 0.28), r * 0.11, fill=c))

    def bus_icon(self, g, x, y, r=4.8):
        d = self.d
        g.add(d.rect((x - r, y - r), (2 * r, 2 * r), rx=r * 0.45, fill=self.p["bus"],
                     stroke=self.p["ink"], stroke_width=1.1))
        g.add(d.rect((x - r * 0.55, y - r * 0.55), (r * 1.1, r * 0.6), rx=0.8, fill="#FFFFFF"))
        g.add(d.circle((x - r * 0.42, y + r * 0.48), r * 0.18, fill="#FFFFFF"))
        g.add(d.circle((x + r * 0.42, y + r * 0.48), r * 0.18, fill="#FFFFFF"))

    def statue_icon(self, g, x, y, r=7.5):
        self._disc(g, x, y, r, self.t["categories"]["civic"][1])
        pts = []
        for i in range(10):
            a = -math.pi / 2 + i * math.pi / 5
            rr = r * (0.68 if i % 2 == 0 else 0.3)
            pts.append((x + rr * math.cos(a), y + rr * math.sin(a)))
        g.add(self.d.polygon(pts, fill="#FFF8E8", stroke=self.p["ink"], stroke_width=0.8,
                             stroke_linejoin="round"))

    def market_icon(self, g, x, y, r=7.5):
        d = self.d
        self._disc(g, x, y, r, self.t["categories"]["retail"][1])
        w = r * 1.2
        for i in range(4):
            g.add(d.rect((x - w / 2 + i * w / 4, y - r * 0.45), (w / 4, r * 0.5),
                         fill=self.p["ribbon"] if i % 2 == 0 else "#FFF8E8"))
        g.add(d.rect((x - w / 2 + 1, y + r * 0.05), (w - 2, r * 0.42), fill="#FFF8E8",
                     stroke=self.p["ink"], stroke_width=0.7))

    def culture_icon(self, g, x, y, r=7.5):
        """Little columned façade for museums/theatres/landmarks."""
        d = self.d
        self._disc(g, x, y, r, self.t["categories"]["civic"][1])
        ink = self.p["ink"]
        g.add(d.polygon([(x - r * 0.62, y - r * 0.18), (x, y - r * 0.62), (x + r * 0.62, y - r * 0.18)],
                        fill="#FFF8E8", stroke=ink, stroke_width=0.8, stroke_linejoin="round"))
        for dx in (-0.4, 0, 0.4):
            g.add(d.rect((x + dx * r - r * 0.08, y - r * 0.12), (r * 0.16, r * 0.55), fill="#FFF8E8"))
        g.add(d.rect((x - r * 0.62, y + r * 0.43), (r * 1.24, r * 0.14), fill="#FFF8E8"))

    def dot_icon(self, g, x, y, fill, r=5.2):
        g.add(self.d.circle((x, y), r, fill=self.p["pill"], stroke=self.p["ink"], stroke_width=2))
        g.add(self.d.circle((x, y), r * 0.46, fill=fill))


# ==========================================================================
# 6. Text helpers
# ==========================================================================
STREET_ABBR = [
    (r"^Avenue of the Americas$", "6th Avenue"), (r"^West (?=\d)", "W "), (r"^East (?=\d)", "E "),
    (r" Street$", " St"), (r" Avenue South$", " Ave S"), (r" Avenue$", " Ave"), (r" Road$", " Rd"),
    (r" Place$", " Pl"), (r" Lane$", " Ln"), (r" Boulevard$", " Blvd"), (r" Square West$", " Sq W"),
    (r" Square East$", " Sq E"), (r" Square North$", " Sq N"), (r" Square South$", " Sq S"),
    (r"^Boulevard ", "Bd "), (r"^Avenue ", "Av. "),
]


def abbreviate_street(name: str) -> str:
    n = name
    for pat, rep in STREET_ABBR:
        n = re.sub(pat, rep, n)
    return n.upper()


def shorten_station(name: str) -> str:
    n = re.sub(r"\bStreet\b", "St", name)
    n = re.sub(r"\bSquare\b", "Sq", n)
    n = re.sub(r"\bAvenue\b", "Av", n)
    n = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", n)
    n = re.sub(r"\s*(Underground )?Station$", "", n)
    return n.replace(" - ", "–").replace("-", "–")


def parse_routes(v) -> list[str]:
    v = s(v)
    if not v:
        return []
    toks = []
    for t in re.split(r"[;,\s]+", v):
        t = t.strip().upper()
        if t and len(t) <= 2 and t not in toks:
            toks.append(t)
    order = "123456ACEBDFMGJZLNQRWS7"
    return sorted(toks, key=lambda t: order.find(t[0]) if t[0] in order else 99)


def fit_text(text: str, role: str, size: float, max_w: float, spacing=0.0):
    while size > 8 and TM.width(role, size, text, spacing) > max_w:
        size -= 1
    return size


# ==========================================================================
# 7. Build
# ==========================================================================
@dataclass
class Options:
    width_px: int = 2400
    pad_m: float = 30.0
    theme: str = "primary-bright"
    rotate: str = "auto"
    n_landmarks: int = 14
    n_stores: int = 8
    highlights: list = field(default_factory=list)
    make_png: bool = True
    enrich: bool = True
    cache_dir: Path = HERE / "cache"


def build_map(area: Area, data, svg_path: Path, opt: Options) -> tuple[Path, Path | None]:
    theme = THEMES[opt.theme]
    P = theme["palette"]
    CAT = theme["categories"]
    wob = make_wobble(theme["wobble"])

    origin = gpd.GeoSeries([Point(area.center[1], area.center[0])], crs=4326).to_crs(area.utm).iloc[0]

    # ---- grid orientation ----
    streets_raw = data["streets"].to_crs(area.utm)
    if opt.rotate == "auto":
        rot, strength = dominant_rotation(streets_raw, origin, min(area.fetch_dist, 700))
        if strength < 0.30 or abs(rot) < 3:
            log.info("Street grid strength %.2f, offset %.1f° → keeping north-up", strength, rot)
            rot = 0.0
        else:
            log.info("Street grid strength %.2f → rotating %.1f° to square the grid", strength, rot)
    elif opt.rotate == "none":
        rot = 0.0
    else:
        rot = float(opt.rotate)

    # ---- frame ----
    if area.polygon_m is not None:
        pr = affinity.rotate(area.polygon_m, rot, origin=origin) if rot else area.polygon_m
        x0, y0, x1, y1 = pr.bounds
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        hw, hh = max((x1 - x0) / 2 + opt.pad_m, 260), max((y1 - y0) / 2 + opt.pad_m, 200)
        hw, hh = min(hw, 1100), min(hh, 1100)
        frame = Frame(rot, origin, cx - hw, cy - hh, cx + hw, cy + hh)
    else:
        frame = Frame(rot, origin, origin.x - area.half_w, origin.y - area.half_h,
                      origin.x + area.half_w, origin.y + area.half_h)
    fbox = frame.box
    clip_box = fbox.buffer(40, join_style="mitre")

    L = {k: to_frame(v, area.utm, rot, origin) for k, v in data.items()}

    def clip(gdf):
        return gdf if gdf.empty else gdf[gdf.intersects(clip_box)]

    bld = clip(L["buildings"])
    bld = bld[bld.geometry.geom_type.isin(["Polygon", "MultiPolygon"])] if not bld.empty else bld
    streets, areas, pois, trees = (clip(L[k]) for k in ("streets", "areas", "pois", "trees"))
    log.info("In frame: %d buildings, %d street features, %d areas, %d POIs, %d trees",
             len(bld), len(streets), len(areas), len(pois), len(trees))

    # ---- canvas ----
    mw_m, mh_m = frame.xmax - frame.xmin, frame.ymax - frame.ymin
    k = opt.width_px / mw_m
    map_w, map_h = opt.width_px, mh_m * k
    side, top, bottom = 70, 120, 160
    W, H = map_w + 2 * side, map_h + top + bottom
    cv = Canvas(frame, k, side, top)
    map_rect = (side, top, side + map_w, top + map_h)
    inner = (map_rect[0] + 8, map_rect[1] + 8, map_rect[2] - 8, map_rect[3] - 8)
    log.info("Frame %.0f × %.0f m → canvas %.0f × %.0f px (%.2f px/m), theme=%s",
             mw_m, mh_m, W, H, k, opt.theme)

    dwg = svgwrite.Drawing(str(svg_path), size=(f"{W:.0f}px", f"{H:.0f}px"), profile="full", debug=False)
    dwg.viewbox(0, 0, round(W), round(H))
    dwg.set_desc(title=f"{area.label} — illustrated map",
                 desc="Schematic map generated from OpenStreetMap data (© OpenStreetMap contributors, ODbL).")
    pnt = Painter(dwg, theme)

    clip_el = dwg.defs.add(dwg.clipPath(id="mapclip"))
    clip_el.add(dwg.rect(map_rect[:2], (map_w, map_h), rx=22, ry=22))
    pat = dwg.defs.add(dwg.pattern(id="cobble", size=(14, 14), patternUnits="userSpaceOnUse"))
    pat.add(dwg.rect((0, 0), (14, 14), fill=P["plaza"]))
    pat.add(dwg.circle((3.5, 3.5), 1.5, fill=P["plaza_dot"]))
    pat.add(dwg.circle((10.5, 10.5), 1.5, fill=P["plaza_dot"]))

    dwg.add(dwg.rect((0, 0), (W, H), fill=P["paper"], id="paper"))
    mapg = dwg.add(dwg.g(id="map", clip_path="url(#mapclip)"))
    mapg.add(dwg.rect(map_rect[:2], (map_w, map_h), fill=P["ground"], id="ground"))

    # ---- area classification ----
    def tagv(df, key):
        return col(df, key).apply(lambda v: s(v) or "")

    if areas.empty:
        is_poly = pd.Series(dtype=bool)
        water_mask = green_mask = sub_mask = pd.Series(dtype=bool)
    else:
        is_poly = areas.geometry.geom_type.isin(["Polygon", "MultiPolygon"])
        leisure, landuse, natural = tagv(areas, "leisure"), tagv(areas, "landuse"), tagv(areas, "natural")
        waterway, water = tagv(areas, "waterway"), tagv(areas, "water")
        water_mask = is_poly & ((natural == "water") | (waterway.isin(["riverbank", "dock"])) | (water != ""))
        green_mask = is_poly & (leisure.isin(["park", "garden", "common"])
                                | landuse.isin(["grass", "village_green", "recreation_ground", "forest",
                                                "meadow", "cemetery", "allotments"])
                                | natural.isin(["wood", "scrub", "grassland"]))
        sub_mask = is_poly & leisure.isin(["playground", "dog_park", "pitch"])
    water_polys = areas[water_mask] if len(water_mask) else areas
    greens = areas[green_mask] if len(green_mask) else areas
    sub_green = areas[sub_mask] if len(sub_mask) else areas
    park_union = unary_union(list(greens.geometry)) if len(greens) else Polygon()

    # ---- water ----
    g_water = mapg.add(dwg.g(id="water"))
    water_geoms = [g.intersection(clip_box) for g in water_polys.geometry]
    if not areas.empty:
        wl = areas[areas.geometry.geom_type.isin(["LineString", "MultiLineString"])
                   & tagv(areas, "waterway").isin(["river", "canal"])]
        for _, row in wl.iterrows():
            wid = pd.to_numeric(s(row.get("width")), errors="coerce")
            wid = wid if wid and not math.isnan(wid) else (30 if s(row.get("waterway")) == "river" else 12)
            if s(row.get("tunnel")) or s(row.get("layer")) in ("-1", "-2"):
                continue
            water_geoms.append(row.geometry.intersection(clip_box).buffer(wid / 2))
    water_union = polys_only(unary_union(water_geoms)) if water_geoms else Polygon()
    if not water_union.is_empty:
        wg = wob(water_union, 1.2)
        g_water.add(dwg.path(d=cv.poly_d(wg), fill=P["water"], stroke=P["water_line"],
                             stroke_width=theme["park_w"], stroke_linejoin="round", fill_rule="evenodd"))
        # little wave strokes on a jittered grid
        step = 70 / k if k > 1 else 40
        wav = []
        wx0, wy0, wx1, wy1 = water_union.bounds
        for i, gx in enumerate(np.arange(wx0, wx1, step)):
            for gy in np.arange(wy0 + (i % 2) * step / 2, wy1, step):
                if water_union.buffer(-8).contains(Point(gx, gy)) and fbox.contains(Point(gx, gy)):
                    x, y = cv.xy(gx, gy)
                    wav.append(f"M{x - 9:.1f} {y:.1f}q4.5 -5 9 0t9 0")
        if wav:
            g_water.add(dwg.path(d="".join(wav), fill="none", stroke=P["water_wave"], stroke_width=2,
                                 stroke_linecap="round"))

    # ---- greens ----
    g_parks = mapg.add(dwg.g(id="parks"))
    for g in greens.geometry:
        g2 = wob(soften(g.intersection(clip_box), shrink=0.5, r=2.5), 1.3)
        if g2 is None or g2.is_empty:
            continue
        g_parks.add(dwg.path(d=cv.poly_d(g2), fill=P["park"], stroke=P["park_line"],
                             stroke_width=theme["park_w"], stroke_linejoin="round", fill_rule="evenodd"))
        innr = g2.buffer(-3.5, quad_segs=4)
        if not innr.is_empty and innr.area > 400:
            g_parks.add(dwg.path(d=cv.poly_d(innr), fill="none", stroke=P["park_light"], stroke_width=2.0,
                                 stroke_dasharray="2 6", stroke_linecap="round"))
    for g in sub_green.geometry:
        g2 = wob(soften(g.intersection(clip_box), shrink=0.4, r=1.5))
        if g2 is not None and not g2.is_empty:
            g_parks.add(dwg.path(d=cv.poly_d(g2), fill=P["park_light"], stroke=P["park_line"],
                                 stroke_width=1.4, stroke_linejoin="round"))

    # ---- streets ----
    hw = tagv(streets, "highway")
    s_poly = streets.geometry.geom_type.isin(["Polygon", "MultiPolygon"]) if not streets.empty else hw.astype(bool)
    s_line = streets.geometry.geom_type.isin(["LineString", "MultiLineString"]) if not streets.empty else hw.astype(bool)
    area_hw = tagv(streets, "area:highway")
    tunnel = tagv(streets, "tunnel")
    layer = pd.to_numeric(col(streets, "layer"), errors="coerce").fillna(0)
    plazas = streets[s_poly & (hw.isin(["pedestrian", "footway"]) | (area_hw != ""))]

    road_geoms, footpaths = [], []
    for idx, row in streets[s_line].iterrows():
        h = hw[idx]
        if tunnel[idx] in ("yes", "building_passage", "culvert") or layer[idx] < 0:
            continue
        if h in FOOTPATH_TYPES:
            if s(row.get("footway")) in ("sidewalk", "crossing", "traffic_island"):
                continue
            if not park_union.is_empty and row.geometry.intersects(park_union):
                footpaths.append(row.geometry.intersection(park_union.buffer(-1.0)))
            elif h == "pedestrian":
                road_geoms.append(row.geometry.buffer(STREET_WIDTHS["pedestrian"] / 2, quad_segs=6))
            continue
        w = street_width(h, row)
        if w > 0:
            road_geoms.append(row.geometry.buffer(w / 2, quad_segs=6))
    road_union = unary_union(road_geoms) if road_geoms else Polygon()
    road_union = road_union.buffer(2.5, quad_segs=6).buffer(-2.5, quad_segs=6).intersection(clip_box)

    g_paths = mapg.add(dwg.g(id="park-paths", fill="none", stroke_linecap="round", stroke_linejoin="round"))
    path_union = unary_union([p for p in footpaths if not p.is_empty]) if footpaths else None
    if path_union is not None and not path_union.is_empty:
        pw = 3.0 * k
        g_paths.add(dwg.path(d=cv.line_d(path_union), stroke=P["park_line"], stroke_width=pw + 2.2))
        g_paths.add(dwg.path(d=cv.line_d(path_union), stroke=P["path"], stroke_width=pw))

    g_streets = mapg.add(dwg.g(id="streets"))
    g_streets.add(dwg.path(d=cv.poly_d(wob(road_union, 1.2)), fill=P["street"], stroke=P["street_line"],
                           stroke_width=theme["street_w"], stroke_linejoin="round", fill_rule="evenodd"))
    lanes = mapg.add(dwg.g(id="lane-marks", fill="none", stroke=P["lane"], stroke_width=1.6,
                           stroke_dasharray="10 9", stroke_linecap="round"))
    for idx, row in streets[s_line & hw.isin(["primary", "secondary", "trunk"])].iterrows():
        if tunnel[idx] != "yes" and layer[idx] >= 0:
            lanes.add(dwg.path(d=cv.line_d(row.geometry.intersection(clip_box))))

    g_plaza = mapg.add(dwg.g(id="plazas"))
    for g in plazas.geometry:
        g = wob(polys_only(g.intersection(clip_box)))
        g_plaza.add(dwg.path(d=cv.poly_d(g), fill="url(#cobble)", stroke=P["street_line"],
                             stroke_width=theme["street_w"] * 0.85, stroke_linejoin="round", fill_rule="evenodd"))

    # ---- above-ground rail (railway=rail/subway/light_rail/tram) ----
    g_rail = mapg.add(dwg.g(id="rail", fill="none", stroke_linecap="butt"))
    if not pois.empty:
        rl = pois[pois.geometry.geom_type.isin(["LineString", "MultiLineString"])
                  & tagv(pois, "railway").isin(list(RAIL_LINES))]
        for _, row in rl.iterrows():
            if s(row.get("tunnel")) or (pd.to_numeric(s(row.get("layer")), errors="coerce") or 0) < 0:
                continue
            if s(row.get("service")) in ("yard", "siding", "spur"):
                continue
            d = cv.line_d(row.geometry.intersection(clip_box))
            if not d:
                continue
            if s(row.get("railway")) == "tram":
                g_rail.add(dwg.path(d=d, stroke=P["rail"], stroke_width=1.4, stroke_dasharray="6 4", opacity=0.6))
            else:
                g_rail.add(dwg.path(d=d, stroke=P["rail"], stroke_width=4.2))
                g_rail.add(dwg.path(d=d, stroke=P["paper"], stroke_width=1.6, stroke_dasharray="7 7"))

    # ---- buildings ----
    cats = classify_buildings(bld, pois) if not bld.empty else pd.Series(dtype=object)
    g_shadow = mapg.add(dwg.g(id="building-shadows", fill=P["shadow"], opacity=theme["shadow"],
                              transform="translate(2.6 2.6)"))
    g_bld = mapg.add(dwg.g(id="buildings", stroke=P["ink"], stroke_width=theme["ink_w"], stroke_linejoin="round"))
    by_cat = {c: g_bld.add(dwg.g(id=f"bld-{c}")) for c in CAT}
    tint = lambda i: ((zlib.crc32(str(i).encode()) % 1000) / 1000.0 - 0.5) * theme["tint"]
    n_drawn = 0
    for idx, geom in zip(bld.index, bld.geometry):
        if geom.area < 10:
            continue
        g = wob(soften(geom.intersection(clip_box), shrink=0.75, r=1.6), 0.9)
        if g is None or g.is_empty:
            continue
        d = cv.poly_d(g)
        if not d:
            continue
        cat = cats.get(idx, "residential")
        if theme["shadow"]:
            g_shadow.add(dwg.path(d=d))
        fill = lighten(CAT[cat][1], tint(idx))
        by_cat[cat].add(dwg.path(d=d, fill=fill, fill_rule="evenodd"))
        if theme["highlight"] and g.area > 120:
            hi = g.buffer(-2.2, quad_segs=3)
            if not hi.is_empty:
                by_cat[cat].add(dwg.path(d=cv.poly_d(affinity.translate(hi, -0.5, 0.5)),
                                         fill=lighten(fill, theme["highlight"]), stroke="none"))
        n_drawn += 1
    log.info("Drew %d buildings %s", n_drawn, cats.value_counts().to_dict() if len(cats) else {})

    # ---- trees ----
    g_trees = mapg.add(dwg.g(id="trees"))
    tr = max(2.6 * k, 3.0)
    tree_pts = [g for g in trees.geometry if g.geom_type == "Point" and fbox.buffer(5).contains(g)] \
        if not trees.empty else []
    if theme["shadow"]:
        for p in tree_pts:
            x, y = cv.pt(p)
            g_trees.add(dwg.circle((x + 1.8, y + 2.0), tr, fill=P["shadow"], opacity=theme["shadow"] * 0.9))
    for p in tree_pts:
        x, y = cv.pt(p)
        g_trees.add(dwg.circle((x, y), tr, fill=P["tree"], stroke=P["tree_line"], stroke_width=1.2))
        if theme["highlight"]:
            g_trees.add(dwg.circle((x - tr * 0.3, y - tr * 0.3), tr * 0.42, fill=P["tree_light"]))
    log.info("Drew %d trees", len(tree_pts))

    # ======================================================================
    # Labels
    # ======================================================================
    coll = Collider()
    g_icons = dwg.g(id="icons")
    g_leaders = dwg.g(id="leaders", stroke=P["ink"], stroke_width=1.6, fill="none", stroke_linecap="round")
    g_labels = dwg.g(id="callouts")

    # banner geometry first (reserved space)
    title = area.label
    t_sp = 5
    t_size = fit_text(title, "title", 40, map_w * 0.62, t_sp)
    tw = TM.width("title", t_size, title, t_sp)
    ban_w, ban_h = tw + 110, 66
    ban_x, ban_y = W / 2 - ban_w / 2, top - ban_h / 2 - 6
    coll.add((ban_x - 64, ban_y, ban_x + ban_w + 64, ban_y + ban_h + 18))

    poi_rows = []
    for idx, row in pois.iterrows():
        if row.geometry.geom_type in ("LineString", "MultiLineString"):
            continue
        a = anchor_point(row.geometry)
        if fbox.contains(a):
            poi_rows.append((idx, row, a))

    # -- transit: stations (grouped by name), entrances, bus/tram stops --
    stations = {}
    entrances, stops = [], []
    for idx, row, a in poi_rows:
        rw, ptr = s(row.get("railway")), s(row.get("public_transport"))
        if rw == "subway_entrance":
            entrances.append(a)
        elif s(row.get("highway")) == "bus_stop" or rw == "tram_stop":
            stops.append(a)
        elif rw in ("station", "halt") or ptr == "station":
            if s(row.get("station")) in ("bus", "coach") or s(row.get("bus")) == "yes" and not rw:
                continue
            nm = s(row.get("name"))
            if not nm:
                continue
            key = re.sub(r"[^a-z0-9]", "", slugify(nm))
            st = stations.setdefault(key, dict(name=nm, anchors=[], routes=[], nyc=False, idx=idx, row=row))
            st["anchors"].append(a)
            net = (s(row.get("network")) or "") + " " + (s(row.get("operator")) or "")
            if re.search(r"NYC Subway|MTA|New York City Transit", net):
                st["nyc"] = True
            st["routes"] += parse_routes(row.get("route_ref"))

    # merge differently-named nodes of one interchange complex (e.g. "Union Square" +
    # "14th Street–Union Square"): cluster groups whose nodes lie within 180 m
    merged_st: list[dict] = []
    for st in sorted(stations.values(), key=lambda st: -len(st["name"])):
        for m in merged_st:
            if min(p.distance(q) for p in st["anchors"] for q in m["anchors"]) < 180:
                m["anchors"] += st["anchors"]; m["routes"] += st["routes"]; m["nyc"] |= st["nyc"]
                m["aliases"].append(st["name"])
                break
        else:
            merged_st.append(dict(st, aliases=[st["name"]]))

    labels: list[Label] = []
    used = set()
    for st in sorted(merged_st,key=lambda st: min(p.distance(origin) for p in st["anchors"]))[:5]:
        mx = np.mean([p.x for p in st["anchors"]]); my = np.mean([p.y for p in st["anchors"]])
        a = min(st["anchors"], key=lambda p: (p.x - mx) ** 2 + (p.y - my) ** 2)
        routes = parse_routes(";".join(st["routes"])) if st["nyc"] else []
        labels.append(Label(shorten_station(st["name"]), cv.pt(a), "transit", 0, "transit", routes, 99,
                            info=feature_info(st["idx"], st["row"], "transit")))
        used.update(slugify(n) for n in st["aliases"])
        log.info("  station  %-34s %s", st["name"], "".join(routes))

    # -- landmark candidates from POIs, named buildings, parks, plazas, markets --
    cands = []  # (score, name, style, icon, anchor, cat)
    for idx, row, a in poi_rows:
        nm = s(row.get("name"))
        cat = poi_category(row)
        if not nm or cat in (None, "transit"):
            continue
        if s(row.get("historic")) in ("district", "boundary_stone") or s(row.get("boundary")):
            continue  # area-scale features don't have a meaningful pin
        sc = landmark_score(row, "poi")
        amen, tour = s(row.get("amenity")), s(row.get("tourism"))
        if amen == "marketplace":
            style, icon = "retail", "market"
        elif s(row.get("historic")) in ("memorial", "monument", "statue") or s(row.get("memorial")) \
                or tour == "artwork":
            style, icon = "statue", "statue"
        elif amen in ("theatre", "arts_centre", "concert_hall", "cinema") or tour in ("museum", "gallery") \
                or s(row.get("historic")):
            style, icon = "civic", "culture"
        else:
            style, icon = cat, "dot"
        ftype = (s(row.get("amenity")) or s(row.get("tourism")) or ("historic" if s(row.get("historic")) else None)
                 or ("shop" if s(row.get("shop")) else "other"))
        cands.append([sc, nm, style, icon, a, cat, ftype, feature_info(idx, row, cat)])
    if not bld.empty:
        for idx, row in bld[col(bld, "name").notna()].iterrows():
            nm = s(row.get("name"))
            a = anchor_point(row.geometry)
            if not nm or not fbox.contains(a):
                continue
            sc = landmark_score(row, "building") + 0.3
            if sc < 1.0:
                continue
            cat = cats.get(idx, "residential")
            cands.append([sc, nm, cat, "culture" if cat == "civic" else "dot", a, cat,
                          s(row.get("amenity")) or s(row.get("tourism")) or f"bld:{s(row.get('building'))}",
                          feature_info(idx, row, cat)])
    for gdf, kind in ((greens, "park"), (plazas, "plaza")):
        for idx, row in gdf.iterrows():
            nm = s(row.get("name"))
            if not nm:
                continue
            g = row.geometry.intersection(fbox)
            if g.is_empty or g.area < 1500:
                continue
            a = anchor_point(g)
            cands.append([landmark_score(row, kind, g.area), nm, "park" if kind == "park" else "plaza",
                          None, a, "civic", kind, feature_info(idx, row, kind)])
    if not areas.empty:
        mk = areas[tagv(areas, "amenity") == "marketplace"]
        for idx, row in mk.iterrows():
            nm = s(row.get("name"))
            a = anchor_point(row.geometry)
            if nm and fbox.contains(a):
                cands.append([landmark_score(row, "poi"), nm, "retail", "market", a, "retail", "marketplace",
                              feature_info(idx, row, "retail")])

    # forced highlights
    for pat in opt.highlights:
        rx = re.compile(pat, re.I)
        for c in cands:
            if rx.search(c[1]):
                c[0] += 100
    cands.sort(key=lambda c: -c[0])

    best = {}
    for c in cands:
        key = slugify(c[1])
        if key in used:
            continue
        if key not in best:
            best[key] = c
    # greedy pick with diminishing returns per feature type, so a theatre district
    # doesn't turn into 14 theatre callouts
    pool = list(best.values())
    type_count: dict = {}
    top_n = []
    while pool and len(top_n) < opt.n_landmarks:
        def eff(c):
            return c[0] - 0.9 * type_count.get(c[6], 0)
        c = max(pool, key=eff)
        pool.remove(c)
        top_n.append(c)
        type_count[c[6]] = type_count.get(c[6], 0) + 1
    ranked = top_n + sorted(pool, key=lambda c: -c[0])
    for sc, nm, style, icon, a, cat, _t, info in top_n:
        labels.append(Label(nm, cv.pt(a), style, 0, icon, [], sc, info=info))
        used.add(slugify(nm))
    log.info("Top %d landmarks: %s", len(top_n), "; ".join(f"{c[1]} ({c[0]:.1f})" for c in top_n))

    # -- anchor-store callouts: the big-name shops people navigate by --
    BIG_FORMAT = {"department_store": 3.0, "mall": 3.0, "supermarket": 2.5, "electronics": 2.0, "books": 2.0,
                  "variety_store": 1.8, "shoes": 1.6, "clothes": 1.4, "sports": 1.4, "toys": 1.4,
                  "furniture": 1.4, "cosmetics": 1.2, "hardware": 1.2, "doityourself": 1.2}
    store_cands = []
    for idx, row, a in poi_rows:
        nm, shop = s(row.get("name")), s(row.get("shop"))
        if not nm or shop not in BIG_FORMAT or slugify(nm) in used:
            continue
        if not (s(row.get("brand:wikidata")) or s(row.get("wikidata"))):
            continue
        sc = BIG_FORMAT[shop] + (1.0 if (s(row.get("website")) or s(row.get("contact:website"))) else 0)
        sc -= a.distance(origin) / 2000.0  # nearer the centre wins ties
        if any(re.search(pat, nm, re.I) for pat in opt.highlights):
            sc += 100
        store_cands.append((sc, nm, a, idx, row))
    store_cands.sort(key=lambda c: -c[0])
    n_store, store_names = 0, []
    for sc, nm, a, idx, row in store_cands:
        if n_store >= opt.n_stores:
            break
        if slugify(nm) in used:
            continue
        # placed after landmarks (lower score), so they fill remaining room rather than displace them
        labels.append(Label(nm, cv.pt(a), "retail", 0, "dot", [], min(sc, 4.9), info=feature_info(idx, row, "retail")))
        used.add(slugify(nm))
        store_names.append(nm)
        n_store += 1
    log.info("Store callouts: %s", "; ".join(store_names) or "none")

    # -- small labels for remaining named businesses (capped by area) --
    area_km2 = mw_m * mh_m / 1e6
    max_small = int(max(14, min(90, area_km2 * 80)))
    rest = [c for c in ranked[opt.n_landmarks:] if c[5] in ("retail", "dining", "civic")
            and c[2] not in ("park", "plaza") and slugify(c[1]) not in used]
    for sc, nm, style, icon, a, cat, _t, info in rest:
        labels.append(Label(nm, cv.pt(a), cat, 1 if sc >= 1.5 else 2, "dot", [], sc, info=info))

    # ---- web export: every drawn label becomes a link + a feature record ----
    features: list[dict] = []

    def link(lb: Label):
        if lb.fid < 0:
            f = dict(lb.info)
            f.setdefault("name", lb.text)
            f.update(px=[round(lb.anchor[0], 1), round(lb.anchor[1], 1)], tier=lb.tier, style=lb.style,
                     _els=[])
            lb.fid = len(features)
            features.append(f)
        f = features[lb.fid]
        el = dwg.a(href=f.get("osm_url", "#"), target="_blank")
        el["class"] = "poi"
        el.attribs["data-fid"] = str(lb.fid)
        f["_els"].append(el)
        return el

    # ---- icons for the true positions (entrances, stops, tier-0 anchors) ----
    for a in entrances:
        x, y = cv.pt(a)
        r = (x - 6, y - 6, x + 6, y + 6)
        if coll.free(r, m=1, bounds=inner):
            pnt.transit_icon(g_icons, x, y, r=5.5)
            coll.add((x - 6.5, y - 6.5, x + 6.5, y + 6.5))
    n_bus = 0
    for a in stops:
        x, y = cv.pt(a)
        r = (x - 5, y - 5, x + 5, y + 5)
        if n_bus < 30 and coll.free(r, m=3, bounds=inner):
            pnt.bus_icon(g_icons, x, y)
            coll.add(r)
            n_bus += 1

    for lb in labels:
        if lb.tier:
            continue
        x, y = lb.anchor
        gi = g_icons.add(link(lb)) if lb.icon else g_icons
        if lb.icon == "statue":
            pnt.statue_icon(gi, x, y); lb.icon_r = 8
        elif lb.icon == "transit":
            pnt.transit_icon(gi, x, y, r=8); lb.icon_r = 9
        elif lb.icon == "market":
            pnt.market_icon(gi, x, y); lb.icon_r = 8
        elif lb.icon == "culture":
            pnt.culture_icon(gi, x, y); lb.icon_r = 8
        elif lb.icon == "dot":
            pnt.dot_icon(gi, x, y, CAT.get(lb.style, CAT["civic"])[1]); lb.icon_r = 6
        if lb.icon_r:
            coll.add((x - lb.icon_r, y - lb.icon_r, x + lb.icon_r, y + lb.icon_r))

    # ---- callout pills ----
    dirs = [(0, -1), (0.7, -0.7), (-0.7, -0.7), (1, 0), (-1, 0), (0.7, 0.7), (-0.7, 0.7), (0, 1),
            (0.92, -0.38), (-0.92, -0.38), (0.92, 0.38), (-0.92, 0.38), (0.38, -0.92), (-0.38, -0.92),
            (0.38, 0.92), (-0.38, 0.92)]

    def place_box(ax, ay, w, h, radii, r_icon):
        for rad in radii:
            for dx, dy in dirs:
                cx = ax + dx * (rad + r_icon + w / 2)
                cy = ay + dy * (rad + r_icon + h / 2)
                rect = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
                if coll.free(rect, m=3, bounds=inner):
                    return rect
        return None

    def pill_dims(lb):
        size = 19 if lb.style in ("park", "plaza") else 15
        txt = lb.text if len(lb.text) <= 34 else lb.text[:32] + "…"
        lb.text = txt
        w = TM.width("label", size, txt) + 26 + (len(lb.routes) * 19 + 6 if lb.routes else 0)
        return size, w, size + 15

    placed = []
    order = sorted([l for l in labels if l.tier == 0], key=lambda l: (l.style in ("park", "plaza"), -l.score))
    for lb in order:
        size, w, h = pill_dims(lb)
        ax, ay = lb.anchor
        if lb.style in ("park", "plaza"):
            rect = (ax - w / 2, ay - h / 2, ax + w / 2, ay + h / 2)
            leader = False
            if not coll.free(rect, m=2, bounds=inner):
                rect = place_box(ax, ay, w, h, [0, 12, 28, 50], 0)
                leader = rect is not None and not (rect[0] <= ax <= rect[2] and rect[1] <= ay <= rect[3])
        else:
            rect = place_box(ax, ay, w, h, [16, 28, 44, 64, 90, 120, 160, 210], lb.icon_r)
            leader = True
        if rect is None:
            log.info("  dropped callout (no room): %s", lb.text)
            continue
        coll.add(rect)
        placed.append((lb, rect, size, leader))

    for lb, rect, size, leader in placed:
        ax, ay = lb.anchor
        x0, y0, x1, y1 = rect
        if leader:
            if y0 < ay < y1:
                nx, ny = (x0 if ax < x0 else x1), min(max(ay, y0 + 8), y1 - 8)
            else:
                nx, ny = min(max(ax, x0 + 12), x1 - 12), (y0 if ay < y0 else y1)
            g_leaders.add(dwg.line((ax, ay), (nx, ny)))
        lg = g_labels.add(link(lb))
        if lb.style in ("park", "plaza"):
            fill = P["park_light"] if lb.style == "park" else P["plaza"]
        elif lb.style == "transit":
            fill = P["pill"]
        elif lb.style == "statue":
            fill = lighten(CAT["civic"][1], 0.45)
        else:
            fill = lighten(CAT.get(lb.style, CAT["civic"])[1], 0.35)
        h = y1 - y0
        if theme["shadow"]:
            lg.add(dwg.rect((x0 + 2.5, y0 + 3), (x1 - x0, h), rx=h / 2, fill=P["shadow"],
                                  opacity=theme["shadow"] + 0.02))
        lg.add(dwg.rect((x0, y0), (x1 - x0, h), rx=h / 2, fill=fill, stroke=P["ink"],
                              stroke_width=theme["pill_w"]))
        text_w = TM.width("label", size, lb.text)
        for el in pnt.text(x0 + 13 + text_w / 2, (y0 + y1) / 2 + size * 0.36, lb.text, "label", size, P["ink"]):
            lg.add(el)
        bx = x0 + 13 + text_w + 16.5
        for rt in lb.routes:
            bg = NYC_SUBWAY_COLORS.get(rt[0], "#555555")
            fg = "#222222" if bg == "#FCCC0A" else "#FFFFFF"
            lg.add(dwg.circle((bx, (y0 + y1) / 2), 8.5, fill=bg, stroke=P["ink"], stroke_width=0.8))
            for el in pnt.text(bx, (y0 + y1) / 2 + 4.2, rt, "label", 11.5, fg):
                lg.add(el)
            bx += 19

    # ---- street labels (straight runs only, between cross streets) ----
    g_slabels = dwg.g(id="street-labels")
    named = streets[s_line & hw.isin(list(LABEL_HIGHWAYS)) & col(streets, "name").notna()] \
        if not streets.empty else streets
    by_name: dict[str, list] = {}
    for idx, row in named.iterrows():
        if tunnel[idx] == "yes" or layer[idx] < 0:
            continue
        nm = s(row.get("name"))
        if nm:
            g = row.geometry.intersection(fbox.buffer(-4))
            if not g.is_empty:
                by_name.setdefault(nm, []).append(g)
    lines_by_name = {nm: unary_union(gs) for nm, gs in by_name.items()}
    rank_hw = {h: i for i, h in enumerate(["motorway", "trunk", "primary", "secondary", "tertiary",
                                             "residential", "unclassified", "living_street", "pedestrian"])}
    name_hw = {}
    for idx, row in named.iterrows():
        nm = s(row.get("name"))
        if nm:
            name_hw[nm] = min(name_hw.get(nm, 99), rank_hw.get(hw[idx], 50))
    st_size, st_sp = 12.5, 1.5
    n_street = 0
    for nm, geom in sorted(lines_by_name.items(), key=lambda kv: (name_hw.get(kv[0], 99), -kv[1].length)):
        if geom.length < 35:
            continue
        others = unary_union([g for n2, g in lines_by_name.items() if n2 != nm])
        merged = linemerge(geom) if geom.geom_type == "MultiLineString" else geom
        text = abbreviate_street(nm)
        tw_m = TM.width("street", st_size, text, st_sp) / k
        th_m = (st_size + 4) / k
        if tw_m > geom.length:
            continue
        done = []
        n_max = 2 if geom.length > 600 else 1
        for line in sorted(iter_lines(merged), key=lambda l: -l.length)[:3]:
            if line.length < tw_m + 6:
                continue
            for f_ in sorted(np.linspace(0.08, 0.92, 25), key=lambda f: abs(f - 0.5)):
                if len(done) >= n_max:
                    break
                dmid = f_ * line.length
                if dmid - tw_m / 2 < 0 or dmid + tw_m / 2 > line.length:
                    continue
                seg = substring(line, dmid - tw_m / 2 - 2, dmid + tw_m / 2 + 2)
                c = list(seg.coords)
                chord = LineString([c[0], c[-1]])
                if chord.length < 1 or seg.hausdorff_distance(chord) > th_m * 0.35:
                    continue  # too curvy for straight text
                p = line.interpolate(dmid)
                if any(p.distance(q) < 350 for q in done):
                    continue
                ang = math.degrees(math.atan2(c[-1][1] - c[0][1], c[-1][0] - c[0][0]))
                if ang > 90:
                    ang -= 180
                elif ang <= -90:
                    ang += 180
                rect_m = affinity.rotate(box(p.x - tw_m / 2 - 2, p.y - th_m / 2, p.x + tw_m / 2 + 2, p.y + th_m / 2),
                                         ang, origin=p)
                if not others.is_empty and rect_m.intersects(others):
                    continue
                if not fbox.buffer(-6).contains(rect_m):
                    continue
                bx0, by0, bx1, by1 = rect_m.bounds
                (px0, py1), (px1, py0) = cv.xy(bx0, by0), cv.xy(bx1, by1)
                rpx = (px0, py0, px1, py1)
                if not coll.free(rpx, m=2, bounds=inner):
                    continue
                coll.add(rpx)
                done.append(p)
                x, y = cv.pt(p)
                r_svg = -ang
                tx = x - math.sin(math.radians(r_svg)) * st_size * 0.36
                ty = y + math.cos(math.radians(r_svg)) * st_size * 0.36
                for el in pnt.text(tx, ty, text, "street", st_size, P["street_label"], spacing=st_sp,
                                   rotate=r_svg, halo=P["street"], halo_w=3):
                    g_slabels.add(el)
                n_street += 1

    # ---- small POI labels ----
    g_small = dwg.g(id="poi-labels")
    sm = 11.5
    n_small = 0
    def small_priority(l: Label) -> float:
        """Brand stores, big formats and anything with a website get first claim on labels."""
        i, b = l.info, 0.0
        if i.get("brand_wikidata") or i.get("brand"):
            b += 2.5
        if i.get("website"):
            b += 1.5
        if i.get("type") in ("Department store", "Supermarket", "Shopping centre", "Electronics store",
                             "Bookshop", "Shoe store", "Clothing store"):
            b += 1.5
        return -(l.score + b)

    # round-robin across categories so businesses aren't crowded out by landmark-scored
    # civic places; within a category prefer places that have a website to link to
    buckets: dict[str, list] = {}
    for lb in labels:
        if lb.tier > 0:
            buckets.setdefault(lb.style, []).append(lb)
    for v in buckets.values():
        v.sort(key=small_priority)
    small_order = []
    while any(buckets.values()):
        for key in ("dining", "retail", "civic", "dining", "retail"):
            if buckets.get(key):
                small_order.append(buckets[key].pop(0))
        for key in [k_ for k_ in buckets if k_ not in ("dining", "retail", "civic")]:
            if buckets[key]:
                small_order.append(buckets[key].pop(0))
    for lb in small_order:
        if n_small >= max_small:
            break
        x, y = lb.anchor
        dr = 3.6
        dot = (x - dr, y - dr, x + dr, y + dr)
        if not coll.free(dot, m=0.5, bounds=inner):
            continue
        text = lb.text if len(lb.text) <= 26 else lb.text[:24] + "…"
        tw_px = TM.width("small", sm, text)
        h = sm + 3
        for anchor_, tx, ty, rect in [
            ("start", x + 7, y + sm * 0.36, (x + 6, y - h / 2, x + 8 + tw_px, y + h / 2)),
            ("end", x - 7, y + sm * 0.36, (x - 8 - tw_px, y - h / 2, x - 6, y + h / 2)),
            ("middle", x, y - 8, (x - tw_px / 2 - 1, y - 8 - sm, x + tw_px / 2 + 1, y - 5)),
            ("middle", x, y + 8 + sm * 0.8, (x - tw_px / 2 - 1, y + 5, x + tw_px / 2 + 1, y + 9 + sm)),
        ]:
            if coll.free(rect, m=2, bounds=inner):
                coll.add(rect)
                coll.add(dot)
                cfill, cdark = CAT[lb.style][1], CAT[lb.style][2]
                g_icons.add(link(lb)).add(dwg.circle((x, y), dr, fill=cfill, stroke=P["ink"], stroke_width=1.3))
                lt = g_small.add(link(lb))
                for el in pnt.text(tx, ty, text, "small", sm, cdark if lb.tier == 2 else P["ink"],
                                   anchor=anchor_, halo=P["halo"], halo_w=3.2):
                    lt.add(el)
                n_small += 1
                break
    log.info("Placed %d callouts, %d street labels, %d small labels, %d bus/tram stops",
             len(placed), n_street, n_small, n_bus)

    # ---- store pins (web version only): every other named shop / restaurant ----
    g_pins = dwg.g(id="store-pins")
    near: dict[str, list] = {}
    for f in features:
        near.setdefault(slugify(f.get("name", "")), []).append(tuple(f["px"]))
    n_pins = 0
    for idx, row, a in poi_rows:
        cat = poi_category(row)
        nm = s(row.get("name"))
        if not nm or cat not in ("retail", "dining"):
            continue
        x, y = cv.pt(a)
        if not (inner[0] < x < inner[2] and inner[1] < y < inner[3]):
            continue
        key = slugify(nm)
        if any(math.hypot(x - px, y - py) < 60 for px, py in near.get(key, [])):
            continue  # same place already labelled (or mapped twice, e.g. node + building)
        near.setdefault(key, []).append((x, y))
        info = feature_info(idx, row, cat)
        pc = info.get("cat", cat)
        lb = Label(nm, (x, y), pc, 3, "pin", [], 0.0, info=info)
        el = g_pins.add(link(lb))
        el["class"] = "poi pin"
        el.add(dwg.circle((round(x, 1), round(y, 1)), 4.0, fill=CAT[pc][2], stroke="#FFFFFF", stroke_width=1.4))
        el.add(dwg.circle((round(x, 1), round(y, 1)), 1.5, fill="#FFFFFF"))
        n_pins += 1
    log.info("Added %d clickable store pins for the web version", n_pins)

    mapg.add(g_pins)
    mapg.add(g_icons)
    for g in (g_slabels, g_small, g_leaders, g_labels):
        dwg.add(g)

    # ---- decorative frame ----
    gf = dwg.add(dwg.g(id="frame", fill="none", stroke=P["ink"]))
    gf.add(dwg.rect(map_rect[:2], (map_w, map_h), rx=22, ry=22, stroke_width=4.5))
    gf.add(dwg.rect((map_rect[0] - 11, map_rect[1] - 11), (map_w + 22, map_h + 22), rx=30, ry=30, stroke_width=1.6))
    gf.add(dwg.rect((map_rect[0] - 17, map_rect[1] - 17), (map_w + 34, map_h + 34), rx=34, ry=34,
                    stroke_width=1.0, stroke_dasharray="3 5", stroke=P["ink_soft"]))
    for cx, cy in [(map_rect[0] - 11, map_rect[1] - 11), (map_rect[2] + 11, map_rect[1] - 11),
                   (map_rect[0] - 11, map_rect[3] + 11), (map_rect[2] + 11, map_rect[3] + 11)]:
        gf.add(dwg.circle((cx, cy), 7, fill=P["ribbon"], stroke_width=1.6))
        gf.add(dwg.circle((cx, cy), 2.5, fill=P["ribbon_text"], stroke="none"))

    # ---- ribbon banner with the place name ----
    gr = dwg.add(dwg.g(id="ribbon-banner", stroke=P["ink"], stroke_width=2.2, stroke_linejoin="round"))
    tail_w, drop, notch = 62, 16, 18
    for sgn in (-1, 1):
        ex = ban_x if sgn < 0 else ban_x + ban_w
        outer = ex + sgn * tail_w
        ty0, ty1 = ban_y + drop, ban_y + ban_h + drop
        gr.add(dwg.polygon([(ex, ty0), (outer, ty0), (outer - sgn * notch, (ty0 + ty1) / 2), (outer, ty1), (ex, ty1)],
                           fill=P["ribbon_dark"]))
        fx = ex + sgn * 22
        gr.add(dwg.polygon([(ex, ban_y + ban_h), (fx, ban_y + ban_h + drop), (fx, ban_y + ban_h)], fill=P["ribbon_fold"]))
    if theme["shadow"]:
        gr.add(dwg.rect((ban_x + 3, ban_y + 5), (ban_w, ban_h), fill=P["shadow"], opacity=0.3, stroke="none"))
    gr.add(dwg.rect((ban_x, ban_y), (ban_w, ban_h), fill=P["ribbon"]))
    gr.add(dwg.rect((ban_x + 7, ban_y + 7), (ban_w - 14, ban_h - 14), fill="none", stroke=P["ribbon_text"],
                    stroke_width=1.3, stroke_dasharray="6 4"))
    for el in pnt.text(W / 2, ban_y + ban_h / 2 + t_size * 0.36, title, "title", t_size, P["ribbon_text"],
                       spacing=t_sp):
        el["stroke"] = "none"
        gr.add(el)

    # ---- footer: legend, scale bar, compass, credits ----
    gl = dwg.add(dwg.g(id="legend"))
    fy = map_rect[3] + 50
    lx = map_rect[0] + 6
    items = [(v[0], v[1]) for v in CAT.values()] + [("Parks", P["park"]), ("Plazas", P["plaza"])]
    if water_union.intersection(fbox).area > 300:
        items.append(("Water", P["water"]))
    for lbl, fill in items:
        if theme["shadow"]:
            gl.add(dwg.rect((lx + 2, fy + 2), (22, 16), rx=5, fill=P["shadow"], opacity=0.3))
        gl.add(dwg.rect((lx, fy), (22, 16), rx=5, fill=fill, stroke=P["ink"], stroke_width=1.6))
        for el in pnt.text(lx + 30, fy + 13, lbl, "small", 14, P["ink"], anchor="start"):
            gl.add(el)
        lx += 30 + TM.width("small", 14, lbl) + 24
    ly2, lx = fy + 42, map_rect[0] + 17
    icon_items = [(lambda x, y: pnt.transit_icon(gl, x, y, r=8), "Rail / metro"),
                  (lambda x, y: pnt.bus_icon(gl, x, y, r=6), "Bus / tram stop"),
                  (lambda x, y: pnt.culture_icon(gl, x, y), "Culture & landmarks"),
                  (lambda x, y: pnt.statue_icon(gl, x, y), "Statue / memorial"),
                  (lambda x, y: pnt.market_icon(gl, x, y), "Market"),
                  (lambda x, y: gl.add(dwg.circle((x, y), 5, fill=P["tree"], stroke=P["tree_line"],
                                                  stroke_width=1.2)), "Tree")]
    for draw, lbl in icon_items:
        draw(lx, ly2)
        for el in pnt.text(lx + 15, ly2 + 5, lbl, "small", 14, P["ink"], anchor="start"):
            gl.add(el)
        lx += 15 + TM.width("small", 14, lbl) + 32

    gs = dwg.add(dwg.g(id="scale"))
    unit = 100 if k > 0.9 else 200
    sx1 = map_rect[2] - 150
    sx0 = sx1 - unit * k
    sy = fy + 4
    for i in range(4):
        gs.add(dwg.rect((sx0 + i * unit / 4 * k, sy), (unit / 4 * k, 9), fill=P["ink"] if i % 2 == 0 else P["pill"],
                        stroke=P["ink"], stroke_width=1.4))
    for el in pnt.text(sx0, sy + 27, "0", "small", 12, P["ink"]) + pnt.text(sx1, sy + 27, f"{unit} m", "small", 12, P["ink"]):
        gs.add(el)
    ft = 0.3048 * (500 if unit == 100 else 1000)
    gs.add(dwg.line((sx0, sy + 38), (sx0 + ft * k, sy + 38), stroke=P["ink"], stroke_width=2))
    for el in pnt.text(sx0 + ft * k / 2, sy + 54, f"{500 if unit == 100 else 1000} ft", "small", 12, P["ink"]):
        gs.add(el)

    gc = dwg.add(dwg.g(id="compass"))
    cx, cy = map_rect[2] - 60, map_rect[3] + 74
    gc.add(dwg.circle((cx, cy), 34, fill=P["pill"], stroke=P["ink"], stroke_width=2))
    gc.add(dwg.circle((cx, cy), 28, fill="none", stroke=P["ink_soft"], stroke_width=1, stroke_dasharray="2 3"))
    needle = dwg.g(transform=f"rotate({-rot:.1f} {cx} {cy})")
    needle.add(dwg.polygon([(cx, cy - 27), (cx + 8, cy), (cx, cy + 4), (cx - 8, cy)], fill=P["ribbon"],
                           stroke=P["ink"], stroke_width=1.4, stroke_linejoin="round"))
    needle.add(dwg.polygon([(cx, cy + 27), (cx + 8, cy), (cx, cy - 4), (cx - 8, cy)], fill=P["pill"],
                           stroke=P["ink"], stroke_width=1.4, stroke_linejoin="round"))
    for el in pnt.text(cx, cy - 31, "N", "label", 13, P["ink"], halo=P["pill"]):
        needle.add(el)
    gc.add(needle)

    credit = "Map data © OpenStreetMap contributors (ODbL)"
    if rot:
        credit += f" · view rotated {abs(rot):.0f}° to square the street grid"
    for el in pnt.text(W / 2, H - 16, credit, "small", 12, P["ink_soft"]):
        dwg.add(el)

    # real-world coordinates for every exported feature (undo rotation, back to WGS84)
    if features:
        pts = []
        for f in features:
            px, py = f["px"]
            p = Point(frame.xmin + (px - cv.ox) / k, frame.ymax - (py - cv.oy) / k)
            pts.append(affinity.rotate(p, -rot, origin=origin) if rot else p)
        ll = gpd.GeoSeries(pts, crs=area.utm).to_crs(4326)
        for f, p in zip(features, ll):
            f["lat"], f["lon"] = round(p.y, 6), round(p.x, 6)
    if opt.enrich and features:
        enrich_features(features, opt.cache_dir)
    for f in features:
        f["link"] = f.get("website") or f.get("wikipedia_url") or f.get("osm_url") or "#"
        for el in f.pop("_els"):
            el["xlink:href"] = f["link"]
    log.info("Linked %d features (%d to their own website)", len(features),
             sum(1 for f in features if f.get("website")))
    meta = dict(title=area.label, width=round(W), height=round(H), map_rect=[round(v, 1) for v in map_rect],
                theme=opt.theme, palette=P, categories={k_: list(v) for k_, v in CAT.items()})

    svg_path.parent.mkdir(parents=True, exist_ok=True)
    # print SVG/PNG without the hundreds of store pins; the web page gets them
    pin_pos = mapg.elements.index(g_pins)
    mapg.elements.remove(g_pins)
    dwg.save(pretty=False)
    log.info("Wrote %s (%.0f KB)", svg_path, svg_path.stat().st_size / 1024)
    mapg.elements.insert(pin_pos, g_pins)
    meta["web_svg"] = dwg.tostring()
    mapg.elements.remove(g_pins)

    png_path = None
    if opt.make_png:
        import cairosvg
        png_path = svg_path.with_suffix(".png")
        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), output_width=round(W * 2),
                         output_height=round(H * 2), background_color=P["paper"])
        log.info("Wrote %s (%.1f MB, %d×%d px)", png_path, png_path.stat().st_size / 1e6, round(W * 2), round(H * 2))
    return svg_path, png_path, features, meta


# ==========================================================================
# CLI
# ==========================================================================
def ensure_cairo() -> bool:
    """cairocffi must find libcairo; on macOS re-exec with Homebrew's lib path if needed."""
    try:
        import cairosvg  # noqa: F401
        return True
    except OSError:
        for brew in ("/opt/homebrew/lib", "/usr/local/lib"):
            if sys.platform == "darwin" and Path(brew, "libcairo.2.dylib").exists() \
                    and os.environ.get("_SCHEMATIC_REEXEC") != "1":
                env = dict(os.environ, DYLD_FALLBACK_LIBRARY_PATH=brew, _SCHEMATIC_REEXEC="1")
                os.execve(sys.executable, [sys.executable] + sys.argv, env)
        log.warning("cairosvg/libcairo unavailable — skipping PNG (macOS: brew install cairo)")
        return False


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        prog="schematic_map.py",
        description="Illustrated schematic tourist maps from OpenStreetMap, for anywhere.",
        epilog=__doc__.split("Pipeline")[0].split("Examples", 1)[1] if "Examples" in __doc__ else None,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--place", help='geocodable place, e.g. "Covent Garden, London, UK"')
    where.add_argument("--point", help="LAT,LON centre, e.g. 51.5117,-0.1240 (use with --radius)")
    ap.add_argument("--radius", type=float, default=None,
                    help="metres from centre to the top/bottom edge (default 320; forces "
                         "centre+radius framing even when --place has a boundary)")
    ap.add_argument("--aspect", type=float, default=1.5, help="frame width/height for radius mode (default 1.5)")
    ap.add_argument("--output", type=Path, default=None,
                    help="output path; .svg and .png are written side by side (default output/{place_slug}.svg)")
    ap.add_argument("--theme", choices=sorted(THEMES), default="primary-bright")
    ap.add_argument("--title", default=None, help="banner text (default derived from the place)")
    ap.add_argument("--landmarks", type=int, default=14, help="number of top landmark callouts (default 14)")
    ap.add_argument("--stores", type=int, default=8,
                    help="number of big-name store callouts (department stores, supermarkets…; default 8)")
    ap.add_argument("--highlight", action="append", default=[], metavar="REGEX",
                    help="force a named feature into the callouts (repeatable)")
    ap.add_argument("--rotate", default="auto", help="'auto' (square up grids), 'none', or degrees CCW")
    ap.add_argument("--width", type=int, default=2400, help="map area width in px (default 2400)")
    ap.add_argument("--cache-dir", type=Path, default=HERE / "cache")
    ap.add_argument("--refresh", action="store_true", help="re-download OSM data")
    ap.add_argument("--no-png", action="store_true")
    ap.add_argument("--no-html", action="store_true", help="skip the interactive web page")
    ap.add_argument("--no-wiki", action="store_true",
                    help="skip Wikidata/Wikipedia lookups (links then come from OSM tags only)")
    ap.add_argument("--open", action="store_true", help="open the outputs when done (macOS)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    if args.radius is not None and args.radius <= 0:
        ap.error("--radius must be positive")
    if not 1 <= args.landmarks <= 40:
        ap.error("--landmarks must be between 1 and 40")
    return args


def main(argv=None):
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    make_png = not args.no_png and ensure_cairo()

    area = resolve_area(args.place, args.point, args.radius, args.aspect, args.title)
    if args.output:
        out = args.output if args.output.suffix.lower() == ".svg" else args.output.with_suffix(".svg")
    else:
        out = HERE / "output" / f"{area.slug}.svg"

    data = load_osm(area, args.cache_dir, args.refresh)
    opt = Options(width_px=args.width, theme=args.theme, rotate=args.rotate, n_landmarks=args.landmarks, n_stores=args.stores,
                  highlights=args.highlight, make_png=make_png, enrich=not args.no_wiki,
                  cache_dir=args.cache_dir)
    svg, png, features, meta = build_map(area, data, out, opt)
    page = None
    if not args.no_html:
        from map_site import write_site
        page = write_site(svg, features, meta, svg.with_suffix(".html"))
        log.info("Wrote %s (%.1f MB, %d places)", page, page.stat().st_size / 1e6, len(features))
    if args.open and sys.platform == "darwin":
        subprocess.run(["open", str(page or svg)] + ([str(png)] if png else []), check=False)
    for f_ in (svg, png, page):
        if f_:
            print(f_)


if __name__ == "__main__":
    main()
