"""
AI-powered root cause analysis for flaky tests.
Uses the Anthropic SDK (one focused call per flaky test) to turn clustered
stack traces and historical trend data into a concise root-cause hypothesis.
"""

from __future__ import annotations
import os
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from pytest_flakehunter.plugin import TestFlakeRecord

from pytest_flakehunter.plugin import extract_frames, extract_error, short_path

_SYSTEM_PROMPT = (
    "You are an expert software engineer specializing in diagnosing flaky tests. "
    "You analyze failure patterns, stack traces, and historical trends to provide "
    "concise, actionable root cause hypotheses. Be specific: name timing races, "
    "state pollution, resource exhaustion, external deps, or parameter-specific bugs. "
    "Do not repeat stack traces. Respond in 3-4 sentences."
)


def analyze_flaky_test(
    record: "TestFlakeRecord",
    history_summary: Optional[dict] = None,
) -> str:
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return ""

    try:
        from anthropic import Anthropic
    except ImportError:
        print(
            "\n[flakehunter] anthropic package not found — "
            "install it with: pip install pytest-flakehunter[ai]"
        )
        return ""

    try:
        clusters = record.failure_clusters()
        cluster_summaries = []
        for fp, attempts in clusters.items():
            fr = attempts[0].failed_report
            if not fr:
                continue
            error_type, error_msg = extract_error(fr.longrepr)
            frames = extract_frames(fr.longrepr)
            frames_text = "\n".join(
                f"  {short_path(f[0])}:{f[1]} in {f[2]}() -- {f[3]}"
                for f in frames[-5:]
            )
            durations = [a.total_duration for a in attempts]
            cluster_summaries.append(
                f"Cluster {fp} ({len(attempts)} occurrences, "
                f"avg {sum(durations)/len(durations):.2f}s):\n"
                f"Error: {error_type}: {error_msg}\n"
                f"Stack (innermost last):\n{frames_text}"
            )

        if not cluster_summaries and not history_summary:
            return ""

        history_section = ""
        if history_summary and history_summary.get("total_attempts", 0) > 0:
            hs = history_summary
            lines = [
                f"\nHISTORICAL DATA ({hs.get('date_range', ('?','?'))[0]} -> {hs.get('date_range', ('?','?'))[1]}):",
                f"  Total historical attempts: {hs.get('total_attempts')}",
                f"  Overall historical flake rate: {hs.get('overall_flake_rate', 0):.1%}",
                f"  Avg duration: {hs.get('avg_duration_s', 0):.3f}s  P95: {hs.get('p95_duration_s', 0):.3f}s",
            ]
            run_rates = hs.get("run_flake_rates", [])
            if len(run_rates) >= 3:
                recent_3 = [r["flake_rate"] for r in run_rates[-3:]]
                early_3  = [r["flake_rate"] for r in run_rates[:3]]
                trend = sum(recent_3)/3 - sum(early_3)/3
                direction = "INCREASING" if trend > 0.05 else "DECREASING" if trend < -0.05 else "STABLE"
                lines.append(f"  Flake rate trend: {direction} (delta {trend:+.1%} vs earliest runs)")
            env = hs.get("env_breakdown", {})
            if len(env) > 1:
                lines.append("  Per-host flake rates:")
                for host, v in env.items():
                    rate = v["failed"] / v["total"] if v["total"] else 0
                    lines.append(f"    {host}: {rate:.0%} ({v['failed']}/{v['total']})")
            arg_corr = hs.get("arg_correlation", {})
            if arg_corr:
                high_fail = {k: v for k, v in arg_corr.items() if v["rate"] > 0.3 and v["total"] >= 3}
                if high_fail:
                    lines.append("  High-failure parameter combinations:")
                    for combo, v in sorted(high_fail.items(), key=lambda x: -x[1]["rate"])[:3]:
                        lines.append(f"    {combo}: {v['rate']:.0%} fail rate ({v['failed']}/{v['total']})")
            branches = hs.get("git_branches_seen", [])
            if branches:
                lines.append(f"  Git branches with failures: {', '.join(branches[:5])}")
            history_section = "\n".join(lines)

        prompt = f"""CURRENT RUN:
Test: {record.nodeid}
Flake rate this run: {record.flake_rate:.0%} ({record.fail_count} failures in {len(record.attempts)} runs)
Avg duration on failure: {_avg_fail_duration(record):.2f}s

Failure clusters:
{chr(10).join(cluster_summaries) if cluster_summaries else "(no failures this run -- see historical data)"}
{history_section}

If historical data shows a trend, host correlation, or parameter correlation, call it out explicitly."""

        # No prompt caching here: the shared system prompt is far under the
        # ~1024-token minimum cacheable block, so a cache breakpoint would be
        # silently ignored, and the per-test user content can't be shared. The
        # SDK still earns its keep with automatic retries on 429/5xx.
        client = Anthropic(api_key=api_key)
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=400,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
            timeout=20,
        )
        return response.content[0].text.strip()

    except Exception as exc:
        print(f"\n[flakehunter] AI analysis failed for {record.nodeid}: {exc}")
        return ""


def _avg_fail_duration(record: "TestFlakeRecord") -> float:
    durations = [a.total_duration for a in record.attempts if a.outcome == "failed"]
    return sum(durations) / len(durations) if durations else 0.0