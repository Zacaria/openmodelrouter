"""Fusion effort tiers: the versioned decision table (fusion_policy.json), read once at startup.

A tier is a cost weight plus the plans it allows (GitHub Copilot Fusion). The weight scales the decider score
cuts: weight 1.0 keeps the default cuts, a lower weight sends more turns to stronger models. `quality_for`
returns the quality level and the rule written in the receipt. `workflow_for` picks the plan of a turn that
edited code: Cascade when the draft came from a model below the tier's strongest quality, Critique when the
draft already came from the strongest one and the tier allows Critique, Single otherwise.
"""

import json
import math
import sys
from pathlib import Path

TIERS = ("standard", "high", "max")


def policy_path():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "fusion_policy.json"


def validate(policy):
    def require(ok):
        if not ok:
            raise ValueError("invalid_fusion_policy")

    require(isinstance(policy, dict) and isinstance(policy.get("version"), str) and policy["version"])
    cut = policy.get("decider_cut")
    require(
        isinstance(cut, list)
        and len(cut) == 2
        and all(type(x) in (int, float) and 0 < x < 1 for x in cut)
        and cut[0] < cut[1]
    )
    require(isinstance(policy.get("tiers"), dict) and set(policy["tiers"]) == set(TIERS))
    for tier in policy["tiers"].values():
        require(isinstance(tier, dict))
        require(type(tier.get("cost_weight")) in (int, float) and 0 < tier["cost_weight"] <= 1)
        q = tier.get("qualities")
        require(isinstance(q, list) and q and all(type(x) is int and x in (1, 2, 3) for x in q) and q == sorted(set(q)))
        c = tier.get("cascade")
        require(
            c is None
            or (
                isinstance(c, dict)
                and type(c.get("judge_quality")) is int
                and c.get("judge_quality") in (1, 2, 3)
                and type(c.get("repair_quality")) is int
                and c.get("repair_quality") in (1, 2, 3)
            )
        )
        k = tier.get("critique")
        require(
            k is None
            or (
                isinstance(k, dict)
                and isinstance(k.get("reviewers"), list)
                and 2 <= len(k["reviewers"]) <= 3
                and all(isinstance(r, str) and r for r in k["reviewers"])
            )
        )
    return policy


def load_policy(path=None):
    return validate(json.loads(Path(path or policy_path()).read_text()))


def quality_for(policy, tier_name, score, decided):
    """(quality, rule) for one decision. score is the decider's 0–1 score or None; decided its own level."""
    tier = policy["tiers"][tier_name]
    weight = tier["cost_weight"]
    low, high = (c * weight for c in policy["decider_cut"])
    if type(score) in (int, float) and math.isfinite(score):
        quality = 1 if score < low else 2 if score < high else 3
        rule = f"{policy['version']} {tier_name}: score {score:.3f}, cuts {low:.3f}/{high:.3f} -> {quality}"
    else:
        quality = decided
        rule = f"{policy['version']} {tier_name}: no score, decider level {decided}"
    allowed = tier["qualities"]
    if quality not in allowed:
        quality = min((q for q in allowed if q >= quality), default=allowed[-1])
        rule += f", allowed {allowed} -> {quality}"
    return quality, rule


def workflow_for(policy, tier_name, draft_quality):
    """'cascade', 'critique' or 'single' for a turn that edited code."""
    tier = policy["tiers"][tier_name]
    if tier["cascade"] and draft_quality < tier["qualities"][-1]:
        return "cascade"
    if tier["critique"]:
        return "critique"
    return "single"
