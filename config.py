"""
config.py - Central configuration for the Logo Similarity project.
"""

import os

##
# Paths
##
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PARQUET_PATH = os.path.join(BASE_DIR, "logos.snappy.parquet")
LOGOS_DIR = os.path.join(BASE_DIR, "logos")
RESULTS_DIR = os.path.join(BASE_DIR, "results")
EXTRACTION_RESULTS_PATH = os.path.join(RESULTS_DIR, "extraction_results.json")
HASHES_PATH = os.path.join(RESULTS_DIR, "hashes.json")
GROUPS_JSON_PATH = os.path.join(RESULTS_DIR, "groups.json")
GROUPS_CSV_PATH = os.path.join(RESULTS_DIR, "groups.csv")

##
# Logo extraction settings
##
MAX_CONCURRENCY = 50          # simultaneous HTTP connections
REQUEST_TIMEOUT = 15          # seconds per request
LOGO_SIZE = (128, 128)        # normalised output size (width, height)
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

# Google Favicon API (last-resort fallback)
GOOGLE_FAVICON_URL = "https://www.google.com/s2/favicons?domain={domain}&sz=128"

##
# Perceptual hashing
##
HASH_SIZE = 16                # produces 16x16 = 256-bit hashes (more precision)

##
# Similarity / grouping
##
SIMILARITY_THRESHOLD = 14     # max Hamming distance to consider two logos "similar"
BUCKET_PREFIX_BITS = 16       # first N bits of pHash used for bucket indexing
