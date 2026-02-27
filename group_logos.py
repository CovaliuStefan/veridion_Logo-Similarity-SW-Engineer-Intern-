"""
group_logos.py - Stage 3: Group logos by visual similarity using Union-Find.

Algorithm:
  1. Build a bucket index from pHash prefixes to avoid O(n^2) all-pairs comparison
  2. Within each bucket, compare all pairs using Hamming distance
  3. If distance <= threshold, union the two domains
  4. Extract connected components as logo groups

graph connectivity via Union-Find with path compression and union by rank.
"""

import json
import os
import csv

import imagehash
from tqdm import tqdm

import config


##
# Union-Find (Disjoint Set Union)
##

class UnionFind:
    """Union-Find with path compression and union by rank."""

    def __init__(self):
        self.parent: dict[str, str] = {}
        self.rank: dict[str, int] = {}

    def make_set(self, x: str):
        if x not in self.parent:
            self.parent[x] = x
            self.rank[x] = 0

    def find(self, x: str) -> str:
        if self.parent[x] != x:
            self.parent[x] = self.find(self.parent[x])  # path compression
        return self.parent[x]

    def union(self, x: str, y: str):
        rx, ry = self.find(x), self.find(y)
        if rx == ry:
            return
        # Union by rank
        if self.rank[rx] < self.rank[ry]:
            rx, ry = ry, rx
        self.parent[ry] = rx
        if self.rank[rx] == self.rank[ry]:
            self.rank[rx] += 1

    def get_groups(self) -> dict[str, list[str]]:
        """Return groups as {root: [members]}."""
        groups: dict[str, list[str]] = {}
        for x in self.parent:
            root = self.find(x)
            groups.setdefault(root, []).append(x)
        return groups


##
# Bucketed comparison
##

def _hash_from_str(h_str: str) -> imagehash.ImageHash:
    """Reconstruct an ImageHash from its hex string representation."""
    return imagehash.hex_to_hash(h_str)


def _bucket_key(phash_str: str, prefix_bits: int) -> str:
    """Extract the first `prefix_bits` bits of a pHash hex string as a bucket key."""
    # Each hex char = 4 bits, so we need prefix_bits/4 hex chars
    hex_chars = max(1, prefix_bits // 4)
    return phash_str[:hex_chars]


def group_logos(hashes: dict[str, dict] | None = None) -> list[list[str]]:
    """
    Group domains by logo similarity.

    Returns a list of groups, each group being a list of domains.
    Groups are sorted by size (largest first).
    """
    # Load hashes if not provided
    if hashes is None:
        with open(config.HASHES_PATH, "r", encoding="utf-8") as f:
            hashes = json.load(f)

    domains = list(hashes.keys())
    print(f"Grouping {len(domains)} domains by logo similarity...")
    print(f"  Similarity threshold: Hamming distance <= {config.SIMILARITY_THRESHOLD}")

    # Step 0: Filter out generic/default logos --
    # A hash shared by many domains could be:
    #   a) A real brand logo (e.g., Airbnb uses the same logo across 29 country sites)
    #   b) A generic fallback icon from a favicon API (applied to unrelated domains)
    #
    # We distinguish them by checking DOMAIN NAME DIVERSITY:
    #   - If most domains sharing a hash have the same root name -> real brand logo
    #   - If domains have diverse/unrelated names -> generic fallback image
    from collections import Counter
    import re

    def _extract_brand(domain: str) -> str:
        """Extract the likely brand name from a domain (strip TLD and common prefixes)."""
        # Remove protocol artifacts, strip common prefixes
        d = domain.lower()
        parts = d.split(".")
        # Take the first significant part (skip www)
        for p in parts:
            if p not in ("www", "com", "org", "net", "co"):
                # Further clean: extract alphabetic brand core
                clean = re.sub(r'[^a-z]', '', p)
                if len(clean) >= 3:
                    return clean
        return parts[0]

    MAX_GENERIC_DUPLICATES = 10  # minimum count to investigate
    DIVERSITY_THRESHOLD = 0.70   # if >70% of domains have unique brand names -> generic

    phash_groups: dict[str, list[str]] = {}
    for d, h in hashes.items():
        phash_groups.setdefault(h["phash"], []).append(d)

    generic_hashes: set[str] = set()
    for ph, ph_domains in phash_groups.items():
        if len(ph_domains) <= MAX_GENERIC_DUPLICATES:
            continue
        # Check domain name diversity
        brands = [_extract_brand(d) for d in ph_domains]
        unique_brands = len(set(brands))
        diversity_ratio = unique_brands / len(brands)
        if diversity_ratio > DIVERSITY_THRESHOLD:
            generic_hashes.add(ph)

    generic_domains: list[str] = []
    if generic_hashes:
        generic_domains = [d for d, h in hashes.items() if h["phash"] in generic_hashes]
        print(f"Detected {len(generic_hashes)} generic/default logo hash(es) "
              f"affecting {len(generic_domains)} domains -- excluding from grouping")
        filtered_hashes = {d: h for d, h in hashes.items() if h["phash"] not in generic_hashes}
    else:
        filtered_hashes = hashes

    domains = list(filtered_hashes.keys())
    print(f"  Proceeding with {len(domains)} non-generic domains")

    # Step 1: Build bucket index --
    buckets: dict[str, list[str]] = {}
    for domain, h in filtered_hashes.items():
        key = _bucket_key(h["phash"], config.BUCKET_PREFIX_BITS)
        buckets.setdefault(key, []).append(domain)

    print(f"  Created {len(buckets)} hash buckets")

    # Step 2: Initialise Union-Find --
    uf = UnionFind()
    for domain in domains:
        uf.make_set(domain)

    # Step 3: Compare within buckets --
    total_comparisons = 0
    unions_made = 0

    # Also compare across "adjacent" buckets by slightly varying the prefix
    # But the main matching is done within each bucket
    bucket_keys = sorted(buckets.keys())

    for bk in tqdm(bucket_keys, desc="Comparing within buckets", unit="bucket"):
        members = buckets[bk]
        if len(members) < 2:
            continue

        # Pre-compute pHash objects for this bucket
        phash_objs = {}
        for d in members:
            try:
                phash_objs[d] = _hash_from_str(hashes[d]["phash"])
            except Exception:
                pass

        # All-pairs within bucket
        member_list = list(phash_objs.keys())
        for i in range(len(member_list)):
            for j in range(i + 1, len(member_list)):
                d1, d2 = member_list[i], member_list[j]
                dist = phash_objs[d1] - phash_objs[d2]
                total_comparisons += 1
                if dist <= config.SIMILARITY_THRESHOLD:
                    uf.union(d1, d2)
                    unions_made += 1

    # Step 4: Cross-bucket comparison for near-boundary hashes --
    # Compare domains between buckets that differ by only a small prefix
    # This catches logos whose hashes land in adjacent buckets
    print("  Running cross-bucket comparisons for boundary cases...")
    all_phash_objs = {}
    for domain in domains:
        try:
            all_phash_objs[domain] = _hash_from_str(filtered_hashes[domain]["phash"])
        except Exception:
            pass

    # For efficiency, do a second pass comparing domains that share the same
    # coarser bucket (fewer prefix bits)
    coarse_buckets: dict[str, list[str]] = {}
    coarse_bits = max(4, config.BUCKET_PREFIX_BITS // 2)
    for domain, h in filtered_hashes.items():
        key = _bucket_key(h["phash"], coarse_bits)
        coarse_buckets.setdefault(key, []).append(domain)

    for bk, members in tqdm(coarse_buckets.items(), desc="Cross-bucket comparisons", unit="bucket"):
        if len(members) < 2 or len(members) > 500:
            continue  # skip very large buckets to avoid N^2 blowup

        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                d1, d2 = members[i], members[j]
                if uf.find(d1) == uf.find(d2):
                    continue  # already in the same group
                if d1 in all_phash_objs and d2 in all_phash_objs:
                    dist = all_phash_objs[d1] - all_phash_objs[d2]
                    total_comparisons += 1
                    if dist <= config.SIMILARITY_THRESHOLD:
                        uf.union(d1, d2)
                        unions_made += 1

    print(f"  Total comparisons: {total_comparisons:,}")
    print(f"  Unions made: {unions_made:,}")

    # Step 5: Extract groups --
    raw_groups = uf.get_groups()
    groups = sorted(raw_groups.values(), key=len, reverse=True)

    # Add generic/default logo domains back as singletons
    for gd in generic_domains:
        groups.append([gd])

    # Statistics
    multi_groups = [g for g in groups if len(g) > 1]
    single_groups = [g for g in groups if len(g) == 1]
    print(f"\nGrouping complete:")
    print(f"  Total groups: {len(groups)}")
    print(f"  Multi-member groups: {len(multi_groups)}")
    print(f"  Singletons: {len(single_groups)}")
    if multi_groups:
        print(f"  Largest group: {len(multi_groups[0])} members")
        print(f"  Top 5 groups: {[len(g) for g in multi_groups[:5]]}")

    # Step 6: Save results --
    os.makedirs(config.RESULTS_DIR, exist_ok=True)

    # JSON output
    with open(config.GROUPS_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(groups, f, indent=2)

    # CSV output (flat: domain, group_id, group_size)
    with open(config.GROUPS_CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["domain", "group_id", "group_size"])
        for gid, group in enumerate(groups, 1):
            for domain in sorted(group):
                writer.writerow([domain, gid, len(group)])

    print(f"  Results saved to:\n    {config.GROUPS_JSON_PATH}\n    {config.GROUPS_CSV_PATH}")

    return groups


if __name__ == "__main__":
    group_logos()
