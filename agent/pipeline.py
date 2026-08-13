# -*- coding: utf-8 -*-
"""经营透视智能体 — 并行流水线 v4
支持进度回调的四阶段并行执行：
  Phase 1: 数据加载
  Phase 2: 规则运算
  Phase 3: 报告生成（模块并行产出 HTML）
  Phase 4: LLM 叙事 + Web 应用构建
"""
from __future__ import annotations
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ProgressFn = Callable[[str, int, str], None]


class PipelineRunner:
    """Encapsulates a single pipeline run with progress reporting."""

    def __init__(self, data_dir: Path, out_dir: Path, progress: Optional[ProgressFn] = None,
                 run_llm: bool = False, bu_name: str = ""):
        self.data_dir = Path(data_dir)
        self.out_dir = Path(out_dir)
        self.progress = progress or (lambda p, n, m: None)
        self.run_llm = run_llm
        self.bu_name = bu_name or "待导入"
        self._lock = threading.Lock()

    def _report(self, phase: str, pct: int, msg: str):
        self.progress(phase, min(pct, 100), msg)

    # ════════════════════════════════
    #  Phase 1: 数据加载
    # ════════════════════════════════
    def load_data(self) -> Dict[str, Any]:
        from agent.loader import load_facts
        self._report("数据加载", 10, "开始加载数据文件…")
        result = load_facts(self.data_dir)
        cats = result.get("cats", [])
        trend = result.get("trend", [])
        self._report("数据加载", 100, f"完成：{len(cats)}个品类，{len(trend)}个月")
        return result

    # ════════════════════════════════
    #  Phase 2: 规则运算
    # ════════════════════════════════
    def run_rules(self, facts: Dict[str, Any]) -> Dict[str, Any]:
        from agent.rules import scan_rules
        from agent.config import TARGET_NET_MARGIN
        self._report("规则运算", 20, "开始扫描规则…")
        hits = scan_rules(facts, TARGET_NET_MARGIN)
        facts["hits"] = hits
        self._report("规则运算", 100, f"完成：共 {len(hits)} 条信号")
        return facts

    # ════════════════════════════════
    #  Phase 3: 报告生成（并行）
    # ════════════════════════════════
    def generate_reports(self, facts: Dict[str, Any]) -> Dict[str, Any]:
        from agent.reports import GENERATORS, gen_overview, gen_improve_plan, CSS, esc, hdr, ft
        from agent.opportunity import build_opportunities, build_campaigns, render_opportunity_html

        hits = facts.get("hits", [])
        bu_name = self.bu_name
        ym = facts.get("bu", {}).get("ym", "")

        self._report("报告生成", 0, "开始生成报告…")

        # ── 定义所有报告任务 ──
        def _write_html(name: str, html: str):
            (self.out_dir / f"{name}.html").write_text(html, encoding="utf-8")

        tasks = []

        # S1-S10
        for sid, gen_fn in GENERATORS.items():
            tasks.append((sid, lambda f=gen_fn, s=sid: f(facts, hits, bu_name)))

        # S0 overview
        tasks.append(("S0_overview", lambda: gen_overview(facts, hits, bu_name)))

        # 改善计划 + 机会
        tasks.append(("improve_plan", lambda: gen_improve_plan(facts, hits, bu_name)))
        tasks.append(("opportunities", lambda: (
            facts.update({"opps": build_opportunities(facts, hits)}),
            facts.update({"campaigns": build_campaigns(facts, facts.get("opps", []))}),
            render_opportunity_html(bu_name, ym, facts.get("opps", []),
                                    facts.get("campaigns", []), "")
        )[-1]))

        completed = [0]
        total = len(tasks)

        with ThreadPoolExecutor(max_workers=min(6, total)) as pool:
            futures = {}
            for name, fn in tasks:
                futures[pool.submit(fn)] = name

            for fut in as_completed(futures):
                name = futures[fut]
                try:
                    html = fut.result()
                    if html and isinstance(html, str) and len(html) > 100:
                        _write_html(name, html)
                except Exception as e:
                    pass
                with self._lock:
                    completed[0] += 1
                    pct = int(completed[0] / total * 100)
                    self._report("报告生成", pct, f"{name} ({completed[0]}/{total})")

        self._report("报告生成", 100, f"完成：{total} 份报告")
        return facts

    # ════════════════════════════════
    #  Phase 4: LLM + Web 构建
    # ════════════════════════════════
    def build_web(self, facts: Dict[str, Any], narrations: Optional[Dict[str, str]] = None):
        from agent.webapp import build_webapp_standalone
        self._report("Web构建", 50, "构建前端…")
        web = self.out_dir / "web"
        build_webapp_standalone(web, facts, narrations or {}, self.out_dir)
        self._report("Web构建", 100, "前端已就绪")

    # ════════════════════════════════
    #  Main
    # ════════════════════════════════
    def run(self) -> Dict[str, Any]:
        from datetime import datetime

        self.out_dir.mkdir(parents=True, exist_ok=True)

        # Phase 1
        facts = self.load_data()
        facts["bu_name"] = self.bu_name
        facts["generated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # Phase 2
        facts = self.run_rules(facts)

        # Phase 3
        facts = self.generate_reports(facts)

        # Save facts (after opps/campaigns generated)
        (self.out_dir / "facts.json").write_text(
            json.dumps(facts, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8")

        # Phase 4: LLM narrations
        narrations = {}
        if self.run_llm:
            self._report("LLM叙事", 0, "调用 DeepSeek 生成深度分析…")
            try:
                narrations = self._run_llm_narratives(facts)
                self._report("LLM叙事", 100, "深度分析完成")
            except Exception as e:
                self._report("LLM叙事", 100, f"LLM 失败: {e}")

        # Build master report HTML
        master_md = narrations.get("MASTER", "")
        if master_md:
            (self.out_dir / "master_report.md").write_text(master_md, encoding="utf-8")
        # If OPP narrative available, rebuild opportunities.html with LLM text
        opp_md = narrations.get("OPP", "")
        if opp_md:
            from agent.opportunity import render_opportunity_html
            opp_html = render_opportunity_html(
                self.bu_name, facts.get("bu", {}).get("ym", ""),
                facts.get("opps", []), facts.get("campaigns", []), opp_md)
            (self.out_dir / "opportunities.html").write_text(opp_html, encoding="utf-8")

        self.build_web(facts, narrations)

        # Save campaigns
        (self.out_dir / "campaigns.json").write_text(
            json.dumps(facts.get("campaigns", []), ensure_ascii=False, indent=2),
            encoding="utf-8")

        self._report("完成", 100,
                     f"全部完成：{len(facts.get('cats',[]))}品类，{len(facts.get('hits',[]))}信号")
        return facts

    def _run_llm_narratives(self, facts: Dict[str, Any]) -> Dict[str, str]:
        from agent.narrative import narrative_master, narrative_opportunities, narrative_all_parallel
        hits = facts.get("hits", [])

        narrations = {}
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_master = pool.submit(narrative_master, facts, hits)
            f_opp = pool.submit(narrative_opportunities, facts, hits)
            f_all = pool.submit(narrative_all_parallel, facts, hits)

            for name, fut in [("MASTER", f_master), ("OPP", f_opp), ("ALL", f_all)]:
                try:
                    result = fut.result(timeout=180)
                    narrations[name] = result if isinstance(result, str) else ""
                except Exception:
                    narrations[name] = ""

        return narrations


def run_pipeline(data_dir: Path, out_dir: Path,
                 progress: Optional[ProgressFn] = None,
                 run_llm: bool = False, bu_name: str = "") -> Dict[str, Any]:
    runner = PipelineRunner(data_dir, out_dir, progress, run_llm, bu_name)
    return runner.run()
