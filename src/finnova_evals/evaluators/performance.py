"""Pillar 3: performance evals (latency P50/P95/P99, throughput, reliability,
error rate, timeout rate).

A PM does not build load tests, but must know how each number is produced.
This module runs a seeded load-test SIMULATION of 20,000 requests using:
  * the token profile measured on the golden-dataset run (bigger prompts and
    longer answers -> slower), and
  * measured Claude latencies when running with Claude (bootstrapped), or a
    documented latency model in offline mode.
In production, replace it with real numbers from Langfuse observations
(latency, timeToFirstToken) and your API gateway / AIOps dashboards.
"""
from __future__ import annotations

import random
import statistics
from dataclasses import dataclass

from ..config import REQUEST_TIMEOUT_S, VERSIONS


@dataclass(frozen=True)
class ServingProfile:
    tail_prob: float              # chance of a slow request (cold cache, provider congestion)
    upstream_error_prob: float    # 4xx/5xx from a dependency (LLM API, core banking API)
    outage_minutes_per_month: float
    cache_hit_rate: float         # FAQ / semantic cache answered without an LLM call


PROFILES = {
    "v1_baseline": ServingProfile(tail_prob=0.05, upstream_error_prob=0.006,
                                  outage_minutes_per_month=75, cache_hit_rate=0.0),
    "v2_guarded": ServingProfile(tail_prob=0.012, upstream_error_prob=0.006,
                                 outage_minutes_per_month=15, cache_hit_rate=0.35),
}

MINUTES_PER_MONTH = 30 * 24 * 60


def percentile(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    k = (len(xs) - 1) * p / 100
    f, c = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def simulate(version: str, token_profile: list[tuple[int, int]], measured_latencies: list[float] | None = None,
             n: int = 20_000, seed: int = 42) -> dict:
    cfg, prof = VERSIONS[version], PROFILES[version]
    rng = random.Random(seed)
    latencies, errors, timeouts = [], 0, 0
    for _ in range(n):
        if rng.random() < prof.cache_hit_rate:
            latencies.append(rng.uniform(0.05, 0.15))
            continue
        tin, tout = rng.choice(token_profile)
        if measured_latencies:
            lat = rng.choice(measured_latencies) * rng.lognormvariate(0, 0.15)
        else:
            # retrieval + guardrails + time-to-first-token + generation at ~55 tok/s
            lat = 0.15 + (0.04 if cfg.guardrails else 0) + 0.45 + 0.00025 * tin + tout / 55
            lat *= rng.lognormvariate(0, 0.25)
        if rng.random() < prof.tail_prob:
            lat *= rng.uniform(2.0, 4.5)
        failed = rng.random() < prof.upstream_error_prob
        for _ in range(cfg.retries):
            if not failed:
                break
            lat += 0.4
            failed = rng.random() < 0.05          # retry succeeds 95% of the time
        if failed:
            errors += 1
            continue
        limit = cfg.timeout_s or REQUEST_TIMEOUT_S
        if lat > limit:
            timeouts += 1                         # v2: graceful fallback message; v1: never answered
            continue
        latencies.append(lat)
    mean_service = statistics.mean(latencies)
    capacity = cfg.replicas * cfg.concurrency_per_replica
    return {
        "performance.latency_p50_s": round(percentile(latencies, 50), 3),
        "performance.latency_p95_s": round(percentile(latencies, 95), 3),
        "performance.latency_p99_s": round(percentile(latencies, 99), 3),
        "performance.throughput_qps": round(capacity / mean_service, 1),   # Little's law
        "performance.reliability": round(1 - prof.outage_minutes_per_month / MINUTES_PER_MONTH, 5),
        "performance.error_rate": round(errors / n, 5),
        "performance.timeout_rate": round(timeouts / n, 5),
        "_detail": {
            "requests_simulated": n,
            "latency_source": "measured (Claude)" if measured_latencies else "latency model (offline)",
            "capacity_concurrent": capacity,
            "mean_latency_s": round(mean_service, 3),
            "cache_hit_rate": prof.cache_hit_rate,
            "histogram_s": _histogram(latencies),
        },
    }


def _histogram(xs: list[float], edges=(0.25, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 12)) -> dict[str, int]:
    out, prev = {}, 0.0
    for e in edges:
        out[f"{prev:g}-{e:g}s"] = sum(1 for x in xs if prev <= x < e)
        prev = e
    out[f">{prev:g}s"] = sum(1 for x in xs if x >= prev)
    return out
