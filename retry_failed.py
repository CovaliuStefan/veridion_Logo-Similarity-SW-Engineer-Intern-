"""
retry_failed.py - Retry extraction for domains that failed in the first pass.

Additional strategies:
  1. Try with www. prefix
  2. Try DuckDuckGo favicon API
  3. Try favicon.ico directly
  4. Try Clearbit logo API (logo.clearbit.com)
  5. Try Icon Horse API
"""

import asyncio
import json
import os
import ssl
import io

import aiohttp
from PIL import Image
from tqdm import tqdm

import config
from extract_logos import _normalise_image, _safe_filename, _extract_candidates, _download_image


# Additional favicon/logo API endpoints
DUCKDUCKGO_FAVICON = "https://icons.duckduckgo.com/ip3/{domain}.ico"
CLEARBIT_LOGO = "https://logo.clearbit.com/{domain}"
ICON_HORSE = "https://icon.horse/icon/{domain}"
FAVICON_DIRECT = "https://{domain}/favicon.ico"


async def _retry_domain(
    session: aiohttp.ClientSession,
    domain: str,
    sem: asyncio.Semaphore,
) -> dict:
    """Try additional strategies for a domain that failed initial extraction."""
    result = {"domain": domain, "status": "failed", "source": None, "logo_file": None}

    async with sem:
        # Strategy 1: Try with www. prefix 
        www_domain = f"www.{domain}" if not domain.startswith("www.") else domain
        for protocol in ("https", "http"):
            url = f"{protocol}://{www_domain}"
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
                        candidates = _extract_candidates(html, page_url)
                        for candidate_url in candidates[:5]:  # try first 5 candidates
                            raw = await _download_image(session, candidate_url)
                            if raw:
                                img = _normalise_image(raw)
                                if img:
                                    filename = _safe_filename(domain)
                                    filepath = os.path.join(config.LOGOS_DIR, filename)
                                    img.save(filepath, "PNG")
                                    result["status"] = "ok"
                                    result["source"] = f"www-retry:{candidate_url[:60]}"
                                    result["logo_file"] = filename
                                    return result
            except Exception:
                continue

        # Strategy 2: Direct favicon.ico
        for protocol in ("https", "http"):
            try:
                fav_url = f"{protocol}://{domain}/favicon.ico"
                raw = await _download_image(session, fav_url)
                if raw and len(raw) > 200:
                    img = _normalise_image(raw)
                    if img:
                        filename = _safe_filename(domain)
                        filepath = os.path.join(config.LOGOS_DIR, filename)
                        img.save(filepath, "PNG")
                        result["status"] = "ok"
                        result["source"] = "direct-favicon"
                        result["logo_file"] = filename
                        return result
            except Exception:
                continue

        # Strategy 3: DuckDuckGo favicon API
        try:
            ddg_url = DUCKDUCKGO_FAVICON.format(domain=domain)
            raw = await _download_image(session, ddg_url)
            if raw and len(raw) > 200:
                img = _normalise_image(raw)
                if img:
                    filename = _safe_filename(domain)
                    filepath = os.path.join(config.LOGOS_DIR, filename)
                    img.save(filepath, "PNG")
                    result["status"] = "ok"
                    result["source"] = "duckduckgo-favicon"
                    result["logo_file"] = filename
                    return result
        except Exception:
            pass

        # Strategy 4: Clearbit Logo API
        try:
            cb_url = CLEARBIT_LOGO.format(domain=domain)
            raw = await _download_image(session, cb_url)
            if raw and len(raw) > 200:
                img = _normalise_image(raw)
                if img:
                    filename = _safe_filename(domain)
                    filepath = os.path.join(config.LOGOS_DIR, filename)
                    img.save(filepath, "PNG")
                    result["status"] = "ok"
                    result["source"] = "clearbit"
                    result["logo_file"] = filename
                    return result
        except Exception:
            pass

        # Strategy 5: Icon Horse API
        try:
            ih_url = ICON_HORSE.format(domain=domain)
            raw = await _download_image(session, ih_url)
            if raw and len(raw) > 200:
                img = _normalise_image(raw)
                if img:
                    filename = _safe_filename(domain)
                    filepath = os.path.join(config.LOGOS_DIR, filename)
                    img.save(filepath, "PNG")
                    result["status"] = "ok"
                    result["source"] = "icon-horse"
                    result["logo_file"] = filename
                    return result
        except Exception:
            pass

    return result


async def retry_all_failed() -> list[dict]:
    """Retry extraction for all failed domains."""
    # Load existing results
    with open(config.EXTRACTION_RESULTS_PATH, "r", encoding="utf-8") as f:
        all_results = json.load(f)

    failed_domains = [r["domain"] for r in all_results if r["status"] != "ok"]
    print(f"Retrying {len(failed_domains)} failed domains with additional strategies...")

    if not failed_domains:
        print("No failed domains to retry!")
        return all_results

    sem = asyncio.Semaphore(config.MAX_CONCURRENCY)
    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE
    connector = aiohttp.TCPConnector(ssl=ssl_ctx, limit=config.MAX_CONCURRENCY, force_close=True)
    headers = {"User-Agent": config.USER_AGENT}

    retry_results = []
    async with aiohttp.ClientSession(connector=connector, headers=headers) as session:
        tasks = [_retry_domain(session, d, sem) for d in failed_domains]
        pbar = tqdm(total=len(tasks), desc="Retrying failed domains", unit="site")
        for coro in asyncio.as_completed(tasks):
            result = await coro
            retry_results.append(result)
            pbar.update(1)
            if result["status"] == "ok":
                pbar.set_postfix({"recovered": result["domain"][:25]})
        pbar.close()

    recovered = sum(1 for r in retry_results if r["status"] == "ok")
    print(f"\nRetry complete: recovered {recovered}/{len(failed_domains)} additional logos")

    # Merge results - update failed entries with successful retries
    retry_map = {r["domain"]: r for r in retry_results if r["status"] == "ok"}
    updated_results = []
    for r in all_results:
        if r["domain"] in retry_map:
            updated_results.append(retry_map[r["domain"]])
        else:
            updated_results.append(r)

    # Save updated results
    with open(config.EXTRACTION_RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(updated_results, f, indent=2)

    ok_count = sum(1 for r in updated_results if r["status"] == "ok")
    total = len(updated_results)
    print(f"  Updated coverage: {ok_count}/{total} ({100*ok_count/total:.1f}%)")

    return updated_results


def run_retry() -> list[dict]:
    """Synchronous entry point."""
    return asyncio.run(retry_all_failed())


if __name__ == "__main__":
    run_retry()
