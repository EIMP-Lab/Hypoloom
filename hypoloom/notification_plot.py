"""Disposable PNG rendering; optional matplotlib runs outside observer threads."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import importlib.util


class BriefingPlotError(ValueError):
    """Safe reason code; never expose raw renderer output or private paths."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _plot_process(request, *, python_executable=None):
    if python_executable is None and importlib.util.find_spec("matplotlib") is None:
        raise BriefingPlotError("plot_dependencies_missing")
    try:
        with tempfile.TemporaryDirectory(prefix="hypoloom-plot-") as cache:
            result = subprocess.run([python_executable or sys.executable, str(Path(__file__).resolve())],
                input=json.dumps(request).encode("utf-8"),
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, check=False,
                env={**os.environ, "MPLCONFIGDIR": cache, "MPLBACKEND": "Agg"})
    except subprocess.TimeoutExpired as exc:
        raise BriefingPlotError("plot_timeout") from exc
    if result.returncode:
        try: code = json.loads(result.stdout).get("error")
        except (ValueError, TypeError, AttributeError): code = None
        if code not in {"plot_dependencies_missing", "plot_font_missing"}: code = "plot_render_failed"
        raise BriefingPlotError(code)
    return result.stdout


def chart_capability(language="en", *, python_executable=None):
    """Exercise the same isolated interpreter and fonts without sending anything."""
    try:
        _plot_process({"check": True, "language": language}, python_executable=python_executable)
        return {"state": "available", "reason": None}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"state": "unavailable", "reason": getattr(exc, "code", "plot_render_failed")}


def briefing_photo(state_root, run_id, *, observed_at, language, capture_cache=None):
    """Bound diagnostic inspection and rendering; callers can always send text."""
    from .observer_trends import build_run_trends
    trends = build_run_trends(state_root, run_id, now=observed_at, inspection_seconds=3.0,
                              capture_cache=capture_cache)
    photo = _plot_process({"trends": trends, "language": language})
    if not photo.startswith(b"\x89PNG\r\n\x1a\n") or len(photo) > 4 * 1024 * 1024:
        raise BriefingPlotError("plot_render_failed")
    return photo


def _configure_plot(language):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import font_manager
    zh = str(language).lower().split("-")[0] == "zh"
    if zh:
        candidates = ("Noto Sans CJK SC", "Noto Sans CJK JP", "WenQuanYi Zen Hei", "Droid Sans Fallback", "Microsoft YaHei", "SimHei")
        available = {font.name for font in font_manager.fontManager.ttflist}
        chosen = next((name for name in candidates if name in available), None)
        if chosen is None: raise BriefingPlotError("plot_font_missing")
        matplotlib.rcParams["font.family"] = [chosen]
    matplotlib.rcParams.update({"axes.unicode_minus": False, "font.size": 11})
    return zh


def render(trends, language):
    zh = _configure_plot(language)
    from matplotlib import dates
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.ticker import MaxNLocator
    from datetime import datetime, timezone
    def tr(cn, en): return cn if zh else en
    indices = [i for i, point in enumerate(trends["points"]) if point["until"] > trends["ended_at"] - 43200]
    if not indices: raise ValueError("chart has no observations")
    points = [trends["points"][i] for i in indices]
    x = [datetime.fromtimestamp(p["until"], timezone.utc) for p in points]
    def values(rows): return [float("nan") if value is None else value for value in rows]
    figure = Figure(figsize=(12, 8), dpi=120, facecolor="#f6f8fc")
    FigureCanvasAgg(figure)
    rpm, concurrency = figure.subplots(2, 1, sharex=True)
    figure.subplots_adjust(left=.08, right=.98, top=.90, bottom=.15, hspace=.40)
    figure.suptitle(tr("Hypoloom · 最近 12 小时运行趋势", "Hypoloom · Last 12 hours"), fontsize=17, x=.08, ha="left")
    for axis in (rpm, concurrency):
        axis.set_facecolor("white")
        axis.grid(axis="y", color="#e2e8f0")
        axis.spines[["top", "right"]].set_visible(False)
    coverage = trends.get("coverage", {})
    native = bool(coverage.get("subscription_starts"))
    starts_only = native and not coverage.get("api_attempts")
    rate = "subscription_starts_per_minute" if starts_only else "rpm"
    count = "subscription_starts" if starts_only else "requests"
    label = tr("订阅启动总量", "Subscription starts") if starts_only else "API RPM" if native else tr("总 RPM", "Total RPM")
    rpm.plot(x, values([p[rate] for p in points]), color="#172554", linewidth=2.2, label=label)
    if native and not starts_only:
        rpm.plot(x, [p["subscription_starts_per_minute"] for p in points], color="#b45309",
                 linestyle="--", label=tr("订阅启动次数/分钟", "Subscription starts/min"))
    incomplete = not starts_only and any(p["rpm"] is None for p in points)
    if incomplete:
        rpm.plot(x, [p["rpm_lower_bound"] for p in points], linestyle=":", color="#64748b", label=tr("总量已知下界", "Total known lower bound"))
    experts = sorted(trends["experts"], key=lambda e: sum(e[count][i] for i in indices), reverse=True)
    for series in experts[:8]:
        # Identifiers are literal labels, never matplotlib math expressions.
        label = str(series["role"]).replace("$", "＄").replace("\n", " ")[:32]
        rpm.plot(x, values([series[rate][i] for i in indices]), linewidth=1.2, alpha=.85, label=label)
    for key, label in (("grounding", "Grounding"), ("verifier", "Verifier"), ("other", tr("其他任务", "Other tasks"))):
        if key not in trends:
            continue
        series = trends[key]
        if any(series[count][i] or series["incomplete_attempts"][i] for i in indices):
            rpm.plot(x, values([series[rate][i] for i in indices]), linestyle="--", linewidth=1, label=label)
    rpm.set_ylabel(tr("每分钟次数", "Per minute") if native else "RPM")
    rpm.legend(loc="upper left", fontsize=8, ncols=3, framealpha=.9)
    for key, label, color in (("agents", "Agent", "#7c3aed"), ("experiments", tr("实验", "Experiments"), "#0891b2")):
        concurrency.step(x, [p[key] for p in points], where="pre", color=color, linewidth=1.8, label=label)
        concurrency.step(x, [p[key + "_peak"] for p in points], where="pre", color=color, linestyle=":", alpha=.6,
                         label=label + tr("（桶内峰值）", " (bucket peak)"))
    concurrency.set_ylabel(tr("并发数（记录）", "Recorded concurrency"))
    concurrency.yaxis.set_major_locator(MaxNLocator(integer=True))
    concurrency.legend(loc="upper left", fontsize=9, ncols=2)
    locator = dates.AutoDateLocator(minticks=4, maxticks=8, tz=timezone.utc)
    concurrency.xaxis.set_major_locator(locator)
    concurrency.xaxis.set_major_formatter(dates.ConciseDateFormatter(locator, tz=timezone.utc))
    concurrency.set_xlabel(tr("时间（UTC）", "Time (UTC)"))
    # Set the lower bound after plotting; setting it before plotting disables
    # y autoscaling and clips all rates/concurrency greater than the default 1.
    for axis in (rpm, concurrency): axis.set_ylim(bottom=0)
    minutes = trends["interval_seconds"] / 60
    note = tr(f"RPM 为每 {minutes:g} 分钟桶的平均请求率（含重试）；缺失区间留空。并发为已绑定 Attempt 记录，不是存活检查。",
              f"RPM: {minutes:g}-minute bucket averages, including retries; missing capture leaves gaps. Bound Attempts, not process liveness.")
    if starts_only:
        note = tr(f"每 {minutes:g} 分钟折算订阅 Agent 启动频率，含重试和登录检查。订阅端未提供内部请求时间。",
                  f"Subscription Agent starts averaged over {minutes:g} min, including retries and login checks. Internal request times unavailable.")
    elif native:
        note = tr("API RPM 和订阅启动次数分开显示。专家曲线仅含 API 流量，采集缺失处留空。",
                  "API RPM and subscription starts are separate. Expert lines cover API traffic. Missing capture leaves gaps.")
    if len(experts) > 8:
        note += tr("\n仅展示最活跃的 8 位专家，总量包含所有专家。", "\nOnly the 8 busiest experts are shown. Totals include all experts.")
    if trends.get("coverage", {}).get("loading"):
        note += tr("\n历史读取达到本次时限；未读区间尚不能确认是否缺失。", "\nHistory inspection reached its limit; unread intervals are not confirmed missing capture.")
    figure.text(.08, .045, note, fontsize=9, color="#475569")
    output = io.BytesIO()
    figure.savefig(output, format="png", facecolor=figure.get_facecolor())
    return output.getvalue()


if __name__ == "__main__":
    try:
        request = json.load(sys.stdin)
        if request.get("check"):
            _configure_plot(request["language"])
            sys.stdout.buffer.write(b'{"state":"available"}')
        else:
            sys.stdout.buffer.write(render(request["trends"], request["language"]))
    except Exception as exc:
        code = (exc.code if isinstance(exc, BriefingPlotError) else "plot_dependencies_missing"
                if isinstance(exc, ImportError) else "plot_render_failed")
        sys.stdout.buffer.write(json.dumps({"error": code}).encode())
        raise SystemExit(1)
