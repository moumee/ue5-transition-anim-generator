"""Render a transition mapping diagnostic report as a presentation-ready PNG."""

import argparse
import json
import os
import tempfile

os.environ.setdefault("MPLCONFIGDIR", os.path.join(tempfile.gettempdir(), "manny-lafan-mpl"))
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager


CLASSIFICATION_KO = {
    "mapping_validation_unavailable": "매핑 검증 정보 없음",
    "mapping_issue_possible": "매핑 문제 가능성",
    "transition_or_boundary_issue_likely": "전환/경계 문제 가능성",
    "no_large_discontinuity_detected": "큰 불연속 없음",
}


def _korean_font():
    candidates = (
        r"C:\Windows\Fonts\malgun.ttf",
        r"C:\Windows\Fonts\malgunbd.ttf",
    )
    for path in candidates:
        if os.path.exists(path):
            return font_manager.FontProperties(fname=path)
    return font_manager.FontProperties(family="DejaVu Sans")


def render_report(report: dict, output_path: str) -> str:
    """Render one diagnostic JSON object and return the absolute PNG path."""
    timeline = report.get("timeline")
    if not timeline or not timeline.get("joint_step_degrees"):
        raise ValueError("report has no timeline data; rerun analyze_transition_mapping.py")

    font = _korean_font()
    bold_font = font.copy()
    bold_font.set_weight("bold")
    plt.rcParams["axes.unicode_minus"] = False

    ranked = report["joints"]
    ranked = sorted(ranked, key=lambda row: row["diagnostic_score"], reverse=True)
    top_lines = ranked[: min(5, len(ranked))]
    top_bars = ranked[: min(8, len(ranked))]
    steps = timeline["joint_step_degrees"]
    x = np.arange(timeline["step_count"])
    start = int(timeline["start_boundary_step_index"])
    end = int(timeline["end_boundary_step_index"])
    threshold = float(report["thresholds"]["boundary_step_degrees"])

    fig = plt.figure(figsize=(16, 10), facecolor="#f6f8fb")
    grid = fig.add_gridspec(2, 2, height_ratios=(1.75, 1), hspace=0.34, wspace=0.25)
    ax = fig.add_subplot(grid[0, :])
    bar_ax = fig.add_subplot(grid[1, 0])
    info_ax = fig.add_subplot(grid[1, 1])

    colors = ("#2563eb", "#f97316", "#16a34a", "#9333ea", "#dc2626")
    for row, color in zip(top_lines, colors):
        joint = row["joint"]
        ax.plot(x, steps[joint], label=joint, color=color, linewidth=2.2)

    ax.axvspan(start - 0.5, end + 0.5, color="#fef3c7", alpha=0.75, zorder=0)
    ax.axvline(start, color="#92400e", linestyle="--", linewidth=1.5)
    ax.axvline(end, color="#92400e", linestyle="--", linewidth=1.5)
    ax.axhline(threshold, color="#6b7280", linestyle=":", linewidth=1.5)
    ax.text(
        max(0, len(x) - 1),
        threshold,
        f"  경계 기준 {threshold:.0f}°",
        va="bottom",
        ha="right",
        color="#4b5563",
        fontproperties=font,
    )
    ax.set_title("전환 구간 관절 회전 변화", loc="left", pad=12, fontproperties=bold_font, fontsize=18)
    ax.set_xlabel("프레임 사이 구간", fontproperties=font)
    ax.set_ylabel("회전 변화량 (도)", fontproperties=font)
    ax.grid(axis="y", color="#d1d5db", linewidth=0.8, alpha=0.65)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, ncol=min(5, len(top_lines)), loc="upper left")
    ax.text(
        start / 2 if start else 0,
        -0.18,
        "이전 동작",
        transform=ax.get_xaxis_transform(),
        ha="center",
        fontproperties=font,
        color="#4b5563",
    )
    ax.text(
        (start + end) / 2,
        -0.18,
        "생성 전환",
        transform=ax.get_xaxis_transform(),
        ha="center",
        fontproperties=bold_font,
        color="#92400e",
    )
    ax.text(
        (end + max(1, len(x) - 1)) / 2,
        -0.18,
        "다음 동작",
        transform=ax.get_xaxis_transform(),
        ha="center",
        fontproperties=font,
        color="#4b5563",
    )

    bar_names = [row["joint"] for row in reversed(top_bars)]
    bar_values = [row["diagnostic_score"] for row in reversed(top_bars)]
    bar_colors = ["#ef4444" if value > threshold else "#60a5fa" for value in bar_values]
    bar_ax.barh(bar_names, bar_values, color=bar_colors)
    bar_ax.axvline(threshold, color="#6b7280", linestyle=":", linewidth=1.5)
    bar_ax.set_title("문제 가능 관절 순위", loc="left", fontproperties=bold_font, fontsize=16)
    bar_ax.set_xlabel("진단 점수 (도)", fontproperties=font)
    bar_ax.grid(axis="x", color="#d1d5db", linewidth=0.8, alpha=0.65)
    bar_ax.spines[["top", "right"]].set_visible(False)
    for index, value in enumerate(bar_values):
        bar_ax.text(value + max(bar_values) * 0.015, index, f"{value:.1f}°", va="center", fontsize=9)

    info_ax.axis("off")
    summary = report["summary"]
    mapping = report["mapping_validation"]
    mapping_error = mapping.get("max_roundtrip_error_degrees")
    mapping_text = "측정 불가" if mapping_error is None else f"{mapping_error:.6f}°"
    classification = CLASSIFICATION_KO.get(summary["classification"], summary["classification"])
    info_ax.text(0.0, 1.0, "진단 요약", va="top", fontproperties=bold_font, fontsize=16, color="#111827")
    rows = (
        ("판정", classification),
        ("매핑 왕복 오차", mapping_text),
        ("최대 경계 회전", f"{summary['largest_boundary_step_degrees']:.2f}°"),
        ("최대 속도 변화", f"{summary['largest_velocity_jump_degrees_per_frame']:.2f}°/frame"),
        ("최우선 확인 관절", summary["most_suspicious_joint"]),
    )
    y = 0.80
    for label, value in rows:
        info_ax.text(0.0, y, label, fontproperties=font, fontsize=12, color="#6b7280")
        info_ax.text(0.43, y, value, fontproperties=bold_font, fontsize=12, color="#111827")
        y -= 0.15
    info_ax.text(
        0.0,
        0.02,
        "※ 수치 진단은 원인 후보를 좁히는 도구이며, 최종 자연스러움은 UE 재생으로 확인해야 합니다.",
        fontproperties=font,
        fontsize=10,
        color="#6b7280",
        wrap=True,
    )

    fig.suptitle("Manny–LAFAN1 전환 매핑 진단", x=0.06, y=0.98, ha="left", fontproperties=bold_font, fontsize=22)
    output_path = os.path.abspath(output_path)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    fig.savefig(output_path, dpi=160, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a transition diagnostic JSON as PNG")
    parser.add_argument("report", help="diagnostic JSON created by analyze_transition_mapping.py")
    parser.add_argument("-o", "--output", required=True, help="output PNG path")
    args = parser.parse_args()
    with open(args.report, "r", encoding="utf-8") as handle:
        report = json.load(handle)
    print(render_report(report, args.output))


if __name__ == "__main__":
    main()
