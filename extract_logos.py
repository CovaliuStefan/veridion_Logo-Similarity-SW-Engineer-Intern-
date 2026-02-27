"""
extract_logos.py - Stage 1: Extract logos from company websites.

Strategy (in priority order):
  1. OG image / twitter:image meta tags
  2. <link rel="icon/apple-touch-icon"> (favicons)
  3. <img> elements whose src/alt/class/id contain "logo"
  4. First <img> inside <header> or <nav>
  5. Google Favicon API (last resort)

All logos are downloaded, normalised to 128x128 PNG, and saved to logos/.
"""

import asyncio
import json
import os
import re
import io
import ssl
import hashlib
from urllib.parse import urljoin, urlparse

import aiohttp
import pandas as pd
from bs4 import BeautifulSoup
from PIL import Image
from tqdm import tqdm

import config

##
# Helpers
##

def _safe_filename(domain: str) -> str:
    """Convert a domain into a safe filename."""
    return domain.replace("/", "_").replace(":", "_") + ".png"


def _is_valid_image_url(url: str) -> bool:
    """Quick sanity check that a URL looks like it could be an image."""
    if not url or url.startswith("data:image/svg"):
        return True
    if url.startswith("data:"):
        return "image" in url.split(";")[0]
    parsed = urlparse(url)
    return bool(parsed.scheme in ("http", "https", ""))


def _resolve_url(base_url: str, href: str) -> str:
    """Resolve a potentially relative URL against the page base."""
    if not href:
        return ""
    href = href.strip()
    if href.startswith("data:"):
        return href
    if href.startswith("//"):
        return "https:" + href
    return urljoin(base_url, href)


##
# Logo candidate extraction from HTML
##

def _extract_candidates(html: str, base_url: str) -> list[str]:
    """
    Parse HTML and return an ordered list of candidate logo URLs.
    Earlier entries are higher confidence.
    """
    soup = BeautifulSoup(html, "lxml")
    candidates: list[str] = []
    seen: set[str] = set()

    def _add(url: str):
        resolved = _resolve_url(base_url, url)
        if resolved and resolved not in seen and _is_valid_image_url(resolved):
            seen.add(resolved)
            candidates.append(resolved)

    # Priority 1: OG / Twitter meta images --
    for prop in ("og:image", "twitter:image"):
        tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
        if tag and tag.get("content"):
            _add(tag["content"])

    # Priority 2: Schema.org logo --
    for tag in soup.find_all("meta", attrs={"itemprop": "logo"}):
        if tag.get("content"):
            _add(tag["content"])

    # For JSON-LD schema.org
    for script_tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script_tag.string or "")
            if isinstance(data, dict):
                logo_val = data.get("logo")
                if isinstance(logo_val, str):
                    _add(logo_val)
                elif isinstance(logo_val, dict):
                    _add(logo_val.get("url", ""))
        except (json.JSONDecodeError, TypeError):
            pass

    # Priority 3: Favicons / apple-touch-icon --
    for rel in ("apple-touch-icon", "apple-touch-icon-precomposed", "icon", "shortcut icon"):
        for link in soup.find_all("link", rel=lambda r: r and rel in (r if isinstance(r, str) else " ".join(r)).lower()):
            href = link.get("href", "")
            if href:
                _add(href)

    # Priority 4: <img> with logo-related attributes --
    logo_pattern = re.compile(r"logo|brand|site.?logo|company.?logo", re.IGNORECASE)
    for img in soup.find_all("img"):
        src = img.get("src", "") or img.get("data-src", "") or img.get("data-lazy-src", "")
        # Check class, id, alt, src for "logo"
        attrs_text = " ".join([
            " ".join(img.get("class", [])),
            img.get("id", ""),
            img.get("alt", ""),
            src,
        ])
        if logo_pattern.search(attrs_text):
            _add(src)

    # Priority 5: First <img> inside <header> or <nav> --
    for container_tag in ("header", "nav"):
        container = soup.find(container_tag)
        if container:
            first_img = container.find("img")
            if first_img:
                src = first_img.get("src", "") or first_img.get("data-src", "")
                if src:
                    _add(src)

    # Priority 6: <img> inside elements with logo-related class/id --
    for el in soup.find_all(attrs={"class": logo_pattern}):
        img = el.find("img")
        if img:
            src = img.get("src", "") or img.get("data-src", "")
            if src:
                _add(src)
    for el in soup.find_all(attrs={"id": logo_pattern}):
        img = el.find("img")
        if img:
            src = img.get("src", "") or img.get("data-src", "")
            if src:
                _add(src)

    # Priority 7: SVG elements used as logos --
    for svg in soup.find_all("svg"):
        parent_attrs = " ".join([
            " ".join(svg.parent.get("class", [])) if svg.parent else "",
            svg.parent.get("id", "") if svg.parent else "",
        ])
        if logo_pattern.search(parent_attrs):
            svg_str = str(svg)
            # Encode as data URI for later processing
            _add("data:image/svg+xml;utf8," + svg_str)

    return candidates


##
# Image downloading and normalisation
##

async def _download_image(session: aiohttp.ClientSession, url: str) -> bytes | None:
    """Download an image and return raw bytes, or None on failure."""
    if url.startswith("data:"):
        return _decode_data_uri(url)
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=config.REQUEST_TIMEOUT)) as resp:
            if resp.status == 200:
                content_type = resp.headers.get("Content-Type", "")
                data = await resp.read()
                if len(data) < 100:  # too small to be a real image
                    return None
                return data
    except Exception:
        return None
    return None


def _decode_data_uri(uri: str) -> bytes | None:
    """Decode a data: URI to raw bytes."""
    import base64
    try:
        if ";base64," in uri:
            _, encoded = uri.split(";base64,", 1)
            return base64.b64decode(encoded)
        elif ";utf8," in uri or ";charset=utf-8," in uri.lower():
            # SVG data URI
            _, svg_data = uri.split(",", 1)
            return svg_data.encode("utf-8")
        elif "," in uri:
            _, data = uri.split(",", 1)
            return data.encode("utf-8")
    except Exception:
        return None
    return None


def _normalise_image(raw: bytes) -> Image.Image | None:
    """Convert raw image bytes (PNG/JPG/SVG/ICO/WEBP) to a 128x128 RGBA PIL Image."""
    # Try SVG first
    if raw[:5] == b"<?xml" or raw[:4] == b"<svg" or b"<svg" in raw[:500]:
        try:
            import cairosvg
            png_data = cairosvg.svg2png(bytestring=raw, output_width=config.LOGO_SIZE[0], output_height=config.LOGO_SIZE[1])
            img = Image.open(io.BytesIO(png_data)).convert("RGBA")
            return img.resize(config.LOGO_SIZE, Image.LANCZOS)
        except Exception:
            return None

    # Try standard image formats
    try:
        img = Image.open(io.BytesIO(raw))
        # Handle ICO files (pick largest frame)
        if hasattr(img, "n_frames") and img.n_frames > 1 and img.format == "ICO":
            best_size = 0
            best_frame = 0
            for i in range(img.n_frames):
                img.seek(i)
                s = img.size[0] * img.size[1]
                if s > best_size:
                    best_size = s
                    best_frame = i
            img.seek(best_frame)
        img = img.convert("RGBA")
        return img.resize(config.LOGO_SIZE, Image.LANCZOS)
    except Exception:
        return None


##
# Per-domain extraction logic
##

async def _extract_logo_for_domain(
    session: aiohttp.ClientSession,
    domain: str,
    sem: asyncio.Semaphore,
) -> dict:
    """
    Attempt to extract, download, and save a logo for a single domain.
    Returns a result dict with 'domain', 'status', 'source', 'logo_file'.
    """
    result = {"domain": domain, "status": "failed", "source": None, "logo_file": None}
    page_url = f"https://{domain}"

    async with sem:
        # Step 1: Fetch the HTML
        html = None
        for protocol in ("https", "http"):
            url = f"{protocol}://{domain}"
            try:
                async with session.get(
                    url,
                    timeout=aiohttp.ClientTimeout(total=config.REQUEST_TIMEOUT),
                    allow_redirects=True,
                    max_redirects=5,
                ) as resp:
                    if resp.status == 200:
                        html = await resp.text(errors="replace")
                        page_url = str(resp.url)
                        break
            except Exception:
                continue

        # Step 2: Extract candidate logo URLs from HTML
        candidates: list[str] = []
        if html:
            candidates = _extract_candidates(html, page_url)

        # Step 3: Try downloading each candidate until one works
        logo_img = None
        used_source = None
        for candidate_url in candidates:
            raw = await _download_image(session, candidate_url)
            if raw:
                img = _normalise_image(raw)
                if img:
                    # Quick quality check: not a tiny 1x1 pixel or mostly transparent
                    logo_img = img
                    used_source = candidate_url if not candidate_url.startswith("data:") else "inline-data"
                    break

        # Step 4: Fallback to Google Favicon API
        if logo_img is None:
            try:
                favicon_url = config.GOOGLE_FAVICON_URL.format(domain=domain)
                raw = await _download_image(session, favicon_url)
                if raw:
                    img = _normalise_image(raw)
                    if img:
                        logo_img = img
                        used_source = "google-favicon-api"
            except Exception:
                pass

        # Step 5: Save
        if logo_img is not None:
            filename = _safe_filename(domain)
            filepath = os.path.join(config.LOGOS_DIR, filename)
            logo_img.save(filepath, "PNG")
            result["status"] = "ok"
            result["source"] = used_source
            result["logo_file"] = filename

    return result


##
# Public API
##

async def extract_all_logos(domains: list[str]) -> list[dict]:
    """
    Extract logos for all given domains concurrently.
    Returns list of result dicts.
    """
    os.makedirs(config.LOGOS_DIR, exist_ok=True)
    os.makedirs(config.RESULTS_DIR, exist_ok=True)

    sem = asyncio.Semaphore(config.MAX_CONCURRENCY)

    # Create an SSL context that doesn't verify certs (many small sites have bad certs)
    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    connector = aiohttp.TCPConnector(ssl=ssl_ctx, limit=config.MAX_CONCURRENCY, force_close=True)
    headers = {"User-Agent": config.USER_AGENT}

    results = []
    async with aiohttp.ClientSession(connector=connector, headers=headers) as session:
        tasks = [_extract_logo_for_domain(session, d, sem) for d in domains]

        # Wrap with tqdm for progress
        pbar = tqdm(total=len(tasks), desc="Extracting logos", unit="site")
        for coro in asyncio.as_completed(tasks):
            result = await coro
            results.append(result)
            pbar.update(1)
            if result["status"] == "ok":
                pbar.set_postfix({"last_ok": result["domain"][:25]})
        pbar.close()

    # Save extraction results
    with open(config.EXTRACTION_RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    ok_count = sum(1 for r in results if r["status"] == "ok")
    print(f"\nLogo extraction complete: {ok_count}/{len(domains)} "
          f"({100*ok_count/len(domains):.1f}%) logos extracted")

    return results


def run_extraction() -> list[dict]:
    """Synchronous entry point: load domains from parquet and run extraction."""
    df = pd.read_parquet(config.PARQUET_PATH)
    domains = df["domain"].dropna().unique().tolist()
    print(f"Loaded {len(domains)} unique domains from {config.PARQUET_PATH}")
    return asyncio.run(extract_all_logos(domains))


if __name__ == "__main__":
    run_extraction()
