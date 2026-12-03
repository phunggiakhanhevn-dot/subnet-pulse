#!/usr/bin/env python3
"""Read-only collector for Subnet Pulse.

Pulls a consistent snapshot from the public finney RPC (no wallet, no keys,
no signing) and writes web/data/latest.json for the static dashboard.

Usage:
  python collect.py
  python collect.py --endpoint wss://entrypoint-finney.opentensor.ai:443
  python collect.py --block 9641567 --history-blocks 7200
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import bittensor as bt

from metrics import (
    RAO,
    build_digest,
    decode_name,
    emission_shares,
    fixed_u128,
    gini,
    moving_price,
    rao_to_tokens,
    topk_shares,
    weight_copy_stats,
)

DEFAULT_ENDPOINT = "wss://entrypoint-finney.opentensor.ai:443"
DEFAULT_HISTORY_BLOCKS = 7200  # 12s * 7200 ≈ 1 day
ICT = timezone(timedelta(hours=7))
ROOT = Path(__file__).resolve().parent


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def parse_identity(raw: Any) -> dict[str, str] | None:
    if not raw or not isinstance(raw, dict):
        return None
    out = {}
    for key in (
        "subnet_name",
        "github_repo",
        "subnet_contact",
        "subnet_url",
        "discord",
        "description",
        "name",
        "url",
    ):
        val = raw.get(key)
        if val in (None, "", "~"):
            continue
        text = decode_name(val)
        if text:
            out[key] = text
    return out or None


def neuron_name(identities: list, uid: int) -> str | None:
    if uid < 0 or uid >= len(identities):
        return None
    ident = identities[uid]
    if not ident:
        return None
    if isinstance(ident, dict):
        return decode_name(ident.get("name") or ident.get("subnet_name") or "") or None
    return None


async def fetch_weights(snap, netuids: list[int], concurrency: int = 8) -> dict[int, dict[int, dict[int, float]]]:
    sem = asyncio.Semaphore(concurrency)
    out: dict[int, dict[int, dict[int, float]]] = {}
    errors = 0

    async def one(netuid: int) -> None:
        nonlocal errors
        async with sem:
            for attempt in range(2):
                try:
                    rows = await snap.weights.weights(netuid=netuid)
                    parsed: dict[int, dict[int, float]] = {}
                    if rows:
                        for uid, row in rows.items():
                            parsed[int(uid)] = {int(t): float(w) for t, w in (row or {}).items()}
                    out[netuid] = parsed
                    return
                except Exception as exc:  # noqa: BLE001 — want the next subnet, not a crash
                    if attempt == 0:
                        await asyncio.sleep(0.4)
                    else:
                        errors += 1
                        log(f"  weights failed for SN{netuid}: {type(exc).__name__}: {exc}")
                        out[netuid] = {}

    await asyncio.gather(*[one(n) for n in netuids])
    if errors:
        log(f"  weight errors: {errors}/{len(netuids)}")
    return out


async def load_snapshot(client, block: int, want_weights: bool) -> dict[str, Any]:
    snap = await client.at(block)
    t0 = time.time()
    allmg = await snap.runtime(bt.runtime_api.SubnetInfoRuntimeApi.get_all_metagraphs, [])
    log(f"  get_all_metagraphs at #{block}: {len(allmg)} subnets in {time.time()-t0:.1f}s")

    ST = bt.storage.SubtensorModule
    enabled_pairs = await snap.query_map(ST.SubnetEmissionEnabled)
    burned_pairs = await snap.query_map(ST.MinerBurned)
    enabled = {int(k): bool(v) for k, v in enabled_pairs}
    burned = {int(k): fixed_u128(v) for k, v in burned_pairs}
    gate_bar = fixed_u128(await snap.query(ST.EmissionGateBar))
    gate_exp = fixed_u128(await snap.query(ST.EmissionGateExponent))
    bar_rank = int(await snap.query(ST.EmissionBarRank))
    tao_weight = fixed_u128(await snap.query(ST.TaoWeight))
    stake_threshold = rao_to_tokens(await snap.query(ST.StakeThreshold))
    try:
        block_emission_rao = int(
            await snap.runtime(bt.runtime_api.SubnetInfoRuntimeApi.get_block_emission, [])
        )
    except Exception:
        block_emission_rao = int(await snap.query(ST.BlockEmission) or 0)
    ts = await snap.chain.timestamp()
    try:
        spot_prices = await snap.prices.alpha_prices()
    except Exception as exc:  # noqa: BLE001
        log(f"  alpha_prices skipped: {type(exc).__name__}: {exc}")
        spot_prices = {}

    netuids = [int(mg["netuid"]) for mg in allmg]
    weights: dict[int, dict[int, dict[int, float]]] = {}
    if want_weights:
        t0 = time.time()
        weights = await fetch_weights(snap, [n for n in netuids if n != 0] + ([0] if 0 in netuids else []))
        log(f"  weights for {len(weights)} subnets in {time.time()-t0:.1f}s")

    share_rows = []
    for mg in allmg:
        nid = int(mg["netuid"])
        share_rows.append(
            {
                "netuid": nid,
                "moving_price": moving_price(mg.get("moving_price")),
                "enabled": bool(enabled.get(nid, False)) and nid != 0,
                "miner_burned": burned.get(nid, 0.0),
            }
        )
    shares = emission_shares(share_rows, theta=gate_bar, exponent=gate_exp)

    subnets = []
    for mg in allmg:
        nid = int(mg["netuid"])
        name = decode_name(mg.get("name")) or (f"root" if nid == 0 else f"SN{nid}")
        symbol = decode_name(mg.get("symbol"))
        identity = parse_identity(mg.get("identity"))
        permits = list(mg.get("validator_permit") or [])
        total_stake = [rao_to_tokens(x) for x in (mg.get("total_stake") or [])]
        hotkeys = list(mg.get("hotkeys") or [])
        identities = list(mg.get("identities") or [])
        n_uid = int(mg.get("num_uids") or len(hotkeys) or 0)
        validator_uids = [i for i, p in enumerate(permits) if p]
        validator_count = len(validator_uids)
        val_stake = [total_stake[i] if i < len(total_stake) else 0.0 for i in validator_uids]
        all_stake_shares = topk_shares(total_stake, ks=(1, 5, 10))
        val_stake_shares = topk_shares(val_stake, ks=(1, 5))

        wrows = weights.get(nid, {})
        # Only compare permitted validators that actually set a row
        permitted_rows = {uid: wrows[uid] for uid in validator_uids if uid in wrows}
        # If a permitted validator has no row, it still counts as skipped
        for uid in validator_uids:
            if uid not in permitted_rows:
                permitted_rows[uid] = {}
        stakes_by_uid = {uid: (total_stake[uid] if uid < len(total_stake) else 0.0) for uid in validator_uids}
        copy = weight_copy_stats(permitted_rows, stakes_by_uid)

        similar = []
        for pair in copy["similar_pairs"]:
            a, b = pair["a"], pair["b"]
            similar.append(
                {
                    "a_uid": a,
                    "b_uid": b,
                    "a_hotkey": hotkeys[a] if a < len(hotkeys) else None,
                    "b_hotkey": hotkeys[b] if b < len(hotkeys) else None,
                    "a_name": neuron_name(identities, a),
                    "b_name": neuron_name(identities, b),
                    "cosine": pair["cosine"],
                }
            )

        share = shares.get(nid, {"emission_share": 0.0, "demand_share": 0.0, "burn_adjusted_share": 0.0})
        block_emission_tao = block_emission_rao / RAO
        # ~blocks per day from 12s slots; used only as an estimate, labelled as such
        est_tao_per_day = share["emission_share"] * block_emission_tao * DEFAULT_HISTORY_BLOCKS if nid != 0 else 0.0

        subnets.append(
            {
                "netuid": nid,
                "name": name,
                "symbol": symbol or None,
                "identity": identity,
                "is_root": nid == 0,
                "emission_enabled": bool(enabled.get(nid, False)),
                "commit_reveal_enabled": bool(mg.get("commit_reveal_weights_enabled")),
                "tempo": int(mg.get("tempo") or 0),
                "moving_price": moving_price(mg.get("moving_price")),
                "spot_price": float(spot_prices.get(nid)) if nid in (spot_prices or {}) else None,
                "miner_burned": burned.get(nid, 0.0),
                "emission_share": share["emission_share"] if nid != 0 else 0.0,
                "demand_share": share["demand_share"] if nid != 0 else 0.0,
                "burn_adjusted_share": share.get("burn_adjusted_share", 0.0) if nid != 0 else 0.0,
                "tao_in_emission_rao": int(mg.get("tao_in_emission") or 0),
                "tao_in_rao": int(mg.get("tao_in") or 0),
                "est_tao_per_day": est_tao_per_day,
                "neuron_count": n_uid,
                "max_validators": int(mg.get("max_validators") or 0),
                "validator_count": validator_count,
                "total_stake_weight": sum(total_stake),
                "stake_gini": gini(total_stake),
                "stake_top1": all_stake_shares[1],
                "stake_top5": all_stake_shares[5],
                "stake_top10": all_stake_shares[10],
                "validator_stake_gini": gini(val_stake),
                "validator_stake_top1": val_stake_shares[1],
                "copy_suspicion": copy["copy_suspicion"],
                "copy_max_cosine": copy["copy_max_cosine"],
                "copy_pairs_ge_99": copy["copy_pairs_ge_99"],
                "copy_pairs_ge_95": copy["copy_pairs_ge_95"],
                "copy_validators_compared": copy["copy_validators_compared"],
                "copy_validators_skipped": copy["copy_validators_skipped"],
                "similar_pairs": similar,
                "owner_hotkey": mg.get("owner_hotkey"),
                "registered_at": int(mg.get("network_registered_at") or 0) or None,
            }
        )

    iso = None
    unix = None
    if isinstance(ts, dict):
        unix = ts.get("unix")
        iso = ts.get("iso")
    if not iso and unix:
        iso = datetime.fromtimestamp(float(unix), tz=timezone.utc).isoformat()

    return {
        "block": block,
        "timestamp_iso": iso,
        "timestamp_unix": unix,
        "block_emission_tao": block_emission_rao / RAO,
        "tao_weight": tao_weight,
        "stake_threshold_tao": stake_threshold,
        "emission_gate": {"bar": gate_bar, "exponent": gate_exp, "rank": bar_rank},
        "subnets": subnets,
    }


def attach_deltas(current: list[dict[str, Any]], previous: list[dict[str, Any]] | None) -> None:
    prev = {int(s["netuid"]): s for s in (previous or [])}
    fields = (
        "emission_share",
        "demand_share",
        "stake_gini",
        "stake_top1",
        "stake_top5",
        "copy_suspicion",
        "copy_max_cosine",
        "validator_count",
        "est_tao_per_day",
        "total_stake_weight",
        "moving_price",
    )
    for s in current:
        old = prev.get(int(s["netuid"]))
        for f in fields:
            s[f"{f}_prev"] = old.get(f) if old else None
            now, then = s.get(f), (old.get(f) if old else None)
            if now is None or then is None:
                s[f"{f}_delta"] = None
            else:
                s[f"{f}_delta"] = now - then


def iso_to_ict(iso: str | None) -> str | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.astimezone(ICT).isoformat()
    except ValueError:
        return None



def _median(xs: list[float]) -> float | None:
    if not xs:
        return None
    ys = sorted(xs)
    mid = len(ys) // 2
    if len(ys) % 2:
        return ys[mid]
    return (ys[mid - 1] + ys[mid]) / 2


def _totals(subnets: list[dict[str, Any]]) -> dict[str, Any]:
    non_root = [s for s in subnets if not s.get("is_root")]
    copy_vals = [s["copy_suspicion"] for s in non_root if s.get("copy_suspicion") is not None]
    max_cos = [s["copy_max_cosine"] for s in non_root if s.get("copy_max_cosine") is not None]
    return {
        "subnets": len(subnets),
        "subnets_non_root": len(non_root),
        "emission_enabled": sum(1 for s in non_root if s.get("emission_enabled")),
        "validators": sum(s.get("validator_count") or 0 for s in subnets),
        "emission_share_sum": sum(s.get("emission_share") or 0 for s in non_root),
        "copy_compared": len(copy_vals),
        "median_copy_suspicion": _median(copy_vals),
        "subnets_max_cosine_ge_99": sum(1 for x in max_cos if x >= 0.99),
        "subnets_max_cosine_lt_95": sum(1 for x in max_cos if x < 0.95),
    }


def build_document(endpoint: str, current: dict[str, Any], previous: dict[str, Any] | None, history_blocks: int, history_error: str | None) -> dict[str, Any]:
    attach_deltas(current["subnets"], previous["subnets"] if previous else None)
    prev_by = {int(s["netuid"]): s for s in (previous["subnets"] if previous else [])}
    digest = build_digest(current["subnets"], prev_by) if previous else []
    non_root = [s for s in current["subnets"] if not s.get("is_root")]
    return {
        "schema": 1,
        "brand": "VN Data Tools",
        "product": "Subnet Pulse",
        "network": "finney",
        "endpoint": endpoint,
        "collected_at_utc": current.get("timestamp_iso"),
        "collected_at_ict": iso_to_ict(current.get("timestamp_iso")),
        "block": current["block"],
        "block_time_sec": 12.0,
        "block_emission_tao": current["block_emission_tao"],
        "tao_weight": current["tao_weight"],
        "stake_threshold_tao": current["stake_threshold_tao"],
        "emission_gate": current["emission_gate"],
        "compare_block": previous["block"] if previous else None,
        "compare_at_utc": previous.get("timestamp_iso") if previous else None,
        "compare_at_ict": iso_to_ict(previous.get("timestamp_iso")) if previous else None,
        "compare_age_blocks": (current["block"] - previous["block"]) if previous else None,
        "compare_requested_blocks": history_blocks,
        "compare_error": history_error,
        "compare_note": (
            f"Pinned to chain state {history_blocks} blocks earlier (~1 day at 12s slots)."
            if previous
            else "No previous snapshot: day-over-day fields are empty."
        ),
        "totals": _totals(current["subnets"]),
        "digest": digest,
        "subnets": current["subnets"],
        "methodology": {
            "emission_share": "dTAO TAO emission share from EMA (moving) price, miner-burn adjustment, and the on-chain emission gate (see README).",
            "stake_concentration": "Gini and top-k shares of metagraph total_stake (alpha + TAO×TaoWeight) across neurons with positive stake.",
            "copy_suspicion": "Stake-weighted mean of each permitted validator's highest cosine similarity to another validator, after dropping self-weights. A signal, not proof of copying.",
            "day_over_day": "Same metrics recomputed on a block-pinned snapshot ~7200 blocks earlier.",
        },
    }


async def run(args: argparse.Namespace) -> int:
    endpoint = args.endpoint
    out_path = Path(args.out)
    log(f"Connecting to {endpoint}")
    async with bt.Subtensor(endpoint) as client:
        if args.block:
            block = int(args.block)
        else:
            block = int(await client.finalized_block())
        log(f"Current snapshot at finalized block #{block}")
        current = await load_snapshot(client, block, want_weights=True)

        previous = None
        history_error = None
        hist_block = block - int(args.history_blocks)
        if args.history_blocks > 0 and hist_block > 0:
            log(f"Historical snapshot at block #{hist_block}")
            try:
                previous = await load_snapshot(client, hist_block, want_weights=True)
            except Exception as exc:  # noqa: BLE001
                history_error = f"{type(exc).__name__}: {exc}"
                log(f"Historical snapshot failed: {history_error}")

    doc = build_document(endpoint, current, previous, int(args.history_blocks), history_error)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=2, allow_nan=False))
    tmp.replace(out_path)
    log(f"Wrote {out_path} ({out_path.stat().st_size} bytes, {len(doc['subnets'])} subnets, digest={len(doc['digest'])})")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Collect a Subnet Pulse snapshot from the public finney RPC.")
    p.add_argument("--endpoint", default=DEFAULT_ENDPOINT, help="Public finney websocket RPC")
    p.add_argument("--block", type=int, default=None, help="Pin the current snapshot to this block (default: latest finalized)")
    p.add_argument("--history-blocks", type=int, default=DEFAULT_HISTORY_BLOCKS, help="Blocks earlier for the day-over-day compare (0 to skip)")
    p.add_argument("--out", default=str(ROOT / "web" / "data" / "latest.json"))
    args = p.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
