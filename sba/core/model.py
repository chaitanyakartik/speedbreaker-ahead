"""Small shared helpers for the Tier 1 record shapes (SPEC §14, CONTRACTS §3-§4). Pure.

The records themselves stay plain dicts (they are JSON on disk and in the store); this module names the keys.
"""
from __future__ import annotations


def hazard_key(hazard_id: str) -> tuple[str, str]:
    """(pk, sk) of a hazard item; the gh6 is embedded in the id (hz_<gh6>_<ulid>)."""
    gh = hazard_id.split("_")[1]
    return f"CELL#{gh}", f"HZ#{hazard_id}"


def pass_key(hazard_id: str, drive_id: str, crossing_seq: int) -> tuple[str, str]:
    return f"HZ#{hazard_id}", f"PASS#{drive_id}#{int(crossing_seq):03d}"


def drive_key(drive_id: str) -> tuple[str, str]:
    return f"DRIVE#{drive_id}", "META"


def run_key(run_id: str) -> tuple[str, str]:
    return f"RUN#{run_id}", "META"


def region_key(region: str, gh6: str) -> tuple[str, str]:
    return f"REGION#{region}", f"CELL#{gh6}"


def strip_keys(item: dict) -> dict:
    return {k: v for k, v in item.items() if k not in ("pk", "sk")}


def with_keys(item: dict, pk: str, sk: str) -> dict:
    return {"pk": pk, "sk": sk, **strip_keys(item)}
