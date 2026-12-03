"""Pure metrics for Subnet Pulse. No chain I/O. Every formula is documented in README.md."""

from __future__ import annotations

import math
from typing import Any

RAO = 1_000_000_000  # 1 TAO or 1 alpha = 1e9 rao


def decode_name(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip().strip("\x00")
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", "replace").strip().strip("\x00")
    if isinstance(value, list):
        if not value:
            return ""
        if all(isinstance(x, int) for x in value):
            return bytes(value).decode("utf-8", "replace").strip().strip("\x00")
        return "".join(chr(x) if isinstance(x, int) else str(x) for x in value).strip()
    return str(value).strip()


def fixed_u128(value: Any) -> float:
    """Substrate FixedU128: bits / 2^64."""
    if value is None:
        return 0.0
    if isinstance(value, dict) and "bits" in value:
        return float(value["bits"]) / float(2**64)
    return float(value)


def moving_price(value: Any) -> float:
    """SubnetMovingPrice on finney is encoded as bits / 2^32 (I32F32-style)."""
    if value is None:
        return 0.0
    if isinstance(value, dict) and "bits" in value:
        return float(value["bits"]) / float(2**32)
    return float(value)


def rao_to_tokens(value: Any) -> float:
    if value is None:
        return 0.0
    return float(value) / RAO


def gini(values: list[float] | tuple[float, ...]) -> float | None:
    """Gini coefficient of positive values. 0 = equal, 1 = one holder has all.

    Zeros are dropped so a subnet full of empty UIDs is not automatically
    marked as maximally concentrated. Returns None when there is no stake.
    A single positive value is 0 (no inequality among the holders that exist).
    """
    xs = [float(v) for v in values if v is not None and v > 0]
    n = len(xs)
    if n == 0:
        return None
    if n == 1:
        return 0.0
    xs.sort()
    total = sum(xs)
    if total <= 0:
        return None
    acc = 0.0
    for i, x in enumerate(xs, start=1):
        acc += (2 * i - n - 1) * x
    return acc / (n * total)


def topk_shares(values: list[float] | tuple[float, ...], ks: tuple[int, ...] = (1, 5, 10)) -> dict[int, float | None]:
    xs = sorted((float(v) for v in values if v is not None and v > 0), reverse=True)
    total = sum(xs)
    out: dict[int, float | None] = {}
    for k in ks:
        if total <= 0:
            out[k] = None
        else:
            out[k] = sum(xs[:k]) / total
    return out


def cosine(a: dict[int, float], b: dict[int, float]) -> float:
    keys = set(a) | set(b)
    if not keys:
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for k in keys:
        va = a.get(k, 0.0)
        vb = b.get(k, 0.0)
        dot += va * vb
        na += va * va
        nb += vb * vb
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / math.sqrt(na * nb)


def clean_weight_row(uid: int, row: dict[int, float]) -> dict[int, float] | None:
    """Drop self-weight and renormalize. None if nothing usable remains."""
    cleaned = {int(t): float(w) for t, w in row.items() if int(t) != int(uid) and float(w) > 0}
    total = sum(cleaned.values())
    if total <= 0:
        return None
    return {t: w / total for t, w in cleaned.items()}


def emission_shares(
    rows: list[dict[str, Any]],
    theta: float,
    exponent: float,
) -> dict[int, dict[str, float]]:
    """Official dTAO TAO-emission shares, following docs.bittensor.com/concepts/emissions.

    Steps: price-EMA demand share → miner-burn adjustment → emission gate
    (theta, h from chain storage). Emission-disabled subnets and netuid 0
    should already have been given moving_price 0 / enabled False.
    If every gated weight is 0, the runtime restores ungated (burn-adjusted) shares.
    """
    demand: dict[int, float] = {}
    prices = {}
    for r in rows:
        nid = int(r["netuid"])
        price = float(r.get("moving_price") or 0.0)
        enabled = bool(r.get("enabled"))
        prices[nid] = price if enabled and price > 0 else 0.0
    sum_p = sum(prices.values())
    for nid, price in prices.items():
        demand[nid] = (price / sum_p) if sum_p > 0 else 0.0

    burned = {int(r["netuid"]): min(max(float(r.get("miner_burned") or 0.0), 0.0), 1.0) for r in rows}
    adj = {nid: demand[nid] * (1.0 - burned.get(nid, 0.0)) for nid in demand}
    sum_adj = sum(adj.values())
    if sum_adj > 0:
        adj = {nid: w / sum_adj for nid, w in adj.items()}
    else:
        adj = dict(demand)

    gated: dict[int, float] = {}
    for nid, w in adj.items():
        if w <= 0:
            gated[nid] = 0.0
            continue
        if theta is None or theta <= 0 or exponent is None:
            gate = 1.0
        else:
            gate = 1.0 / (1.0 + (theta / w) ** exponent)
        gated[nid] = w * gate
    sum_g = sum(gated.values())
    if sum_g > 0:
        final = {nid: w / sum_g for nid, w in gated.items()}
    else:
        final = dict(adj)

    out = {}
    for nid in demand:
        out[nid] = {
            "demand_share": demand[nid],
            "burn_adjusted_share": adj[nid],
            "emission_share": final[nid],
        }
    return out


def weight_copy_stats(
    weight_rows: dict[int, dict[int, float]],
    stakes: dict[int, float],
    pair_limit: int = 8,
) -> dict[str, Any]:
    """Stake-weighted copy-suspicion score from validator weight-vector similarity.

    For each validator with a usable (non-self) weight vector, take the highest
    cosine similarity to any other such validator. The suspicion score is the
    stake-weighted mean of those maxima (0..1). This is a similarity signal,
    not proof of weight-copying.
    """
    vecs: dict[int, dict[int, float]] = {}
    skipped_empty = 0
    for uid, row in weight_rows.items():
        cleaned = clean_weight_row(int(uid), row or {})
        if cleaned is None:
            skipped_empty += 1
        else:
            vecs[int(uid)] = cleaned

    uids = list(vecs)
    result = {
        "copy_suspicion": None,
        "copy_max_cosine": None,
        "copy_pairs_ge_99": 0,
        "copy_pairs_ge_95": 0,
        "copy_validators_compared": len(uids),
        "copy_validators_skipped": skipped_empty,
        "similar_pairs": [],
    }
    if len(uids) < 2:
        return result

    max_sim = {u: 0.0 for u in uids}
    pairs_99 = 0
    pairs_95 = 0
    top_pairs: list[tuple[float, int, int]] = []
    for i, a in enumerate(uids):
        va = vecs[a]
        for b in uids[i + 1 :]:
            c = cosine(va, vecs[b])
            if c > max_sim[a]:
                max_sim[a] = c
            if c > max_sim[b]:
                max_sim[b] = c
            if c >= 0.99:
                pairs_99 += 1
            if c >= 0.95:
                pairs_95 += 1
            top_pairs.append((c, a, b))
    top_pairs.sort(reverse=True)

    acc = 0.0
    wsum = 0.0
    for u in uids:
        w = float(stakes.get(u) or 0.0)
        if w < 0:
            w = 0.0
        acc += max_sim[u] * w
        wsum += w
    if wsum > 0:
        suspicion = acc / wsum
    else:
        suspicion = sum(max_sim.values()) / len(max_sim)

    result["copy_suspicion"] = suspicion
    result["copy_max_cosine"] = max(max_sim.values()) if max_sim else None
    result["copy_pairs_ge_99"] = pairs_99
    result["copy_pairs_ge_95"] = pairs_95
    result["similar_pairs"] = [
        {"a": a, "b": b, "cosine": c} for c, a, b in top_pairs[:pair_limit] if c >= 0.90
    ]
    return result


def build_digest(
    current: list[dict[str, Any]],
    previous: dict[int, dict[str, Any]],
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Day-over-day items from two snapshots. Only includes real measured changes."""
    items: list[dict[str, Any]] = []
    curr_by = {int(s["netuid"]): s for s in current}

    for nid, now in curr_by.items():
        if nid not in previous and nid != 0:
            items.append(
                {
                    "kind": "new_subnet",
                    "netuid": nid,
                    "name": now.get("name") or f"SN{nid}",
                    "emission_share": now.get("emission_share"),
                }
            )
    for nid, old in previous.items():
        if nid not in curr_by and nid != 0:
            items.append(
                {
                    "kind": "removed_subnet",
                    "netuid": nid,
                    "name": old.get("name") or f"SN{nid}",
                    "emission_share": old.get("emission_share"),
                }
            )

    scored: dict[str, list[tuple[float, dict[str, Any]]]] = {
        "emission_share": [],
        "stake_gini": [],
        "copy_suspicion": [],
        "validator_count": [],
    }

    def track(kind: str, now: dict[str, Any], field: str, abs_min: float) -> None:
        nid = int(now["netuid"])
        old = previous.get(nid)
        if not old:
            return
        a, b = old.get(field), now.get(field)
        if a is None or b is None:
            return
        delta = float(b) - float(a)
        if abs(delta) < abs_min:
            return
        scored[kind].append(
            (
                abs(delta),
                {
                    "kind": kind,
                    "netuid": nid,
                    "name": now.get("name") or f"SN{nid}",
                    "from": a,
                    "to": b,
                    "delta": delta,
                },
            )
        )

    for now in current:
        if int(now["netuid"]) == 0:
            continue
        track("emission_share", now, "emission_share", 0.0005)  # 5 bps of network
        track("stake_gini", now, "stake_gini", 0.02)
        track("copy_suspicion", now, "copy_suspicion", 0.05)
        track("validator_count", now, "validator_count", 1.0)

    # Mix kinds so a flood of ±1 validator-count changes cannot bury emission moves.
    # Raw |delta| is not comparable across kinds.
    quotas = {
        "emission_share": 5,
        "copy_suspicion": 3,
        "stake_gini": 2,
        "validator_count": 3,
    }
    picked = items[:]
    seen = {(i["kind"], i["netuid"]) for i in picked}
    leftovers: list[tuple[float, dict[str, Any]]] = []
    for kind, quota in quotas.items():
        bucket = scored[kind]
        bucket.sort(key=lambda x: x[0], reverse=True)
        # Validator-count ±1 is usually noise; prefer |delta| >= 2 first.
        if kind == "validator_count":
            big = [x for x in bucket if x[0] >= 2]
            small = [x for x in bucket if x[0] < 2]
            bucket = big + small
        taken = 0
        for item in bucket:
            key = (item[1]["kind"], item[1]["netuid"])
            if key in seen:
                continue
            if taken < quota and len(picked) < limit:
                picked.append(item[1])
                seen.add(key)
                taken += 1
            else:
                leftovers.append(item)
    leftovers.sort(key=lambda x: x[0], reverse=True)
    for _, item in leftovers:
        if len(picked) >= limit:
            break
        # Do not pad the digest with tiny validator-count churn.
        if item["kind"] == "validator_count" and abs(item["delta"]) < 2:
            continue
        key = (item["kind"], item["netuid"])
        if key in seen:
            continue
        picked.append(item)
        seen.add(key)
    return picked
