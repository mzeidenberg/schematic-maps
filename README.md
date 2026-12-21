# schematic-maps

Illustrated, storybook-style schematic tourist maps for any neighbourhood in the world, built from
real OpenStreetMap data. Each run produces a print-ready SVG and PNG plus a self-contained
interactive web page: click any landmark, shop or restaurant for hours, a short description and a
link to its website.

**Live examples:** <https://mzeidenberg.github.io/schematic-maps/>

- [Union Square, Manhattan](https://mzeidenberg.github.io/schematic-maps/maps/union_square_manhattan_ny.html)
- [Covent Garden, London](https://mzeidenberg.github.io/schematic-maps/maps/covent_garden_london_uk.html)

## Usage

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt   # PNG output also needs libcairo
.venv/bin/python schematic_map.py --place "Covent Garden, London, UK"
.venv/bin/python schematic_map.py --point 48.8867,2.3431 --radius 350 --theme pastel-storybook
```

Outputs go to `output/{place_slug}.svg|.png|.html`.

| Option | Purpose |
|---|---|
| `--place` / `--point LAT,LON --radius M` | Where to map (geocoded name, or centre + radius) |
| `--theme` | `primary-bright` (default), `primary-light`, `vintage-souvenir`, `pastel-storybook`, `minimal-ink` |
| `--landmarks N`, `--stores N` | How many landmark / big-name store callouts |
| `--highlight REGEX` | Force a named place into the callouts (repeatable) |
| `--rotate auto\|none\|DEG` | Square up street grids (auto) or keep north-up |
| `--no-html`, `--no-wiki`, `--no-png` | Skip outputs / Wikipedia lookups |
| `--output PATH`, `--title TEXT`, `--refresh` | Output path, banner text, re-download OSM data |

## How it works

1. Geocodes the place (Nominatim) and fetches buildings, streets, parks, water, POIs, transit and
   trees from Overpass via `osmnx` (with mirror rotation and a local cache).
2. Projects to the local UTM zone, detects the dominant street-grid angle and rotates to square it.
3. Softens geometry with Shapely for a hand-drawn look, colours buildings by use, ranks landmarks
   from tag evidence (Wikidata/Wikipedia, heritage, museums, theatres, markets…) and places labels
   with collision avoidance.
4. Looks up Wikidata/Wikipedia for landmark descriptions and brand websites, then writes the SVG,
   PNG and interactive HTML (`map_site.py`).

## Credits

Map data © OpenStreetMap contributors, [ODbL](https://www.openstreetmap.org/copyright).
Descriptions from Wikipedia (CC BY-SA) and Wikidata (CC0).
