from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
PACKAGE_DIR = ROOT / "src" / "fifteen_minute_city"

PATH_OSM_MAPS = PACKAGE_DIR / "core/outputs"
ANALYSIS_VERSION = "population-grid-v1"

SERVICE_CATEGORIES: dict[str, list[tuple[str, str]]] = {
    "health": [
        ("amenity", "hospital"),
        ("amenity", "clinic"),
        ("amenity", "doctors"),
        ("amenity", "pharmacy"),
        ("healthcare", "hospital"),
        ("healthcare", "clinic"),
    ],
    "education": [
        ("amenity", "kindergarten"),
        ("amenity", "school"),
    ],
    "food": [
        ("amenity", "restaurant"),
        ("amenity", "fast_food"),
        ("amenity", "cafe"),
        ("amenity", "bar"),
        ("amenity", "pub"),
        ("shop", "supermarket"),
        ("shop", "convenience"),
        ("shop", "bakery"),
        ("shop", "greengrocer"),
        ("shop", "butcher"),
        ("shop", "seafood"),
        ("shop", "deli"),
        ("amenity", "marketplace"),
    ],
    "culture": [
        ("amenity", "library"),
        ("amenity", "cinema"),
        ("tourism", "museum"),
        ("amenity", "theatre"),
        ("amenity", "arts_centre"),
        ("amenity", "community_centre"),
        ("tourism", "gallery"),
        ("amenity", "planetarium"),
    ],
}
