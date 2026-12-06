import hashlib
from enum import StrEnum

from ripple_contracts.hashing import canonical_text
from ripple_contracts.world import (
    W_MAP_SHA256,
    W_MAP_VERSION,
    Horizon,
    RecordRule,
    Region,
    Scope,
)

type Json = dict[str, object]

REGISTRATION = "7.5 R-1"
REGISTERED_ON = "2026-12-06"
REGISTRATION_SHA256 = "69b4af4f927280c4fcc5418b49f313bef1eadd56a42e57618c2886e0c07d2469"


class Arm(StrEnum):
    W0 = "W0"
    W1 = "W1"
    W2 = "W2"
    W_CHANNEL = "W-channel"
    W_RECORD = "W-record"
    W = "W"


class Reading(StrEnum):
    STRICTLY_BEFORE = "strictly_before"
    ALL_BUT_ONE = "all_but_one"


BASELINE_ARMS = (Arm.W0, Arm.W1, Arm.W2)
RIPPLE_ARMS = (Arm.W_CHANNEL, Arm.W_RECORD, Arm.W)
FORWARD_ONLY_ARMS = ("WJ",)
HORIZONS = (Horizon.H1, Horizon.H5)
PRIMARY_HORIZON = Horizon.H5
PRIMARY_READING = Reading.STRICTLY_BEFORE
LEVEL = 0.80
Z80 = 1.2815515655446004
NOT_WORSE_MARGIN = 0.05
P_NOT_WORSE = 0.90
MIN_EVENTS = 10
COVERAGE_RANGE = (0.70, 0.90)
BOOTSTRAP_DRAWS = 10_000
BOOTSTRAP_SEED = 20261206
N_RUNS = 10_000
SCOPE = Scope.STANDARD
REGION = Region.GLOBAL
VERSION_ID = "yours"
RECORD_RULE = RecordRule(gamma=1.0, min_events=3, k=4.0, cap=0.6)
PRIOR_EVENTS = 1.0
REGISTRY_VERSION = "world-registry-1"
REGISTRY_SHA256 = "8f05397afcfb40bbf5b15ba3a076da1d395f007e8b58f4e479903bf6cb7b637f"
DRIFT_TOLERANCE: dict[str, float] = {
    "spearman": 0.05,
    "direction": 0.05,
    "coverage": 0.05,
    "interval_skill": 0.05,
}
HONESTY = (
    "Gamma and the record rule are hand-set and frozen before the first score, not fitted on "
    "the scored events. The main reading uses only events that ended before each scored event, "
    "so the earliest events cannot be scored, and the simple rules W1 and W2 get the same "
    "earlier events. The events are few and some overlap in time. This gauge can show that "
    "Ripple's figures are not worse than the simple rules; it cannot prove a small edge. The "
    "all-but-one companion scores more events but its channel priors and sensitivities can "
    "include the scored event's own prices, so it is never used for the statements."
)
KNOWN_BIAS = (
    "The S&P 500 roster is today's list, so names that left the index are missing from the "
    "record, and stocks enter only for events after their prices begin."
)
ROLE = (
    "Internal gauge. It never gates, hides, labels or badges a user answer, and no product code "
    "reads it. A poor reading opens a tuning proposal (a new W-MAP or shrinkage version, "
    "registered before its own replay); it changes nothing on screen by itself."
)


def _arms() -> Json:
    return {
        Arm.W0.value: "No move: the point is zero and the 80% range is plus or minus z80 times the "
        "target's usual swing at that horizon, from its sensitivity window ending the day "
        "before the event.",
        Arm.W1.value: "Market rule: the S&P 500's mean move over the reading's analogue events of "
        "the same type (never k), times the target's market sensitivity (its equity_risk "
        "coefficient); range as W0 around that point. No event of the type gives the W0 point.",
        Arm.W2.value: "Sector rule: the mean total move of the target's sector fund over the "
        "reading's analogue events of the same type (never k); a row without a sector fund is "
        "its own group; range as W0 around that point. A group with no such event falls back "
        "to the W1 point.",
        Arm.W_CHANNEL.value: "Ripple's channel estimate only: replay_world with path channel, code "
        "only, curated event type and features, the offline default reach, sensitivities "
        "ending the day before the event.",
        Arm.W_RECORD.value: "The entity's own event record only: replay_world with path record; "
        "a target with fewer record events than the rule's min_events takes W2.",
        Arm.W.value: "The mix of section 4.5: replay_world with path mix.",
        "WJ": "W plus the channel judge. Forward-only, on events after the model's cutoff, from "
        "packs sealed before the first affected session using official statements only; first "
        "checkpoint at 10 informed events. Registered here and never scored by this replay.",
    }


def _metrics() -> Json:
    return {
        "unit": "Per event across that event's scored targets, then the mean over events.",
        "spearman": "Rank correlation of an arm's point with the realised move at h1 and h5; a "
        "constant point has zero; yield rows are left out; an event with fewer than two "
        "ranked targets has none and does not count toward min_events.",
        "direction": "Share of ring 0 and of ring 1 targets whose point has the realised move's "
        "sign, at h1 and h5; a zero point never hits; an event with no target in the ring "
        "adds nothing to that ring's mean.",
        "coverage": "Share of targets whose realised move lies inside the arm's 80% range, at h1 "
        "and h5.",
        "interval": "Mean interval score at level 0.80: width plus 2 / 0.2 times the distance "
        "outside the range; yield rows are left out.",
        "interval_skill": "One minus the arm's mean interval score over W0's, per event: above "
        "zero is better than no move.",
        "outcome": "Realised total move: the target's raw local move over its record window for "
        "the event, that is its record entry plus, when the record is relative to the market, "
        "the S&P 500's move over the same paired US sessions that the record subtracted; "
        "percent of log return, basis points for yields.",
    }


def registration_rules() -> Json:
    rule = RECORD_RULE
    return {
        "registration": REGISTRATION,
        "registered_on": REGISTERED_ON,
        "role": ROLE,
        "arms": _arms(),
        "scored_arms": [a.value for a in Arm],
        "forward_only_arms": list(FORWARD_ONLY_ARMS),
        "out_of_sample": {
            Reading.STRICTLY_BEFORE.value: "Main reading. For event k the tables are built with "
            "WP1's builders as of the trading day before k's first session, from the library's "
            "other events whose 20-session window ended by then, and assembly is called with "
            "strictly_before set to k's first session; channel moves, records, channel priors "
            "and sensitivities all end before k. The statements use this reading only.",
            Reading.ALL_BUT_ONE.value: "Contaminated companion. Today's tables with "
            "exclude_event set to k: k's channel moves and every target's entry for k are "
            "removed before analogue weights, record weights and selection, but channel priors "
            "and sensitivities (big-news days, swings, coefficients) can include k's prices. "
            "Reported beside the main reading and never used for the statements.",
            "primary": PRIMARY_READING.value,
            "statements_use": [PRIMARY_READING.value],
        },
        "event": {
            "versions": f"one version, {VERSION_ID}, with the event's own curated type and "
            "features",
            "as_of": "the trading day before k (main reading); the replay's as-of (companion)",
            "scope": SCOPE.value,
            "region": REGION.value,
            "judgements": "neutral for every channel with the registry's offline default reach "
            "for the event type; no judge",
            "declined": "an event whose inputs lack a channel prior, or that assembly declines "
            "because no analogue window ended before its as-of (NoAnalogueError), is listed "
            "as not scored with its reason; any other error, "
            "and any spec the leak guard refuses, stops the replay",
        },
        "horizons": [h.value for h in HORIZONS],
        "primary_horizon": PRIMARY_HORIZON.value,
        "metrics": _metrics(),
        "not_worse": {
            "arm": Arm.W.value,
            "against": Arm.W2.value,
            "metric": f"spearman {PRIMARY_HORIZON.value}",
            "margin": NOT_WORSE_MARGIN,
            "probability": P_NOT_WORSE,
            "min_events": MIN_EVENTS,
            "reading": PRIMARY_READING.value,
            "rule": "met when the share of event-level resamples whose mean Spearman of W minus "
            "W2 exceeds minus the margin is at least the probability, with at least min_events "
            "scored events",
        },
        "coverage": {
            "arm": Arm.W.value,
            "level": LEVEL,
            "range": list(COVERAGE_RANGE),
            "horizon": PRIMARY_HORIZON.value,
            "min_events": MIN_EVENTS,
            "reading": PRIMARY_READING.value,
            "rule": "met when the mean over events of the share of targets inside W's 80% range "
            "lies within the range, with at least min_events scored events",
        },
        "bootstrap": {"unit": "event", "draws": BOOTSTRAP_DRAWS, "seed": BOOTSTRAP_SEED},
        "engine": {
            "n_runs": N_RUNS,
            "stage": "final",
            "seed": "world_seed(spec hash, final, n_runs)",
            "z80": Z80,
        },
        "frozen_inputs": {
            "record_rule": {
                "gamma": rule.gamma,
                "min_events": rule.min_events,
                "k": rule.k,
                "cap": rule.cap,
            },
            "prior_events": PRIOR_EVENTS,
            "registry_version": REGISTRY_VERSION,
            "registry_sha256": REGISTRY_SHA256,
            "wmap_version": W_MAP_VERSION,
            "wmap_sha256": W_MAP_SHA256,
        },
        "drift_tolerance": dict(DRIFT_TOLERANCE),
        "honesty": HONESTY,
        "known_bias": KNOWN_BIAS,
    }


def registration_sha256() -> str:
    return hashlib.sha256(canonical_text(registration_rules()).encode("utf-8")).hexdigest()
