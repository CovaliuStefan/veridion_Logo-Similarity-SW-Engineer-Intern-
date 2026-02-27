"""
main.py - Logo Similarity Pipeline Orchestrator.

Runs all three stages in sequence:
  1. extract_logos  -> download and normalise logos from websites
  2. compare_logos  -> compute perceptual hashes for each logo
  3. group_logos    -> group similar logos using Union-Find

Usage:
    python main.py                  # run full pipeline (auto-installs dependencies)
    python main.py --skip-extract   # skip extraction (re-use existing logos)
"""

import subprocess
import sys
import os


def install_dependencies():
    """Auto-install all required packages from requirements.txt."""
    req_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "requirements.txt")
    if not os.path.exists(req_path):
        print("requirements.txt not found, skipping dependency install")
        return

    print("Installing dependencies...")
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "-q", "-r", req_path],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print("Dependencies ready\n")


# Auto-install before importing anything that needs the packages
install_dependencies()

import argparse
import json
import time
import shutil

import config


def main():
    parser = argparse.ArgumentParser(description="Logo Similarity Pipeline")
    parser.add_argument(
        "--skip-extract",
        action="store_true",
        help="Skip logo extraction (use previously downloaded logos)",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Delete all previous data (logos/ and results/) and start fresh",
    )
    args = parser.parse_args()

    #  Clean previous data if requested --
    if args.clean:
        for folder in (config.LOGOS_DIR, config.RESULTS_DIR):
            if os.path.exists(folder):
                shutil.rmtree(folder)
                print(f"Deleted {folder}")
        print()

    print("=" * 60)
    print("  LOGO SIMILARITY PIPELINE")
    print("=" * 60)
    t0 = time.time()

    #  Stage 1: Logo Extraction --
    if args.skip_extract:
        print("\nSkipping extraction (--skip-extract)")
        # Load existing extraction results
        if os.path.exists(config.EXTRACTION_RESULTS_PATH):
            with open(config.EXTRACTION_RESULTS_PATH, "r") as f:
                extraction_results = json.load(f)
            print(f"   Loaded {len(extraction_results)} results from cache")
        else:
            print("No cached extraction results found. Run without --skip-extract first.")
            return
    else:
        print("\n" + "-" * 60)
        print("  STAGE 1: Logo Extraction")
        print("-" * 60)
        from extract_logos import run_extraction
        extraction_results = run_extraction()

    #  Stage 1b: Retry failed domains --
    failed_count = sum(1 for r in extraction_results if r["status"] != "ok")
    if failed_count > 0:
        print("\n" + "-" * 60)
        print("  STAGE 1b: Retrying Failed Domains")
        print("-" * 60)
        from retry_failed import run_retry
        extraction_results = run_retry()

    #  Stage 2: Perceptual Hashing --
    print("\n" + "-" * 60)
    print("  STAGE 2: Perceptual Hashing")
    print("-" * 60)
    from compare_logos import compute_hashes
    hashes = compute_hashes(extraction_results)

    #  Stage 3: Grouping --
    print("\n" + "-" * 60)
    print("  STAGE 3: Logo Grouping (Union-Find)")
    print("-" * 60)
    from group_logos import group_logos
    groups = group_logos(hashes)

    #  Summary --
    elapsed = time.time() - t0
    total_domains = len(extraction_results)
    extracted = sum(1 for r in extraction_results if r["status"] == "ok")
    hashed = len(hashes)
    multi_groups = [g for g in groups if len(g) > 1]
    singletons = [g for g in groups if len(g) == 1]

    print("\n" + "=" * 60)
    print("  PIPELINE COMPLETE")
    print("=" * 60)
    print(f"  Total domains processed:  {total_domains}")
    print(f"  Logos extracted:          {extracted} ({100*extracted/total_domains:.1f}%)")
    print(f"  Logos hashed:             {hashed}")
    print(f"  Total groups:             {len(groups)}")
    print(f"  Multi-member groups:      {len(multi_groups)}")
    print(f"  Singletons:               {len(singletons)}")
    if multi_groups:
        print(f"  Largest group size:       {len(multi_groups[0])}")
    print(f"  Time elapsed:             {elapsed:.1f}s")
    print(f"\n  Output files:")
    print(f"    {config.GROUPS_JSON_PATH}")
    print(f"    {config.GROUPS_CSV_PATH}")
    print(f"    {config.EXTRACTION_RESULTS_PATH}")
    print(f"    {config.HASHES_PATH}")
    print("=" * 60)


if __name__ == "__main__":
    main()
