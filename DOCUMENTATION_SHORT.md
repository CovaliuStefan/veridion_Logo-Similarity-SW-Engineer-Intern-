# Logo Similarity — Technical Documentation

## Architecture

```
Parquet -> [1. Extract] -> [1b. Retry] -> [2. Hash] -> [3. Group] -> JSON/CSV
           extract_       retry_        compare_     group_
           logos.py        failed.py     logos.py     logos.py
```

Orchestrated by `main.py` with auto-dependency installation.

---

## Modules

### `config.py` — Central Configuration
| Parameter              | Value | Purpose |
|------------------------|-------|---------|
| `MAX_CONCURRENCY`      | 50 | Simultaneous HTTP connections |
| `REQUEST_TIMEOUT`      | 15s | Per-request timeout |
| `LOGO_SIZE`            | 128×128 | Normalised image dimensions |
| `HASH_SIZE`            | 16 | 16×16 = 256-bit perceptual hashes |
| `SIMILARITY_THRESHOLD` | 14 | Max Hamming distance for "similar" (94.5%) |
| `BUCKET_PREFIX_BITS`   | 16 | Hash prefix for bucket indexing |

### `extract_logos.py` — Stage 1
Fetches HTML from each domain via async HTTP (`aiohttp`), parses logo candidates with BeautifulSoup in 7 priority levels:

1. `og:image` / `twitter:image` meta tags
2. Schema.org JSON-LD logo property
3. Favicons (`apple-touch-icon`, `icon`, `shortcut icon`)
4. `<img>` with "logo" in class/id/alt/src (+ `data-src` for lazy loading)
5. First `<img>` inside `<header>` / `<nav>`
6. `<img>` inside logo-related parent containers
7. Inline `<svg>` with logo-related parent

**Format handling**: SVG (-> cairosvg rasterisation), ICO (largest frame), WebP, data URIs, relative URLs.
**Normalisation**: All logos -> 128×128 RGBA PNG (Lanczos resampling).

### `retry_failed.py` — Stage 1b
Retries failed domains with 5 strategies:
1. `www.` prefix + full HTML re-extraction
2. Direct `https://domain/favicon.ico`
3. DuckDuckGo Favicon API
4. Clearbit Logo API
5. Icon Horse API

Merges recovered results back into `extraction_results.json`.

### `compare_logos.py` — Stage 2
Computes three hashes per logo using `imagehash`:
- **pHash** (DCT-based) — primary comparison metric
- **dHash** (gradient-based) — structural patterns
- **aHash** (average-based) — exact match detection

Each hash = 256-bit fingerprint stored as 64-char hex string.

### `group_logos.py` — Stage 3
Groups logos using Union-Find (Disjoint Set Union) with path compression + union by rank.

**Algorithm:**
1. **Generic filter**: If >10 domains share exact hash AND >70% have unique brand names -> exclude as fallback/default image
2. **Fine bucket index**: Group by first 16 bits of pHash -> compare all pairs within bucket
3. **Cross-bucket pass**: Re-bucket at 8-bit prefix to catch boundary cases
4. **Union**: If Hamming distance ≤ 14 -> merge groups
5. **Output**: Connected components sorted by size

### `main.py` — Orchestrator
```bash
python main.py                 # Full pipeline (auto-installs deps)
python main.py --clean         # Wipe logos/ + results/ and restart
python main.py --skip-extract  # Re-use downloaded logos
```

---

## Key Algorithms

### Perceptual Hashing (pHash)
1. Grayscale -> resize 32×32 -> apply 2D DCT
2. Keep 16×16 lowest-frequency coefficients
3. Binary threshold vs median -> 256-bit hash

Robust to resizing, compression, minor color shifts. Sensitive to rotation/mirroring.

### Union-Find
- `find(x)`: Path compression — every node points directly to root after lookup
- `union(x, y)`: Union by rank — shorter tree under taller tree
- Amortised O(α(n)) ≈ O(1) per operation

### Bucket Indexing
Reduces all-pairs comparison from ~3.8M to ~51K pairs (74× reduction). Two-tier: fine (16-bit prefix) + coarse cross-bucket (8-bit prefix).

### Generic Logo Detection
Distinguishes real brand logos from fallback API defaults by checking **domain-name diversity** among domains sharing the same hash:
- Low diversity (e.g., all "airbnb.*") -> real brand -> keep
- High diversity (unrelated names) -> generic fallback -> exclude

---

## Input/Output

**Input**: `logos.snappy.parquet` — 4,384 rows, single `domain` column

**Output**:
| File                              | Format |
|-----------------------------------|--------|
| `results/groups.json`             | `[["domain_a", "domain_b"], ["singleton"]]` |
| `results/groups.csv`              | `domain, group_id, group_size` |
| `results/hashes.json`             | `{domain: {phash, dhash, ahash}}` |
| `results/extraction_results.json` | `[{domain, status, source, logo_file}]` |

---

## Error Handling

| Edge Case                    | Solution |
|------------------------------|----------|
| Website down / timeout       | 15s timeout -> retry in Stage 1b |
| Bad SSL certificate          | SSL verification disabled |
| SVG / ICO / WebP / data URI  | Format-specific conversion pipeline |
| Lazy-loaded images           | Check `data-src` and `data-lazy-src` |
| Fallback API returns generic icon | Domain-diversity filter excludes from grouping |
| Duplicate domains in parquet | Deduplicated before extraction |
| JS-rendered logos            | Not handled (accepted trade-off — would need headless browser) |

---

## Performance

| Stage      | Time | Bottleneck |
|-------|----|-----------|
| Extraction | ~4 min | Network I/O |
| Retry      | ~1.5 min | Network I/O |
| Hashing    | ~4s | CPU |
| Grouping   | <1s | CPU |
| **Total**  | **~5.5 min** | |

---

## Results

| Metric              | Value |
|---------------------|-------|
| Extraction coverage | **100%** (3,416/3,416) |
| Total groups        | 2,345 |
| Multi-member groups | 305 |
| Singletons          | 2,040 |
| Largest group       | 32 |

---

## Dependencies

`pandas`, `pyarrow`, `aiohttp`, `beautifulsoup4`, `lxml`, `Pillow`, `imagehash`, `cairosvg`, `tqdm`

All auto-installed by `main.py` on first run.
