import math
import unittest

from metrics import (
    build_digest,
    clean_weight_row,
    cosine,
    decode_name,
    emission_shares,
    fixed_u128,
    gini,
    moving_price,
    rao_to_tokens,
    topk_shares,
    weight_copy_stats,
)


class TestDecoders(unittest.TestCase):
    def test_name_bytes(self):
        self.assertEqual(decode_name([65, 112, 101, 120]), "Apex")
        self.assertEqual(decode_name("Chutes"), "Chutes")
        self.assertEqual(decode_name(None), "")

    def test_fixed_points(self):
        self.assertAlmostEqual(moving_price({"bits": 22450772}), 22450772 / 2**32, places=15)
        self.assertAlmostEqual(fixed_u128({"bits": 3 * 2**64}), 3.0, places=12)
        self.assertEqual(rao_to_tokens(1_000_000_000), 1.0)


class TestGini(unittest.TestCase):
    def test_equal(self):
        self.assertAlmostEqual(gini([5, 5, 5, 5]), 0.0, places=12)

    def test_single(self):
        self.assertEqual(gini([10]), 0.0)

    def test_empty(self):
        self.assertIsNone(gini([]))
        self.assertIsNone(gini([0, 0]))

    def test_all_on_one(self):
        # Among positive holders: a single holder → 0. Including a dominant
        # split: [1, 0, 0, 0] drops zeros, so also 0. Use [9, 1] instead.
        g = gini([9, 1])
        self.assertGreater(g, 0.3)
        self.assertLess(g, 0.5)

    def test_topk(self):
        shares = topk_shares([50, 30, 10, 10], ks=(1, 2, 10))
        self.assertAlmostEqual(shares[1], 0.5)
        self.assertAlmostEqual(shares[2], 0.8)
        self.assertAlmostEqual(shares[10], 1.0)


class TestCosineAndCopy(unittest.TestCase):
    def test_identical(self):
        v = {1: 0.5, 2: 0.5}
        self.assertAlmostEqual(cosine(v, v), 1.0, places=12)

    def test_orthogonal(self):
        self.assertAlmostEqual(cosine({1: 1.0}, {2: 1.0}), 0.0, places=12)

    def test_clean_drops_self(self):
        row = clean_weight_row(7, {7: 0.5, 1: 0.25, 2: 0.25})
        self.assertIsNotNone(row)
        self.assertNotIn(7, row)
        self.assertAlmostEqual(sum(row.values()), 1.0, places=12)

    def test_clean_self_only(self):
        self.assertIsNone(clean_weight_row(3, {3: 1.0}))

    def test_copy_identical_rows(self):
        rows = {
            1: {10: 0.6, 11: 0.4},
            2: {10: 0.6, 11: 0.4},
            3: {12: 1.0},
        }
        stakes = {1: 100, 2: 100, 3: 1}
        stats = weight_copy_stats(rows, stakes)
        self.assertAlmostEqual(stats["copy_max_cosine"], 1.0, places=12)
        self.assertEqual(stats["copy_pairs_ge_99"], 1)
        self.assertEqual(stats["copy_validators_compared"], 3)
        # stake-weighted mean of max sims: uids 1 and 2 have max=1, uid 3 has ~0
        self.assertGreater(stats["copy_suspicion"], 0.9)


class TestEmissionShares(unittest.TestCase):
    def test_equal_prices_no_gate_effect_when_theta_tiny(self):
        rows = [
            {"netuid": 1, "moving_price": 0.1, "enabled": True, "miner_burned": 0},
            {"netuid": 2, "moving_price": 0.1, "enabled": True, "miner_burned": 0},
        ]
        # theta far below both shares so gate ≈ 1
        out = emission_shares(rows, theta=1e-12, exponent=3.0)
        self.assertAlmostEqual(out[1]["emission_share"], 0.5, places=10)
        self.assertAlmostEqual(sum(v["emission_share"] for v in out.values()), 1.0, places=12)

    def test_disabled_gets_zero(self):
        rows = [
            {"netuid": 1, "moving_price": 0.2, "enabled": True, "miner_burned": 0},
            {"netuid": 2, "moving_price": 0.8, "enabled": False, "miner_burned": 0},
        ]
        out = emission_shares(rows, theta=1e-12, exponent=3.0)
        self.assertAlmostEqual(out[1]["emission_share"], 1.0, places=10)
        self.assertEqual(out[2]["emission_share"], 0.0)

    def test_gate_boosts_larger_share(self):
        rows = [
            {"netuid": 1, "moving_price": 0.9, "enabled": True, "miner_burned": 0},
            {"netuid": 2, "moving_price": 0.1, "enabled": True, "miner_burned": 0},
        ]
        out = emission_shares(rows, theta=0.2, exponent=3.0)
        # SN1 demand is 0.9; gate should increase its final share further
        self.assertGreater(out[1]["emission_share"], out[1]["demand_share"])
        self.assertAlmostEqual(sum(v["emission_share"] for v in out.values()), 1.0, places=12)


class TestDigest(unittest.TestCase):
    def test_only_real_deltas(self):
        current = [
            {"netuid": 1, "name": "A", "emission_share": 0.10, "stake_gini": 0.5, "copy_suspicion": 0.2, "validator_count": 10},
            {"netuid": 2, "name": "B", "emission_share": 0.05, "stake_gini": 0.4, "copy_suspicion": 0.2, "validator_count": 8},
            {"netuid": 3, "name": "New", "emission_share": 0.01, "stake_gini": 0.3, "copy_suspicion": None, "validator_count": 4},
        ]
        previous = {
            1: {"netuid": 1, "name": "A", "emission_share": 0.08, "stake_gini": 0.5, "copy_suspicion": 0.2, "validator_count": 10},
            2: {"netuid": 2, "name": "B", "emission_share": 0.05, "stake_gini": 0.4, "copy_suspicion": 0.2, "validator_count": 8},
            9: {"netuid": 9, "name": "Gone", "emission_share": 0.02},
        }
        digest = build_digest(current, previous)
        kinds = {(d["kind"], d["netuid"]) for d in digest}
        self.assertIn(("new_subnet", 3), kinds)
        self.assertIn(("removed_subnet", 9), kinds)
        self.assertIn(("emission_share", 1), kinds)
        # SN2 did not move
        self.assertNotIn(("emission_share", 2), kinds)
        emit = next(d for d in digest if d["kind"] == "emission_share" and d["netuid"] == 1)
        self.assertAlmostEqual(emit["delta"], 0.02)
        self.assertAlmostEqual(emit["from"], 0.08)

    def test_emission_moves_not_buried_by_validator_churn(self):
        current, previous = [], {}
        for i in range(1, 20):
            current.append({
                "netuid": i, "name": f"S{i}",
                "emission_share": 0.02 + (0.01 if i == 1 else 0),
                "stake_gini": 0.4, "copy_suspicion": 0.2,
                "validator_count": 10,
            })
            previous[i] = {
                "netuid": i, "name": f"S{i}",
                "emission_share": 0.02, "stake_gini": 0.4,
                "copy_suspicion": 0.2, "validator_count": 9,
            }
        digest = build_digest(current, previous, limit=12)
        kinds = [d["kind"] for d in digest]
        self.assertIn("emission_share", kinds)
        emit = next(d for d in digest if d["kind"] == "emission_share")
        self.assertEqual(emit["netuid"], 1)
        self.assertLessEqual(kinds.count("validator_count"), 3)


if __name__ == "__main__":
    unittest.main()
