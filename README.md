# Subnet Pulse

A read-only health explorer for [Bittensor](https://bittensor.com) subnets. It pulls a block-pinned snapshot from the public finney chain and shows, for every subnet:

- **Emission share** — the subnet’s current share of TAO emission under the dTAO rules
- **Stake concentration** — Gini and top-k shares of stake weight
- **Validator count**
- **Weight-copy suspicion** — how similar validator weight vectors are to each other
- **A day-over-day digest** — the same metrics recomputed ~7,200 blocks earlier

**Live dashboard:** https://subnet-pulse.surge.sh  
**Demo video (1:53):** https://subnet-pulse.surge.sh/demo.mp4  
**Latest snapshot (JSON):** https://subnet-pulse.surge.sh/data/latest.json

Built by **VN Data Tools** for the 2026 Bittensor Global Hackathon, Track 2 (Developer Tools & Infrastructure). MIT licensed.

The tool never asks for a wallet, never holds keys, and never submits an extrinsic. It only reads the public RPC `wss://entrypoint-finney.opentensor.ai:443`.

## Why this exists

Operators, delegates, and subnet owners already have explorers for prices and emissions. What is still awkward to check in one place, from first principles, is *whether consensus looks healthy*: is stake piled on a few keys, are validator weight vectors nearly identical (a classic weight-copying tell), and what changed since yesterday. Subnet Pulse answers those questions from the chain itself and publishes the raw JSON so anyone can audit the numbers.

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python collect.py
python -m http.server 8080 -d web
```

Open http://127.0.0.1:8080. Reproduce a past snapshot with `python collect.py --block <N>`. Unit tests (no chain required): `python -m unittest tests.test_metrics -v`.

`refresh.sh` runs the collector and, if Surge credentials are present, publishes the `web/` folder to `subnet-pulse.surge.sh`. A GitHub Action runs the collector once a day and commits `web/data/latest.json` — no paid infrastructure.

## Methodology

Every number on the dashboard is computed from one finalized block (and, for the digest, one earlier block). The collector uses the official Python Bittensor SDK (`bittensor==11.3.8`): `SubnetInfoRuntimeApi.get_all_metagraphs` for the metagraph, `weights.weights` for validator rows, and storage maps for emission-gate parameters, `MinerBurned`, `SubnetEmissionEnabled`, and `TaoWeight`.

### Emission share

TAO emission is split across subnets by the official dTAO rules ([Emissions](https://www.bittensor.com/docs/concepts/emissions)):

1. `demand_share_i = moving_price_i / Σ moving_price` for emission-enabled subnets with a positive moving (EMA) price. Root (netuid 0) is excluded.
2. `burn_adjusted_share_i = demand_share_i × (1 − MinerBurned_i)`, then renormalize.
3. Apply the on-chain emission gate: `gate_i = 1 / (1 + (theta / burn_adjusted_share_i)^h)`, then renormalize. `theta` (`EmissionGateBar`) and `h` (`EmissionGateExponent`) are read from chain storage, not hard-coded.

If every gated weight is zero, the ungated burn-adjusted shares are restored, matching the runtime fallback. “Est. τ / day” is `emission_share × block_emission × 7,200` and is labelled as an estimate — it is not a settled payout. Pool `tao_in_emission` is also stored in the JSON; it is the liquidity injection, which can differ from the emission share when a subnet is in the buyback regime.

Moving prices use the on-chain `SubnetMovingPrice` encoding (`bits / 2^32`). FixedU128 fields (TaoWeight, MinerBurned, the gate parameters) use `bits / 2^64`.

### Stake concentration

Each neuron’s `total_stake` is the consensus stake weight: alpha staked on the subnet plus root TAO stake scaled by the global `TaoWeight` (currently 0.18 on mainnet). Gini is computed only over **positive** stakes so empty UIDs do not inflate the coefficient. Top-1 / top-5 / top-10 are shares of *all* stake weight on the subnet. A separate Gini over permitted validators is included in the JSON and the detail view.

### Weight-copy suspicion

For every neuron with a validator permit:

1. Load its revealed weight row (mechanism 0).
2. Drop the self-weight and renormalize. Rows that are empty after this step are skipped (they cannot be compared).
3. Compute cosine similarity of the remaining vector against every other usable validator.
4. The **suspicion score** is the stake-weighted mean of each validator’s *highest* similarity (0–1). We also report the maximum cosine and the number of pairs ≥ 0.99 and ≥ 0.95, plus the top pairs at or above 0.90 with hotkeys.

This is a **similarity signal, not proof of weight-copying**. Two honest validators can independently arrive at similar miner rankings. On commit-reveal subnets the latest submitted weights may still be sealed, so the visible matrix can lag.

### Day-over-day digest

The collector repeats the same reads at `block − 7,200` (about one day at 12-second slots) using `client.at(block)`. The digest only lists measured changes above small thresholds (5 basis points of emission share, 0.02 of Gini, 0.05 of copy suspicion, or a change in validator count), plus new or removed subnets. If the historical read fails, the digest is left empty and the error is recorded. Nothing is back-filled or invented.

## Limits

- Point-in-time public chain state, not a live websocket feed.
- Mechanism 0 only. Multi-mechanism subnets are not split out in this version.
- Historical state depends on the public RPC still serving that block.
- Not financial advice, not an official Bittensor product, and not a substitute for reading a subnet’s own incentive code.
- The dashboard marks a subnet “aligned” when max cosine ≥ 0.99 or suspicion ≥ 95%, and “diverse” when max cosine is below 95%. “Concentrated” means Gini ≥ 0.95 or a single neuron holds ≥ 50% of stake weight. Those cutoffs are documented heuristics, not chain rules. On recent snapshots a large majority of subnets fall in the “aligned” bucket — that is a measured property of the revealed weight matrices, not a display bug.

## Project layout

```
collect.py          # read-only collector
metrics.py          # pure functions (shares, Gini, cosine, digest)
tests/              # unit tests, no RPC required
web/                # static dashboard
web/data/latest.json
refresh.sh          # collect + optional Surge publish
.github/workflows/refresh.yml
```

## Hackathon disclosure

This project was built during the 2026 Bittensor Global Hackathon (27 November 2026 – 12 January 2027). It is a new codebase, not a pre-existing product.
