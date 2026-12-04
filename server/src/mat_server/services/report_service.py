"""Report snapshot generation, offline single-file HTML/Markdown/JSON export & drift detection (F14 / Q4)."""

from __future__ import annotations

import base64
import io
import json
from typing import Any

from jinja2 import Template
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mat_server.core.config import get_settings
from mat_server.models.orm import Bug, BugOccurrence, CaseRun, Report, StepRun, Task, TestCase
from mat_server.storage.local import LocalStorageBackend
from mat_shared.ids import new_id, utc_now

_OFFLINE_HTML_TEMPLATE = Template(
    """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>MAT-Platform 测试报告 · {{ s.task_name }} (v{{ s.report_version }})</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif; margin: 0; padding: 24px; background: #f8fafc; color: #0f172a; }
  .wrap { max-width: 1120px; margin: 0 auto; }
  .card { background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 18px 20px; margin-bottom: 16px; }
  h1 { margin: 0 0 6px; font-size: 22px; }
  h2 { margin: 0 0 12px; font-size: 16px; border-left: 4px solid #0d7a72; padding-left: 8px; }
  .sub { color: #64748b; font-size: 13px; }
  .grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin: 16px 0; }
  .kpi { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px; }
  .kpi-val { font-size: 26px; font-weight: 700; margin-top: 4px; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 99px; font-size: 12px; font-weight: 600; }
  .HIGH { background: #fee2e2; color: #b91c1c; }
  .MEDIUM { background: #fef3c7; color: #92400e; }
  .LOW { background: #dcfce7; color: #166534; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { border: 1px solid #e2e8f0; padding: 8px 10px; text-align: left; }
  th { background: #f1f5f9; }
  .shots { display: flex; gap: 12px; flex-wrap: wrap; margin-top: 8px; }
  .shot { max-width: 240px; border: 1px solid #cbd5e1; border-radius: 8px; }
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    <h1>{{ s.task_name }} <span class="badge {{ s.risk_level }}">{{ s.risk_level }} 风险</span></h1>
    <div class="sub">报告快照 v{{ s.report_version }} · 任务 ID：{{ s.task_id }} · 生成时间：{{ s.generated_at }} · {{ s.generation_note }}</div>
    {% if s.summary %}<p style="margin-top:10px">{{ s.summary }}</p>{% endif %}
  </div>

  <div class="grid">
    <div class="kpi"><div class="sub">质量评分</div><div class="kpi-val">{{ s.score if s.score is not none else "—" }}</div></div>
    <div class="kpi"><div class="sub">有效通过率</div><div class="kpi-val">{{ ((s.pass_rate * 100) | round(1)) if s.pass_rate is not none else "—" }}%</div></div>
    <div class="kpi"><div class="sub">通过 / 失败 / 阻断 / 跳过</div><div class="kpi-val" style="font-size:18px">{{ s.stats.passed }} / {{ s.stats.failed }} / {{ s.stats.blocked }} / {{ s.stats.skipped }}</div></div>
    <div class="kpi"><div class="sub">AI 调用 / 费用</div><div class="kpi-val" style="font-size:18px">{{ s.ai_calls }} 次 · ¥{{ "%.4f"|format(s.cost_total) }}</div></div>
  </div>

  {% if s.comparison_with_previous %}
  <div class="card">
    <h2>与上次同套件回归对比</h2>
    <div class="sub">对比基线任务：{{ s.comparison_with_previous.previous_task_name }} · 新增失败 {{ s.comparison_with_previous.new_failures | length }} 条 · 已修复 {{ s.comparison_with_previous.fixed_cases | length }} 条 · 评分变化 {{ s.comparison_with_previous.score_delta }}</div>
  </div>
  {% endif %}

  {% if s.clusters %}
  <div class="card">
    <h2>失败根因聚类</h2>
    <table>
      <thead><tr><th>类别</th><th>聚类标题</th><th>影响用例数</th><th>结论</th></tr></thead>
      <tbody>
        {% for c in s.clusters %}
        <tr><td>{{ c.category }}</td><td>{{ c.title }}</td><td>{{ c.case_ids | length }}</td><td>{{ c.conclusion }}</td></tr>
        {% endfor %}
      </tbody>
    </table>
  </div>
  {% endif %}

  <div class="card">
    <h2>缺陷清单 ({{ s.bugs | length }})</h2>
    {% if s.bugs %}
    <table>
      <thead><tr><th>级别</th><th>类型</th><th>标题</th><th>状态</th><th>复现次数</th></tr></thead>
      <tbody>
        {% for b in s.bugs %}
        <tr><td>{{ b.severity }}</td><td>{{ b.type }}</td><td>{{ b.title }}</td><td>{{ b.status }}</td><td>{{ b.occurrence_count }}</td></tr>
        {% endfor %}
      </tbody>
    </table>
    {% else %}<div class="sub">本次回归未发现有效缺陷。</div>{% endif %}
  </div>

  <div class="card">
    <h2>用例执行明细 ({{ s.case_results | length }})</h2>
    <table>
      <thead><tr><th>用例</th><th>状态</th><th>归因</th><th>耗时(ms)</th><th>结论</th></tr></thead>
      <tbody>
        {% for cr in s.case_results %}
        <tr><td>{{ cr.case_title }}</td><td>{{ cr.status }}</td><td>{{ cr.category or "—" }}</td><td>{{ cr.duration_ms }}</td><td>{{ cr.conclusion }}</td></tr>
        {% endfor %}
      </tbody>
    </table>
  </div>

  {% if embedded_shots %}
  <div class="card">
    <h2>失败与缺陷证据截图（离线内嵌，宽 ≤ 720px）</h2>
    <div class="shots">
      {% for sh in embedded_shots %}
      <div>
        <div class="sub">{{ sh.label }}</div>
        <img class="shot" src="data:image/webp;base64,{{ sh.b64 }}" alt="{{ sh.label }}" />
      </div>
      {% endfor %}
    </div>
  </div>
  {% endif %}
</div>
</body>
</html>
"""
)


def _shrink_to_webp_b64(raw: bytes, max_width: int = 720) -> str:
    with Image.open(io.BytesIO(raw)) as img:
        rgb = img.convert("RGB")
        w, h = rgb.size
        if w > max_width:
            nh = max(1, int(round(h * (max_width / w))))
            rgb = rgb.resize((max_width, nh), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="WEBP", quality=75)
        return base64.b64encode(buf.getvalue()).decode("ascii")


async def build_summary_json(
    db: AsyncSession,
    task: Task,
    *,
    report_version: int = 1,
    generation_note: str = "",
) -> dict[str, Any]:
    """Build fixed-schema summary.json used by Report Export, Webhook payload, and CI polling (FR-F14-01/02)."""
    crs = (
        (
            await db.execute(
                select(CaseRun)
                .where(CaseRun.task_id == task.id, CaseRun.is_suite_setup.is_(False))
                .order_by(CaseRun.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    case_ids = {cr.case_id for cr in crs}
    case_map = (
        {
            c.id: c
            for c in (await db.execute(select(TestCase).where(TestCase.id.in_(case_ids))))
            .scalars()
            .all()
        }
        if case_ids
        else {}
    )

    occ_bug_ids = {
        o.bug_id
        for o in (await db.execute(select(BugOccurrence).where(BugOccurrence.task_id == task.id)))
        .scalars()
        .all()
    }
    bugs = (
        (await db.execute(select(Bug).where(Bug.id.in_(occ_bug_ids)))).scalars().all()
        if occ_bug_ids
        else []
    )

    # Compare with previous finished regression task for same suite / app (FR-F14-01)
    prev_stmt = select(Task).where(
        Task.project_id == task.project_id,
        Task.type == "REGRESSION",
        Task.status == "FINISHED",
        Task.id != task.id,
        Task.created_at < task.created_at,
    )
    if task.suite_id:
        prev_stmt = prev_stmt.where(Task.suite_id == task.suite_id)
    prev_task = (
        await db.execute(prev_stmt.order_by(Task.created_at.desc()).limit(1))
    ).scalar_one_or_none()

    comparison = None
    if prev_task is not None:
        prev_crs = (
            (await db.execute(select(CaseRun).where(CaseRun.task_id == prev_task.id)))
            .scalars()
            .all()
        )
        prev_fail_ids = {c.case_id for c in prev_crs if c.status == "FAILED"}
        cur_fail_ids = {c.case_id for c in crs if c.status == "FAILED"}
        cur_score = (task.stats_json or {}).get("score")
        prev_score = (prev_task.stats_json or {}).get("score")
        comparison = {
            "previous_task_id": prev_task.id,
            "previous_task_name": prev_task.name,
            "new_failures": sorted(cur_fail_ids - prev_fail_ids),
            "fixed_cases": sorted(prev_fail_ids - cur_fail_ids),
            "score_delta": (cur_score - prev_score)
            if (cur_score is not None and prev_score is not None)
            else 0,
        }

    stats = dict(task.stats_json or {})
    stats.setdefault("total", len(crs))
    stats.setdefault("passed", sum(1 for c in crs if c.status == "PASSED"))
    stats.setdefault("healed_pass", sum(1 for c in crs if c.status == "HEALED_PASS"))
    stats.setdefault("failed", sum(1 for c in crs if c.status == "FAILED"))
    stats.setdefault("blocked", sum(1 for c in crs if c.status == "BLOCKED"))
    stats.setdefault("skipped", sum(1 for c in crs if c.status == "SKIPPED"))

    clusters = list((task.summary_json or {}).get("clusters") or [])
    if not clusters:
        # P2-1: Synthesize deterministic root-cause clusters grouped by (category, conclusion)
        grouped: dict[tuple[str, str], list[str]] = {}
        for cr in crs:
            if cr.status in ("FAILED", "BLOCKED"):
                key = (cr.category or "UNKNOWN", (cr.ai_conclusion or "执行失败")[:80])
                grouped.setdefault(key, []).append(cr.case_id)
        for (cat, concl), cids in sorted(grouped.items(), key=lambda kv: len(kv[1]), reverse=True):
            clusters.append(
                {
                    "category": cat,
                    "title": f"{concl}（共影响 {len(cids)} 条用例）",
                    "case_ids": cids,
                    "conclusion": concl,
                }
            )

    return {
        "schema_version": "1.0",
        "task_id": task.id,
        "project_id": task.project_id,
        "task_name": task.name,
        "task_type": task.type,
        "status": task.status,
        "report_version": report_version,
        "generation_note": generation_note,
        "score": stats.get("score"),
        "pass_rate": stats.get("pass_rate"),
        "risk_level": stats.get("risk_level", "LOW"),
        "risk_reasons": stats.get("risk_reasons", []),
        "stats": stats,
        "clusters": clusters,
        "summary": (task.summary_json or {}).get("summary", ""),
        "ai_calls": task.ai_calls,
        "token_total": task.token_total,
        "cost_total": task.cost_total,
        "comparison_with_previous": comparison,
        "bugs": [
            {
                "id": b.id,
                "severity": b.severity,
                "type": b.type,
                "title": b.title,
                "status": b.status,
                "occurrence_count": b.occurrence_count,
            }
            for b in bugs
        ],
        "case_results": [
            {
                "case_run_id": cr.id,
                "case_id": cr.case_id,
                "case_title": case_map[cr.case_id].title if cr.case_id in case_map else cr.case_id,
                "device_id": cr.device_id,
                "status": cr.status,
                "category": cr.category,
                "is_flaky": cr.is_flaky,
                "duration_ms": cr.duration_ms,
                "conclusion": cr.ai_conclusion,
            }
            for cr in crs
        ],
        "generated_at": utc_now().isoformat(),
    }


def render_markdown(summary: dict[str, Any]) -> str:
    st = summary.get("stats") or {}
    pr = summary.get("pass_rate")
    pr_str = f"{round(pr * 100, 1)}%" if pr is not None else "—"
    lines = [
        f"# MAT-Platform 测试报告 · {summary['task_name']} (v{summary['report_version']})",
        "",
        f"- **质量评分**：{summary.get('score') if summary.get('score') is not None else '—'}",
        f"- **有效通过率**：{pr_str}",
        f"- **发版风险**：`{summary.get('risk_level')}`",
        f"- **用例统计**：通过 {st.get('passed', 0)} / 自愈 {st.get('healed_pass', 0)} / 失败 {st.get('failed', 0)} / 阻断 {st.get('blocked', 0)} / 跳过 {st.get('skipped', 0)}",
        f"- **AI 调用**：{summary.get('ai_calls', 0)} 次（Token {summary.get('token_total', 0)}，费用 ¥{summary.get('cost_total', 0.0):.4f}）",
        "",
    ]
    if summary.get("clusters"):
        lines.append("## 失败根因聚类")
        lines.append("| 归因类别 | 聚类摘要 | 影响用例数 | 结论 |")
        lines.append("| :--- | :--- | :---: | :--- |")
        for cl in summary["clusters"]:
            lines.append(
                f"| {cl.get('category', '—')} | {cl.get('title', '')} | {len(cl.get('case_ids') or [])} | {cl.get('conclusion', '')} |"
            )
        lines.append("")
    lines.append("## 缺陷清单")
    if summary.get("bugs"):
        lines.append("| 级别 | 类型 | 标题 | 状态 | 复现次数 |")
        lines.append("| :--- | :--- | :--- | :--- | :---: |")
        for b in summary["bugs"]:
            lines.append(
                f"| {b['severity']} | {b['type']} | {b['title']} | {b['status']} | {b['occurrence_count']} |"
            )
    else:
        lines.append("无有效缺陷。")
    lines.append("")
    lines.append("## 用例执行明细")
    lines.append("| 用例 | 状态 | 归因 | 耗时(ms) | 结论 |")
    lines.append("| :--- | :--- | :--- | :---: | :--- |")
    for cr in summary.get("case_results") or []:
        lines.append(
            f"| {cr['case_title']} | {cr['status']} | {cr.get('category') or '—'} | {cr['duration_ms']} | {cr.get('conclusion') or ''} |"
        )
    return "\n".join(lines) + "\n"


async def generate_and_store_report(
    db: AsyncSession,
    task: Task,
    *,
    version: int,
    generation_note: str = "",
) -> Report:
    """Create or populate a frozen Report snapshot and persist summary.json / report.html / report.md."""
    summary = await build_summary_json(
        db, task, report_version=version, generation_note=generation_note
    )
    settings = get_settings()
    storage = LocalStorageBackend(settings.data_dir_resolved)

    # Collect up to 8 failure screenshots resized <=720px WebP for offline single-file HTML (AC-F14-01)
    embedded_shots: list[dict[str, str]] = []
    fail_cr_ids = [
        cr["case_run_id"]
        for cr in summary["case_results"]
        if cr["status"] in ("FAILED", "HEALED_PASS")
    ][:8]
    if fail_cr_ids:
        fail_steps = (
            (
                await db.execute(
                    select(StepRun)
                    .where(
                        StepRun.case_run_id.in_(fail_cr_ids),
                        StepRun.screenshot_after_path != "",
                    )
                    .limit(8)
                )
            )
            .scalars()
            .all()
        )
        for st in fail_steps:
            p = storage.resolve_existing(st.screenshot_after_path)
            if p is not None:
                try:
                    embedded_shots.append(
                        {
                            "label": f"{st.step_id} ({st.action})",
                            "b64": _shrink_to_webp_b64(p.read_bytes(), max_width=720),
                        }
                    )
                except Exception:
                    pass

    html_str = _OFFLINE_HTML_TEMPLATE.render(s=summary, embedded_shots=embedded_shots)
    md_str = render_markdown(summary)
    json_str = json.dumps(summary, ensure_ascii=False, indent=2)

    prefix = f"reports/{task.id}/v{version}"
    json_path = storage.put(f"{prefix}/summary.json", json_str.encode("utf-8"))
    html_path = storage.put(f"{prefix}/report.html", html_str.encode("utf-8"))
    md_path = storage.put(f"{prefix}/report.md", md_str.encode("utf-8"))

    existing = (
        await db.execute(select(Report).where(Report.task_id == task.id, Report.version == version))
    ).scalar_one_or_none()
    now = utc_now()
    if existing is None:
        rep = Report(
            id=new_id(),
            project_id=task.project_id,
            task_id=task.id,
            version=version,
            generation_note=generation_note,
            pass_rate=summary.get("pass_rate"),
            score=summary.get("score"),
            risk_level=str(summary.get("risk_level") or "LOW"),
            stats_snapshot_json=summary["stats"],
            summary_json_path=json_path,
            html_path=html_path,
            md_path=md_path,
            is_retain_forever=True,
            created_at=now,
        )
        db.add(rep)
        await db.flush()
        return rep

    existing.pass_rate = summary.get("pass_rate")
    existing.score = summary.get("score")
    existing.risk_level = str(summary.get("risk_level") or "LOW")
    existing.stats_snapshot_json = summary["stats"]
    existing.summary_json_path = json_path
    existing.html_path = html_path
    existing.md_path = md_path
    await db.flush()
    return existing


def report_has_drift(report: Report, task: Task | None) -> bool:
    if task is None:
        return False
    cur = task.stats_json or {}
    snap = report.stats_snapshot_json or {}
    for k in ("score", "pass_rate", "passed", "failed", "healed_pass", "p0_bugs", "risk_level"):
        if cur.get(k) != snap.get(k):
            return True
    return False
