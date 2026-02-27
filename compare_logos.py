"""
compare_logos.py - Stage 2: Compute perceptual hashes for all extracted logos.

Uses three complementary hash algorithms from the `imagehash` library:
  - pHash  (DCT-based, robust to scaling/compression)
  - dHash  (gradient-based, fast)
  - aHash  (average intensity, simple baseline)

The primary comparison metric is the pHash Hamming distance.
"""

import json
import os

import imagehash
from PIL import Image
from tqdm import tqdm

import config


def compute_hashes(extraction_results: list[dict] | None = None) -> dict[str, dict]:
    """
    Compute perceptual hashes for every successfully extracted logo.

    Returns a dict keyed by domain:
        {
            "example.com": {
                "phash": "abc123...",
                "dhash": "def456...",
                "ahash": "789ghi...",
                "logo_file": "example.com.png"
            },
            ...
        }
    """
    # Load extraction results if not provided
    if extraction_results is None:
        with open(config.EXTRACTION_RESULTS_PATH, "r", encoding="utf-8") as f:
            extraction_results = json.load(f)

    # Filter to successfully extracted logos only
    ok_results = [r for r in extraction_results if r["status"] == "ok"]
    print(f"Computing hashes for {len(ok_results)} logos...")

    hashes: dict[str, dict] = {}

    for result in tqdm(ok_results, desc="Hashing logos", unit="logo"):
        domain = result["domain"]
        logo_path = os.path.join(config.LOGOS_DIR, result["logo_file"])

        if not os.path.exists(logo_path):
            continue

        try:
            img = Image.open(logo_path)

            p = imagehash.phash(img, hash_size=config.HASH_SIZE)
            d = imagehash.dhash(img, hash_size=config.HASH_SIZE)
            a = imagehash.average_hash(img, hash_size=config.HASH_SIZE)

            hashes[domain] = {
                "phash": str(p),
                "dhash": str(d),
                "ahash": str(a),
                "logo_file": result["logo_file"],
            }
        except Exception as e:
            print(f"Failed to hash {domain}: {e}")

    # Save hashes
    os.makedirs(config.RESULTS_DIR, exist_ok=True)
    with open(config.HASHES_PATH, "w", encoding="utf-8") as f:
        json.dump(hashes, f, indent=2)

    print(f"Hashing complete: {len(hashes)} logos hashed -> {config.HASHES_PATH}")
    return hashes


if __name__ == "__main__":
    compute_hashes()
