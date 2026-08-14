# -*- coding: utf-8 -*-
"""28问深度会诊引擎 — 对标高维学堂经营透视智能体会诊流程

五层结构：
  Layer 1: 止血层 (Q1-Q5)   — 立即止血，识别亏损源
  Layer 2: 诊断层 (Q6-Q13)  — 深挖根因，区分症状与病因
  Layer 3: 决策层 (Q14-Q19) — 资源重配，渠道/组织决断
  Layer 4: 战略层 (Q20-Q24) — 打法复制，红线设定
  Layer 5: 验证层 (Q25-Q28) — 总结提炼，行动聚焦

职责：
  - generate_consultation(facts, hits) → 生成28问会诊序列（自适应排序）
  - consume_answers(facts, answers) → 结构化会诊摘要
  - get_consultation_summary(answers, facts) → 文本摘要（注入LLM叙事）
"""
from __future__ import annotations
import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ═══════════════════════════════════════════════════════════════
#  从YAML加载问题库（YAML优先，JSON后备，硬编码兜底）
# ═══════════════════════════════════════════════════════════════

def _load_questions_from_yaml() -> List[Dict[str, Any]]:
    """尝试从 agent/config/consultation_questions.yaml 加载问题定义"""
    yaml_paths = [
        Path(__file__).resolve().parent / "config" / "consultation_questions.yaml",
        Path(__file__).resolve().parent / "config" / "consultation_questions.json",
    ]
    for p in yaml_paths:
        if p.suffix == ".yaml" and p.exists():
            try:
                import yaml
                with open(p, "r", encoding="utf-8") as f:
                    data = yaml.safe_load(f)
                if isinstance(data, dict) and "questions" in data:
                    return data["questions"]
            except Exception:
                pass
        elif p.suffix == ".json" and p.exists():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and "questions" in data:
                    return data["questions"]
            except Exception:
                pass
    return []


# ═══════════════════════════════════════════════════════════════
#  硬编码问题模板（兜底 + 运行时模板填充）
# ═══════════════════════════════════════════════════════════════

def _builtin_questions() -> List[Dict[str, Any]]:
    """内置28问定义——当YAML不可用时的兜底。所有可替换字段使用{placeholder}格式。"""
    return [
        # ═══ Layer 1: 止血层 ═══
        {"id": "q1", "layer": 1, "layer_name": "止血层",
         "question": "目前1–5月整体净利率只有{net_margin}%，离{target_margin}%的基准线还差很远。这个偏低，是主营业务本身的盈利能力就这么薄，还是利润主要被前端投放、新品孵化这两块战略性投入吃掉了？",
         "context": "判断利润率偏低的根因是结构性问题还是战略性投入",
         "options": ["主营业务盈利能力偏薄", "被前端投放和新品孵化吃掉", "两者都有", "需要进一步分析"],
         "affects": ["S5", "S6", "S10"], "core": True},

        {"id": "q2", "layer": 1, "layer_name": "止血层",
         "question": "如果是战略性投入拖累的，主要来自投放，还是孵化？把这两块剥掉，成熟业务自身的净利率是多少？",
         "context": "量化战略性投入对利润的拖累程度",
         "options": ["主要来自投放", "主要来自孵化", "投放和孵化各占一半", "成熟业务净利率本身也不高"],
         "affects": ["S3", "S6", "S10"], "core": True},

        {"id": "q3", "layer": 1, "layer_name": "止血层",
         "question": "接下来你更倾向哪个方向？先收缩、砍掉亏损项止血，还是维持投入、靠后端复购做厚客户终身价值？",
         "context": "确定止血策略的优先级方向",
         "options": ["先收缩止血", "维持投入，做厚LTV", "两者兼顾，分品类区别对待"],
         "conditional_next": {"先收缩止血": "q4", "维持投入，做厚LTV": "q7", "两者兼顾，分品类区别对待": "q4"},
         "affects": ["S5", "S10"]},

        {"id": "q4", "layer": 1, "layer_name": "止血层",
         "question": "{incubate_name}项目累计亏损已达{incubate_loss}万，超出'{incubate_cap}万/{incubate_months}月'的上限一倍。它现在是还在爬坡期，还是这个模式本身已经跑不通？",
         "context": "孵化项目止损判断——爬坡期 vs 模式失效",
         "options": ["还在爬坡期，需要更多时间", "模式本身跑不通，应该止损", "方向对但执行有问题", "需要更多数据才能判断"],
         "affects": ["S1", "S10"], "core": False, "trigger_signal": "incubation_loss"},

        {"id": "q5", "layer": 1, "layer_name": "止血层",
         "question": "如果只是慢一拍，卡点在获客、单转化，还是后端承接？",
         "context": "精准定位增长瓶颈在哪个环节",
         "options": ["卡在获客环节", "卡在单转化环节", "卡在后端承接环节", "多个环节都有问题"],
         "affects": ["S1", "S3", "S2"]},

        # ═══ Layer 2: 诊断层 ═══
        {"id": "q6", "layer": 2, "layer_name": "诊断层",
         "question": "你倾向于止损，还是带条件再投一次？",
         "context": "止损纪律 vs 灵活判断的决策偏好",
         "options": ["止损，不再投入", "带条件再投一次（设定明确里程碑）", "暂不确定，需要讨论"],
         "conditional_next": {"止损，不再投入": "q7", "带条件再投一次（设定明确里程碑）": "q10", "暂不确定，需要讨论": "q7"},
         "affects": ["S10", "S1"]},

        {"id": "q7", "layer": 2, "layer_name": "诊断层",
         "question": "后端复购率前三阶稳定在48%—62%，到第四阶骤降到11%—38%。这个断崖是真实的，还是第四阶用户基数小、数字容易失真？",
         "context": "复购断崖根因判断——数据失真 vs 真实流失",
         "options": ["断崖真实，是结构性问题", "第四阶用户基数小，数字失真", "部分品类是真实的，部分不是"],
         "affects": ["S2"], "core": True},

        {"id": "q8", "layer": 2, "layer_name": "诊断层",
         "question": "如果断崖真实，它是集中在某几个品类，还是普遍现象？",
         "context": "判断复购断崖是品类特有问题还是系统性缺陷",
         "options": ["集中在某几个品类", "普遍现象", "还没有按品类拆开看过"],
         "conditional_next": {"集中在某几个品类": "q10", "普遍现象": "q9", "还没有按品类拆开看过": "q9"},
         "affects": ["S2", "S1"]},

        {"id": "q9", "layer": 2, "layer_name": "诊断层",
         "question": "针对第四阶这道坎，你更想投入资源把它补起来，还是接受自然衰减？",
         "context": "复购修复的ROI判断——值得投入修复 vs 接受自然规律",
         "options": ["投入资源把四阶补起来", "接受自然衰减，抓好前三阶", "先试点一个品类看看效果"],
         "affects": ["S2", "S5"]},

        {"id": "q10", "layer": 2, "layer_name": "诊断层",
         "question": "外部投放首单ROI只有{ext_roi}，低于内部的{int_roi}，而且外部占了{ext_share}%。这块外部获客，是真正该砍的亏损项，还是'首单让利、后端回收'的引流设计？",
         "context": "外部投放ROI低的结构性分析——战略性引流 vs 亏损黑洞",
         "options": ["首单让利、后端回收的引流设计", "真正该砍的亏损项", "部分渠道是引流设计，部分确实亏损"],
         "affects": ["S3", "S5", "S6"], "core": True},

        {"id": "q11", "layer": 2, "layer_name": "诊断层",
         "question": "这个'小幅盈利'是个平均值。是不是其中几个渠道的ROI明显低于1、在拖累整体？",
         "context": "渠道ROI的分布检查——均值掩盖了尾部风险",
         "options": ["有几个渠道ROI<1在拖累", "各渠道ROI比较平均", "还没有按渠道拆开看"],
         "affects": ["S3"], "core": False, "trigger_signal": "ext_dependency"},

        {"id": "q12", "layer": 2, "layer_name": "诊断层",
         "question": "你更倾向于把预算从外部收回投向内部，还是保住外部的量通过换素材把ROI拉起来？",
         "context": "外部vs内部渠道的预算重配决策",
         "options": ["预算从外部收回投向内部", "保住外部量，优化素材提升ROI", "两者并行，逐步过渡"],
         "affects": ["S3", "S5"]},

        {"id": "q13", "layer": 2, "layer_name": "诊断层",
         "question": "获客的投入产出比目前约{intake_ratio}，离健康线{healthy_ratio}还有距离。这是获客质量偏薄，还是客户终身价值没算全？",
         "context": "获客ROI低的根因——获客端问题 vs LTV端问题",
         "options": ["获客质量偏薄（前端问题）", "客户终身价值没算全（后端问题）", "两端都有问题"],
         "affects": ["S3", "S2", "S5"]},

        # ═══ Layer 3: 决策层 ═══
        {"id": "q14", "layer": 3, "layer_name": "决策层",
         "question": "如果卡在获客成本太高，是渠道太贵，还是转化率太低？",
         "context": "获客成本高的精准拆解——渠道价差 vs 效率问题",
         "options": ["渠道太贵（信息流成本上涨）", "转化率太低（素材/落地页效率问题）", "两者都有"],
         "conditional_next": {"渠道太贵（信息流成本上涨）": "q16", "转化率太低（素材/落地页效率问题）": "q15", "两者都有": "q15"},
         "affects": ["S3"]},

        {"id": "q15", "layer": 3, "layer_name": "决策层",
         "question": "你想先啃见效快的那一头（压获客成本），还是先动更慢但更根本的那一头（做厚LTV）？",
         "context": "战术节奏选择——快赢 vs 慢赢",
         "options": ["先压获客成本（见效快）", "先做厚LTV（更根本）", "两条腿同时走"],
         "affects": ["S3", "S2", "S5"]},

        {"id": "q16", "layer": 3, "layer_name": "决策层",
         "question": "目前{ext_share}%的流量依赖付费外部。内部流量、老客转介绍这些渠道，是没投入资源去做，还是做了但转化跟不上？",
         "context": "内部渠道潜力评估——资源不足 vs 效果不好",
         "options": ["没投入资源去做", "做了但转化跟不上", "两类渠道情况不同"],
         "affects": ["S3"], "core": True},

        {"id": "q17", "layer": 3, "layer_name": "决策层",
         "question": "对于内部流量渠道，你倾向于小规模试点验证，还是直接全线铺开？",
         "context": "内部渠道的推进节奏选择",
         "options": ["小规模试点验证", "直接全线铺开", "选1-2个品类先跑通"],
         "affects": ["S3", "S10"]},

        {"id": "q18", "layer": 3, "layer_name": "决策层",
         "question": "如果要把外部依赖从{ext_share}%降到{target_ext}%，你最担心什么？",
         "context": "渠道转型的风险识别——找到最大的恐惧点才能设计对策",
         "options": ["担心收入断崖式下滑", "担心内部渠道接不住量", "担心组织能力和人才跟不上", "担心短期内ROI反而更差"],
         "affects": ["S3", "S5", "S7"]},

        {"id": "q19", "layer": 3, "layer_name": "决策层",
         "question": "交付命脉集中在少数几位头部老师身上。这份号召力，有多少来自'非他不可'的个人影响力？",
         "context": "IP/老师依赖度诊断——个人品牌 vs 体系能力",
         "options": ["完全是非他不可的个人影响力", "部分是个人IP，部分是课程体系", "课程和体系才是核心竞争力"],
         "affects": ["S7", "S1"], "core": True},

        # ═══ Layer 4: 战略层 ═══
        {"id": "q20", "layer": 4, "layer_name": "战略层",
         "question": "具体哪几个品类是由单一老师独家支撑、一旦他离开就会塌？",
         "context": "识别关键人员风险——体系化的起点",
         "options": ["已经识别出品类存在单一依赖", "不确定，需要进一步盘点", "目前没有明显单一依赖"],
         "affects": ["S7", "S1"]},

        {"id": "q21", "layer": 4, "layer_name": "战略层",
         "question": "对这几位头部老师，你倾向于深度绑定打造IP，还是推进去个人化？",
         "context": "IP战略方向——绑定vs去个人化是不同增长路线",
         "options": ["深度绑定打造IP", "推进去个人化（方法论文档化）", "双轨并行：头部绑定IP+腰部去个人化"],
         "affects": ["S7", "S1"]},

        {"id": "q22", "layer": 4, "layer_name": "战略层",
         "question": "外部投放ROI、前端人效、后端人效，这三条红线你分别定在多少？",
         "context": "经营红线的明确化——为组织设定可执行的边界",
         "options": ["已经有明确红线", "红线不清晰，需要讨论", "目前没有设红线的习惯"],
         "affects": ["S3", "S7", "S5", "S6"]},

        {"id": "q23", "layer": 4, "layer_name": "战略层",
         "question": "{incubate_winner_a}(+{profit_a}万)、{incubate_winner_b}(+{profit_b}万)这两个跑通的孵化项目，背后是有一套可复制的打法，还是恰好赶上品类红利？",
         "context": "成功孵化的归因——可复制的方法论 vs 运气/红利",
         "options": ["有一套可复制的打法", "恰好赶上品类红利", "部分是打法、部分是红利"],
         "conditional_next": {"有一套可复制的打法": "q24", "恰好赶上品类红利": "q24", "部分是打法、部分是红利": "q24"},
         "affects": ["S1", "S10", "S4"]},

        {"id": "q24", "layer": 4, "layer_name": "战略层",
         "question": "如果打法可复制，你准备下一个孵化什么方向？如果不可复制，怎么让下一个孵化项目提高成功率？",
         "context": "孵化策略的下一步——复制放大vs流程改进",
         "options": ["已有明确的下一个孵化方向", "需要先提炼当前打法再决定", "需要改进孵化流程和评估标准"],
         "affects": ["S10", "S1", "S4"]},

        # ═══ Layer 5: 验证层 ═══
        {"id": "q25", "layer": 5, "layer_name": "验证层",
         "question": "'先收费、再阶梯缴费'这套模式让成熟盘非常稳。这是模式本身的能力，还是成熟品类客户本就黏性高？",
         "context": "收费模式的归因——模式能力 vs 品类特性",
         "options": ["是模式本身的能力", "是成熟品类客户黏性高", "两者共同作用"],
         "affects": ["S2", "S5"]},

        {"id": "q26", "layer": 5, "layer_name": "验证层",
         "question": "这套模式能不能推广到增长盘（H2品类）？卡点在哪？",
         "context": "已验证模式的扩散潜力与障碍识别",
         "options": ["可以推广，H2品类适合", "有卡点，需要先解决具体问题", "不适合，H2品类客户不同"],
         "affects": ["S2", "S10"]},

        {"id": "q27", "layer": 5, "layer_name": "验证层",
         "question": "回顾这28问，你认为第四事业部最核心的3个问题是什么？",
         "context": "提炼核心矛盾——帮助决策者聚焦",
         "options": ["已明确3个核心问题", "需要更多讨论才能确定", "问题太多，难以聚焦"],
         "affects": ["S5", "S10"]},

        {"id": "q28", "layer": 5, "layer_name": "验证层",
         "question": "针对这3个问题，你接下来30天最想推动哪一件事？",
         "context": "从28问到1件事——把分析的广度收敛为执行的聚焦点",
         "options": ["已确定30天内要推动的一件事", "还在思考中", "需要和团队讨论后决定"],
         "affects": ["S5", "S10", "S7"]},
    ]


# ═══════════════════════════════════════════════════════════════
#  数据类型提取辅助函数
# ═══════════════════════════════════════════════════════════════

def _safe_num(val, default=0):
    """安全转数字"""
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def _extract_context(facts: Dict[str, Any], hits: List[Dict[str, Any]]) -> Dict[str, Any]:
    """从 facts/hits 中提取会诊所需的全部上下文数据。

    Returns dict of placeholder → value mappings for question templates.
    """
    bu = facts.get("bu") or {}
    meta = facts.get("meta") or {}
    cats = facts.get("cats") or []
    incubate = facts.get("incubate") or []
    water_tower = facts.get("water_tower") or {}
    top3_share = facts.get("top3_profit_share")

    ctx: Dict[str, Any] = {}

    # 净利率数据
    ctx["net_margin"] = f"{_safe_num(bu.get('rate'), 0):.1f}"
    ctx["target_margin"] = "15"  # Q1基准线
    ctx["bu_rate"] = f"{_safe_num(bu.get('rate'), 0):.1f}"

    # 外部获客数据
    ctx["ext_share"] = f"{_safe_num(bu.get('ext_r'), 0):.0f}"
    ctx["ext_roi"] = "0.65"      # 默认：外部首单ROI
    ctx["int_roi"] = "1.3"       # 默认：内部ROI
    ctx["target_ext"] = "40"     # Q18目标

    # 复购数据（从品类中提取r1/r2/r3/r4）
    r4_cats = [c for c in cats if c.get("r4") is not None]
    if r4_cats:
        r4_vals = [_safe_num(c.get("r4"), 0) for c in r4_cats]
        if r4_vals:
            ctx["r4_min"] = f"{min(r4_vals):.0f}"
            ctx["r4_max"] = f"{max(r4_vals):.0f}"
        else:
            ctx["r4_min"], ctx["r4_max"] = "11", "38"
    else:
        ctx["r4_min"], ctx["r4_max"] = "11", "38"

    # 获客ROI相关
    ctx["intake_ratio"] = "1.6"  # Q13默认
    ctx["healthy_ratio"] = "3"

    # 孵化项目数据（用于Q4模板）
    worst_incubate = None
    max_loss = 0
    for inc in incubate:
        loss = abs(_safe_num(inc.get("cum", 0), 0))
        if loss > max_loss and loss > 0:
            max_loss = loss
            worst_incubate = inc
    if worst_incubate:
        ctx["incubate_name"] = str(worst_incubate.get("n", "某品类"))
        ctx["incubate_loss"] = f"{abs(_safe_num(worst_incubate.get('cum'), 0)):.0f}"
    else:
        ctx["incubate_name"] = "某孵化"
        ctx["incubate_loss"] = "400"
    ctx["incubate_cap"] = "200"
    ctx["incubate_months"] = "12"

    # 成功的孵化项目（用于Q23模板）
    positive_incubate = sorted(
        [i for i in incubate if _safe_num(i.get("np", 0), 0) > 0],
        key=lambda x: _safe_num(x.get("np", 0)),
        reverse=True,
    )[:2]
    if len(positive_incubate) >= 2:
        ctx["incubate_winner_a"] = str(positive_incubate[0].get("n", "品类A"))
        ctx["profit_a"] = f"{_safe_num(positive_incubate[0].get('np'), 0):.0f}"
        ctx["incubate_winner_b"] = str(positive_incubate[1].get("n", "品类B"))
        ctx["profit_b"] = f"{_safe_num(positive_incubate[1].get('np'), 0):.0f}"
    elif len(positive_incubate) == 1:
        ctx["incubate_winner_a"] = str(positive_incubate[0].get("n", "品类A"))
        ctx["profit_a"] = f"{_safe_num(positive_incubate[0].get('np'), 0):.0f}"
        ctx["incubate_winner_b"] = "品类B"
        ctx["profit_b"] = "X"
    else:
        # 从cats中找盈利品类作为后备
        positive_cats = sorted(
            [c for c in cats if _safe_num(c.get("np"), 0) > 50],
            key=lambda x: _safe_num(x.get("np"), 0),
            reverse=True,
        )[:2]
        if len(positive_cats) >= 2:
            ctx["incubate_winner_a"] = str(positive_cats[0].get("n", "品类A"))
            ctx["profit_a"] = f"{_safe_num(positive_cats[0].get('np'), 0):.0f}"
            ctx["incubate_winner_b"] = str(positive_cats[1].get("n", "品类B"))
            ctx["profit_b"] = f"{_safe_num(positive_cats[1].get('np'), 0):.0f}"
        else:
            ctx["incubate_winner_a"] = "品类A"
            ctx["profit_a"] = "X"
            ctx["incubate_winner_b"] = "品类B"
            ctx["profit_b"] = "X"

    # 利润集中度
    if top3_share is not None:
        ctx["top3_share"] = f"{_safe_num(top3_share):.0f}"

    # H2品类数量（用于Q26）
    ctx["h2_count"] = str(len(facts.get("H2") or []))

    # 水塔数据
    if water_tower and water_tower.get("n"):
        ctx["water_tower_name"] = str(water_tower.get("n", ""))
        ctx["water_tower_np"] = f"{_safe_num(water_tower.get('cum_np5'), 0):.0f}"

    return ctx


def _fill_template(text: str, ctx: Dict[str, Any]) -> str:
    """安全填充模板中的占位符。未找到的占位符保留原样并标记。"""
    try:
        return text.format(**ctx)
    except KeyError as e:
        return text
    except ValueError:
        return text


# ═══════════════════════════════════════════════════════════════
#  信号检测：从数据中识别需要优先关注的问题领域
# ═══════════════════════════════════════════════════════════════

def detect_signals(facts: Dict[str, Any], hits: List[Dict[str, Any]]) -> Dict[str, Any]:
    """分析 facts 和 hits，检测触发自适应排序的数据信号。

    Returns:
        signals dict:
        {
            "ext_dependency": bool,       # 外部获客依赖 > 50%
            "negative_margin": bool,      # 存在负边际利润品类
            "teacher_dependency": bool,   # 利润集中在头部老师
            "incubation_loss": bool,      # 孵化项目亏损超限
            "retention_dropoff": bool,    # 复购断崖（四阶骤降）
            "revenue_concentration": bool, # Top3利润集中度过高
            "margin_risk": bool,          # 整体净利率偏低
            "growth_decline": bool,       # 收入增长下滑
            "signal_strength": {...},     # 各信号强度 0.0-1.0
            "prioritized_modules": [...],  # 优先关注的模块
            "prioritized_ids": [...],      # 优先提问的问题ID
        }
    """
    bu = facts.get("bu") or {}
    cats = facts.get("cats") or []
    incubate = facts.get("incubate") or []
    top3_share = facts.get("top3_profit_share")

    signals: Dict[str, Any] = {
        "ext_dependency": False,
        "negative_margin": False,
        "teacher_dependency": False,
        "incubation_loss": False,
        "retention_dropoff": False,
        "revenue_concentration": False,
        "margin_risk": False,
        "growth_decline": False,
        "signal_strength": {},
        "prioritized_modules": [],
        "prioritized_ids": [],
    }

    # 1. 外部获客依赖检测
    ext_r = _safe_num(bu.get("ext_r"), 0)
    if ext_r > 50:
        signals["ext_dependency"] = True
        signals["signal_strength"]["ext_dependency"] = min(1.0, (ext_r - 50) / 50)
        signals["prioritized_modules"].append("S3")
        signals["prioritized_ids"].extend(["q10", "q11", "q12", "q13", "q16", "q17", "q18"])

    # 2. 负边际利润检测
    neg_margin_cats = [c for c in cats if _safe_num(c.get("acq_margin"), 0) < -5]
    if neg_margin_cats:
        signals["negative_margin"] = True
        signals["signal_strength"]["negative_margin"] = min(1.0, len(neg_margin_cats) / 5)
        signals["prioritized_modules"].append("S1")
        signals["prioritized_ids"].extend(["q1", "q2", "q4", "q5", "q6"])

    # 3. 整体净利率偏低
    rate = _safe_num(bu.get("rate"), 0)
    if rate < 10:
        signals["margin_risk"] = True
        signals["signal_strength"]["margin_risk"] = min(1.0, (10 - rate) / 10)
        signals["prioritized_modules"].append("S5")

    # 4. 孵化项目亏损超限
    incubation_overrun = [i for i in incubate if _safe_num(i.get("cum"), 0) < -200]
    if incubation_overrun:
        signals["incubation_loss"] = True
        signals["signal_strength"]["incubation_loss"] = min(1.0, len(incubation_overrun) / 3)
        signals["prioritized_modules"].append("S10")
        signals["prioritized_ids"].extend(["q4", "q6"])

    # 5. 复购断崖检测
    r4_cats = [c for c in cats if c.get("r4") is not None and c.get("r3") is not None]
    if r4_cats:
        drops = []
        for c in r4_cats:
            r3 = _safe_num(c.get("r3"), 0)
            r4 = _safe_num(c.get("r4"), 0)
            if r3 > 30 and r4 > 0:
                drops.append((r3 - r4) / max(r3, 1))
        if drops and sum(drops) / len(drops) > 0.3:
            signals["retention_dropoff"] = True
            signals["signal_strength"]["retention_dropoff"] = min(1.0, sum(drops) / len(drops))
            signals["prioritized_modules"].append("S2")
            signals["prioritized_ids"].extend(["q7", "q8", "q9"])

    # 6. 利润集中度
    if top3_share is not None and _safe_num(top3_share) >= 80:
        signals["revenue_concentration"] = True
        signals["signal_strength"]["revenue_concentration"] = min(1.0, (_safe_num(top3_share) - 60) / 40)
        signals["prioritized_modules"].append("S10")
        signals["prioritized_ids"].extend(["q20", "q21", "q23", "q24"])

    # 7. 老师依赖检测（从hits中找S7相关信号 + 利润集中度）
    s7_hits = [h for h in hits if h.get("module") == "S7" and h.get("level") in ("red", "orange")]
    if s7_hits or (signals["revenue_concentration"] and len(cats) > 5):
        signals["teacher_dependency"] = True
        signals["signal_strength"]["teacher_dependency"] = 0.6 if s7_hits else 0.3
        signals["prioritized_modules"].append("S7")
        signals["prioritized_ids"].extend(["q19", "q20", "q21"])

    # 8. 收入增长下滑（从hits中找S5趋势信号）
    s5_decline = [h for h in hits if h.get("module") == "S5" and "下滑" in str(h.get("title", ""))]
    if s5_decline:
        signals["growth_decline"] = True
        signals["signal_strength"]["growth_decline"] = 0.7

    # 去重
    signals["prioritized_modules"] = list(dict.fromkeys(signals["prioritized_modules"]))
    signals["prioritized_ids"] = list(dict.fromkeys(signals["prioritized_ids"]))

    return signals


# ═══════════════════════════════════════════════════════════════
#  问题生成：加载模板 → 填充上下文 → 自适应排序
# ═══════════════════════════════════════════════════════════════

def _load_question_templates() -> List[Dict[str, Any]]:
    """加载问题模板：YAML优先，否则使用内置定义。"""
    yaml_qs = _load_questions_from_yaml()
    if yaml_qs and len(yaml_qs) >= 20:
        return yaml_qs
    return _builtin_questions()


def generate_consultation(
    facts: Dict[str, Any],
    hits: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """生成完整的28问深度会诊流程。

    根据数据信号自适应排序：
      - 核心问题（core=True）始终保留且位于各层前列
      - 触发信号的问题（trigger_signal匹配）提升到本层之前
      - Layer 5（验证层）始终在最后
      - 问题模板使用 facts 中的实际数据填充占位符

    Args:
        facts: load_facts() 返回的完整事实字典
        hits: scan_rules() 返回的规则命中列表

    Returns:
        28个问题字典的列表，每个包含：
        - id, layer, layer_name, question, context, options
        - affects, dynamic_order（生成时的动态序号）
    """
    if hits is None:
        hits = []

    # 1. 检测信号
    signals = detect_signals(facts, hits)

    # 2. 加载模板并提取上下文
    templates = _load_question_templates()
    ctx = _extract_context(facts, hits)

    # 3. 填充占位符
    filled_questions = []
    for tpl in deepcopy(templates):
        tpl["question"] = _fill_template(tpl.get("question", ""), ctx)
        tpl["context"] = _fill_template(tpl.get("context", ""), ctx)
        filled_questions.append(tpl)

    # 4. 自适应排序
    prioritized_ids = set(signals.get("prioritized_ids", []))
    core_ids = {q["id"] for q in filled_questions if q.get("core")}
    all_triggered = prioritized_ids | core_ids

    def _sort_key(q: Dict[str, Any]) -> Tuple[int, int, int]:
        qid = q.get("id", "")
        layer = q.get("layer", 5)

        # 关键排序信号：
        # - signal_boost: 被信号触发=0（优先），否则=1
        # - is_core: 核心问题=0（优先），否则=1
        # - layer: 按层级排序
        signal_boost = 0 if qid in prioritized_ids else 1
        is_core = 0 if q.get("core") else 1

        # Layer 5 (验证层) 始终排在最后，不管信号
        if layer == 5:
            return (2, 0, 0)

        return (0, signal_boost, (is_core * 100) + layer)

    ordered = sorted(filled_questions, key=_sort_key)

    # 5. 保持Layer 5在末尾（已在sort_key中处理，但确保Q27,Q28在Q25,Q26之后）
    layer5_qs = [q for q in ordered if q.get("layer") == 5]
    non_layer5 = [q for q in ordered if q.get("layer") != 5]
    ordered = non_layer5 + layer5_qs

    # 6. 赋予动态序号
    for i, q in enumerate(ordered):
        q["dynamic_order"] = i + 1

    return ordered


# ═══════════════════════════════════════════════════════════════
#  答案消费：将会诊回答转为结构化摘要
# ═══════════════════════════════════════════════════════════════

def consume_answers(
    facts: Dict[str, Any],
    answers: Dict[str, Any],
) -> Dict[str, Any]:
    """消费会诊答案，生成结构化摘要。

    将用户对28问的回答转化为可注入LLM prompt的结构化数据，
    用于影响后续分析模块的优先级和叙事角度。

    Args:
        facts: 原始事实数据
        answers: {qid: selected_option} 格式的答案字典。
                值可以是字符串（选项文本）或包含额外元数据的字典。

    Returns:
        consultation_summary dict:
        {
            "total_answered": int,
            "completion_pct": float,
            "layers": {1: {...}, 2: {...}, ...},  # 每层的答案摘要
            "insights": {
                "strategy_preference": str,         # 战略偏好：止血 vs 增长
                "channel_stance": str,              # 渠道立场：外部 vs 内部
                "organization_stance": str,         # 组织立场：绑定IP vs 去个人化
                "risk_tolerance": str,              # 风险承受度：激进 vs 保守
                "core_contradictions": List[str],   # 核心矛盾清单
                "top_3_problems": List[str],        # Q27识别的3个核心问题
                "next_30d_action": str,             # Q28的30天行动
            },
            "module_impact": {                      # 对S1-S10的权重调整
                "S1": {"priority_boost": float, "angle": str},
                ...
            },
            "answer_map": {qid: value},             # 原始答案映射（去重）
            "narrative_injections": List[str],      # 可注入LLM叙事的关键句
        }
    """
    # 标准化答案格式
    clean_answers: Dict[str, str] = {}
    for k, v in answers.items():
        if isinstance(v, dict):
            clean_answers[k] = v.get("value", v.get("answer", str(v)))
        else:
            clean_answers[k] = str(v)

    total_questions = 28
    answered_count = len(clean_answers)
    completion_pct = round(answered_count / total_questions * 100, 1)

    # 模板映射：找出每个qid的完整定义
    templates = _load_question_templates()
    qmap = {q["id"]: q for q in templates}

    # 逐层汇总
    layers: Dict[int, Dict[str, Any]] = {}
    for layer in range(1, 6):
        layer_qs = [q for q in templates if q.get("layer") == layer]
        layer_answers = {}
        for q in layer_qs:
            qid = q["id"]
            if qid in clean_answers:
                layer_answers[qid] = {
                    "question": q.get("question", ""),
                    "answer": clean_answers[qid],
                    "affects": q.get("affects", []),
                }
        layers[layer] = {
            "name": {1: "止血层", 2: "诊断层", 3: "决策层", 4: "战略层", 5: "验证层"}.get(layer, ""),
            "total": len(layer_qs),
            "answered": len(layer_answers),
            "answers": layer_answers,
        }

    # 洞察提取
    insights: Dict[str, Any] = {
        "strategy_preference": _infer_strategy_preference(clean_answers, qmap),
        "channel_stance": _infer_channel_stance(clean_answers, qmap),
        "organization_stance": _infer_org_stance(clean_answers, qmap),
        "risk_tolerance": _infer_risk_tolerance(clean_answers, qmap),
        "core_contradictions": _extract_contradictions(clean_answers, qmap, facts),
        "top_3_problems": _extract_top_problems(clean_answers),
        "next_30d_action": clean_answers.get("q28", ""),
    }

    # 模块影响权重
    module_impact = _compute_module_impact(clean_answers, qmap, facts)

    # 叙事注入点
    narrative_injections = _generate_narrative_injections(clean_answers, qmap, facts, insights)

    return {
        "total_answered": answered_count,
        "completion_pct": completion_pct,
        "layers": layers,
        "insights": insights,
        "module_impact": module_impact,
        "answer_map": clean_answers,
        "narrative_injections": narrative_injections,
    }


# ═══════════════════ 洞察推理辅助函数 ═══════════════════

def _infer_strategy_preference(answers: Dict[str, str], qmap: Dict[str, Dict]) -> str:
    """从Q3/Q6的答案推断战略偏好"""
    q3 = answers.get("q3", "")
    q6 = answers.get("q6", "")

    if "先收缩" in q3:
        return "收缩止血优先——倾向于先砍掉亏损项，再做增长"
    elif "维持投入" in q3:
        return "增长投资优先——愿意承受短期亏损换取长期LTV"
    elif "两者兼顾" in q3:
        return "平衡策略——分品类区别对待，盈利盘守+亏损盘收缩"

    if "止损" in q6:
        return "止损倾向明确——对亏损项目零容忍"
    elif "带条件" in q6:
        return "条件性投入——愿意给有潜力的项目第二次机会"

    return "未明确"


def _infer_channel_stance(answers: Dict[str, str], qmap: Dict[str, Dict]) -> str:
    """从渠道相关问题推断渠道策略立场"""
    q12 = answers.get("q12", "")
    q16 = answers.get("q16", "")
    q18 = answers.get("q18", "")

    internal_lean = any(x in q12 for x in ["收回", "内部"])
    external_lean = any(x in q12 for x in ["保住外部", "外部"])

    concerns = []
    if "收入断崖" in q18:
        concerns.append("最大顾虑：收入断崖式下滑")
    elif "内部渠道接不住" in q18:
        concerns.append("最大顾虑：内部渠道承接能力不足")
    elif "组织能力" in q18:
        concerns.append("最大顾虑：组织能力跟不上转型")

    if internal_lean:
        return "倾向于内向型渠道策略——预算从外部回收，强化内部流量。" + " ".join(concerns)
    elif external_lean:
        return "倾向于维持外部投放——通过素材优化提效，暂不收缩。" + " ".join(concerns)
    return "渠道策略未明确。" + " ".join(concerns)


def _infer_org_stance(answers: Dict[str, str], qmap: Dict[str, Dict]) -> str:
    """从IP/老师相关回答推断组织立场"""
    q19 = answers.get("q19", "")
    q21 = answers.get("q21", "")

    if "非他不可" in q19:
        if "深度绑定" in q21:
            return "IP绑定路线——承认头部老师不可替代，选择深度绑定打造IP"
        elif "去个人化" in q21:
            return "体系化路线——尽管老师影响力很大，仍选择推进去个人化，建设课程体系"
    elif "课程和体系" in q19:
        return "体系自信——认为核心竞争力在于课程体系而非个人IP"

    if "深度绑定" in q21:
        return "IP绑定路线——倾向于深度绑定头部老师打造IP"
    elif "去个人化" in q21:
        return "去个人化路线——推进方法论文档化，降低个人依赖"
    return "组织立场未明确"


def _infer_risk_tolerance(answers: Dict[str, str], qmap: Dict[str, Dict]) -> str:
    """推断风险承受度"""
    conservative_signals = 0
    aggressive_signals = 0

    q3 = answers.get("q3", "")
    q6 = answers.get("q6", "")
    q9 = answers.get("q9", "")
    q17 = answers.get("q17", "")
    q22 = answers.get("q22", "")

    if "收缩" in q3:
        conservative_signals += 1
    elif "维持投入" in q3:
        aggressive_signals += 1
    if "止损" in q6:
        conservative_signals += 1
    if "补起来" in q9:
        aggressive_signals += 1
    if "试点" in q17:
        conservative_signals += 1
    elif "铺开" in q17:
        aggressive_signals += 1
    if "已有明确红线" in q22:
        conservative_signals += 1

    if conservative_signals > aggressive_signals:
        return "偏保守——倾向于小步验证、设定红线、控制风险"
    elif aggressive_signals > conservative_signals:
        return "偏激进——愿意投入资源、接受试错、追求增长"
    return "中性——在保守与激进之间寻求平衡"


def _extract_contradictions(answers: Dict[str, str], qmap: Dict[str, Dict], facts: Dict) -> List[str]:
    """识别会诊中暴露出的核心矛盾"""
    contradictions = []

    # 信号1：外部依赖高但又不愿收缩 → 矛盾
    q12 = answers.get("q12", "")
    q16 = answers.get("q16", "")
    bu = facts.get("bu") or {}
    ext_r = _safe_num(bu.get("ext_r"), 0)
    if ext_r > 50 and "保住外部" in q12:
        contradictions.append("高外部依赖({}%)与不愿收缩投放构成资源分配矛盾".format(int(ext_r)))

    # 信号2：利润率低但不愿止损 → 矛盾
    q3 = answers.get("q3", "")
    if _safe_num(bu.get("rate"), 0) < 10 and "维持投入" in q3:
        contradictions.append("低净利率({}%)与维持投入策略之间的矛盾——资源从哪里来？".format(
            f"{_safe_num(bu.get('rate'), 0):.1f}"))

    # 信号3：老师依赖高但不想去个人化 → 矛盾
    q19 = answers.get("q19", "")
    q21 = answers.get("q21", "")
    if "非他不可" in q19 and "深度绑定" in q21:
        contradictions.append("承认高度依赖个人IP但仍选择绑定而非去风险——系统性脆弱未被解决")

    # 信号4：四阶断崖真实但不投入修复 → 矛盾
    q7 = answers.get("q7", "")
    q9 = answers.get("q9", "")
    if "真实" in q7 and "接受" in q9:
        contradictions.append("确认复购断崖是真实的但选择接受自然衰减——LTV增长故事缺少证据支撑")

    # 信号5：获客ROI低但归因为LTV没算全 → 可能回避前端问题
    q13 = answers.get("q13", "")
    if "没算全" in q13:
        contradictions.append("将获客ROI低归因为LTV计算不全——可能回避了实际的获客质量/渠道效率问题")

    return contradictions or ["会诊答案中尚未暴露明显的策略矛盾——可能需要更深层追问"]


def _extract_top_problems(answers: Dict[str, str]) -> List[str]:
    """从Q27答案提取3个核心问题"""
    q27 = answers.get("q27", "")
    if "已明确" in q27 or "核心问题" in q27:
        return ["Q27已确认但具体内容需要额外输入", "—", "—"]
    return ["待确认", "待确认", "待确认"]


def _compute_module_impact(
    answers: Dict[str, str],
    qmap: Dict[str, Dict],
    facts: Dict[str, Any],
) -> Dict[str, Dict[str, Any]]:
    """根据会诊答案，计算对S1-S10各模块的权重调整和叙事角度。

    默认各模块权重为1.0；根据答案上调或下调。
    """
    modules = {
        f"S{i}": {"priority_boost": 1.0, "angle": ""}
        for i in range(1, 11)
    }

    # 逐答案分析对模块的影响
    for qid, answer in answers.items():
        q = qmap.get(qid, {})
        affects = q.get("affects", [])

        # Q3: 收缩→S5/S10优先级↑ / 维持→S2/S3优先级↑
        if qid == "q3":
            if "收缩" in answer:
                for m in ["S5", "S6", "S10"]:
                    modules[m]["priority_boost"] += 0.3
                    if not modules[m]["angle"]:
                        modules[m]["angle"] = "聚焦止血与成本优化"
            elif "维持投入" in answer:
                for m in ["S2", "S3"]:
                    modules[m]["priority_boost"] += 0.3
                    if not modules[m]["angle"]:
                        modules[m]["angle"] = "聚焦LTV增长与渠道效率"

        # Q10: 引流设计→S3(维持) / 亏损项→S3(收缩)&S6↑
        if qid == "q10":
            if "砍" in answer or "亏损" in answer:
                for m in ["S3", "S6"]:
                    modules[m]["priority_boost"] += 0.2
                    if not modules[m]["angle"]:
                        modules[m]["angle"] = "外部渠道收缩优化"

        # Q19: 非他不可→S7↑↑
        if qid == "q19":
            if "非他不可" in answer:
                modules["S7"]["priority_boost"] += 0.5
                modules["S7"]["angle"] = "组织风险——IP依赖是生存级问题"

        # Q21: 绑定IP→S7(IP方向) / 去个人化→S7(体系方向)&S1↑
        if qid == "q21":
            if "深度绑定" in answer:
                modules["S7"]["priority_boost"] += 0.2
                if "组织风险" not in (modules["S7"]["angle"] or ""):
                    modules["S7"]["angle"] = "IP品牌化路线"
            elif "去个人化" in answer:
                modules["S7"]["priority_boost"] += 0.2
                modules["S1"]["priority_boost"] += 0.2
                modules["S7"]["angle"] = "体系化去风险路线"

        # Q22: 已有红线→S5/S3(精确) / 没有→S5(盲区标注)
        if qid == "q22":
            if "没有" in answer or "不清晰" in answer:
                modules["S5"]["priority_boost"] += 0.3
                if not modules["S5"]["angle"]:
                    modules["S5"]["angle"] = "需要先设定经营红线（盲区）"

        # Q25: 模式能力→S2↑(复制) / 品类特性→S1↑(品类深耕)
        if qid == "q25":
            if "模式本身" in answer:
                modules["S2"]["priority_boost"] += 0.2
                if not modules["S2"]["angle"]:
                    modules["S2"]["angle"] = "收费模式可复制——推进到增长盘"
            elif "品类" in answer:
                modules["S1"]["priority_boost"] += 0.2

        # 通用：affected模块轻微加权
        for m in affects:
            if m in modules:
                modules[m]["priority_boost"] += 0.05

    # 裁剪浮点数
    for m in modules:
        modules[m]["priority_boost"] = round(modules[m]["priority_boost"], 2)

    return modules


def _generate_narrative_injections(
    answers: Dict[str, str],
    qmap: Dict[str, Dict],
    facts: Dict[str, Any],
    insights: Dict[str, Any],
) -> List[str]:
    """生成可注入LLM叙事prompt的关键句"""
    injections = []

    # 战略偏好
    pref = insights.get("strategy_preference", "")
    if pref:
        injections.append(f"【会诊·战略偏好】{pref}")

    # 渠道立场
    stance = insights.get("channel_stance", "")
    if stance:
        injections.append(f"【会诊·渠道立场】{stance}")

    # 组织立场
    org = insights.get("organization_stance", "")
    if org:
        injections.append(f"【会诊·组织立场】{org}")

    # 风险承受
    risk = insights.get("risk_tolerance", "")
    if risk:
        injections.append(f"【会诊·风险承受】{risk}")

    # 核心矛盾
    contras = insights.get("core_contradictions", [])
    for c in contras[:3]:
        if c:
            injections.append(f"【会诊·矛盾】{c}")

    # Q25-Q26 模式可复制性
    q25 = answers.get("q25", "")
    q26 = answers.get("q26", "")
    if q25 and q26:
        injections.append(f"【会诊·模式扩散】Q25判定：{q25}；Q26判定：{q26}")

    # 北极星判断
    q3 = answers.get("q3", "")
    q15 = answers.get("q15", "")
    if "LTV" in q3 or "LTV" in q15:
        injections.append("【会诊·北极星方向】用户LTV深度优先于品类广度")
    elif "获客成本" in q15 or "收缩" in q3:
        injections.append("【会诊·北极星方向】效率优化优先于规模扩张")

    return injections


# ═══════════════════════════════════════════════════════════════
#  文本摘要生成（供LLM prompt注入）
# ═══════════════════════════════════════════════════════════════

def get_consultation_summary(
    answers: Dict[str, Any],
    facts: Optional[Dict[str, Any]] = None,
) -> str:
    """生成会诊的文本摘要，可直接注入LLM的叙事prompt中。

    格式设计为容易被LLM理解的Markdown结构。

    Args:
        answers: {qid: answer} 答案字典
        facts: 可选，原始事实数据（用于补充上下文）

    Returns:
        Markdown格式的会诊摘要文本
    """
    if facts is None:
        facts = {}

    summary = consume_answers(facts, answers)
    insights = summary.get("insights", {})
    layers = summary.get("layers", {})
    module_impact = summary.get("module_impact", {})
    injections = summary.get("narrative_injections", [])

    lines = [
        "## 深度会诊摘要（28问）",
        "",
        f"已回答：{summary.get('total_answered', 0)}/28 题（{summary.get('completion_pct', 0)}%）",
        "",
    ]

    # 逐层汇总
    for layer_num in range(1, 6):
        layer = layers.get(layer_num, {})
        if not layer:
            continue
        name = layer.get("name", f"Layer {layer_num}")
        answered = layer.get("answered", 0)
        total = layer.get("total", 0)
        lines.append(f"### {name}（{answered}/{total}）")
        for qid, qa in layer.get("answers", {}).items():
            q_text = qa.get("question", "").split("。")[0] + "。" if "。" in qa.get("question", "") else qa.get("question", "")[:60]
            answer = qa.get("answer", "")
            lines.append(f"- **{qid}**: {answer}")
        lines.append("")

    # 洞察提炼
    lines.append("### 洞察提炼")
    for key, label in [
        ("strategy_preference", "战略偏好"),
        ("channel_stance", "渠道立场"),
        ("organization_stance", "组织立场"),
        ("risk_tolerance", "风险承受度"),
    ]:
        val = insights.get(key, "")
        if val:
            lines.append(f"- **{label}**：{val}")

    # 核心矛盾
    contras = insights.get("core_contradictions", [])
    if contras:
        lines.append("\n### 核心矛盾")
        for c in contras:
            lines.append(f"- {c}")

    # 模块优先级调整
    boost_modules = sorted(
        [(m, d) for m, d in module_impact.items() if d.get("priority_boost", 1.0) > 1.1],
        key=lambda x: x[1].get("priority_boost", 1.0),
        reverse=True,
    )
    if boost_modules:
        lines.append("\n### 模块优先级调整")
        lines.append("根据会诊答案，以下模块权重上调：")
        for m, d in boost_modules:
            angle = d.get("angle", "")
            boost = d.get("priority_boost", 1.0)
            angle_suffix = f" — {angle}" if angle else ""
            lines.append(f"- **{m}** ×{boost:.1f}{angle_suffix}")

    # 叙事注入点
    lines.append("\n### 叙事注入点")
    for inj in injections:
        lines.append(f"{inj}")

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════
#  便捷函数：关键问题快速索引
# ═══════════════════════════════════════════════════════════════

def get_core_questions() -> List[Dict[str, Any]]:
    """返回标记为core的问题（始终必问的11道核心诊断题）"""
    templates = _load_question_templates()
    return [q for q in templates if q.get("core")]


def get_questions_by_layer(layer: int) -> List[Dict[str, Any]]:
    """返回指定层级的所有问题"""
    templates = _load_question_templates()
    return [q for q in templates if q.get("layer") == layer]


def get_questions_by_module(module: str) -> List[Dict[str, Any]]:
    """返回影响指定分析模块的所有问题"""
    templates = _load_question_templates()
    return [q for q in templates if module in (q.get("affects") or [])]


def get_question_by_id(qid: str) -> Optional[Dict[str, Any]]:
    """根据ID返回单个问题定义"""
    templates = _load_question_templates()
    for q in templates:
        if q.get("id") == qid:
            return q
    return None


# ═══════════════════════════════════════════════════════════════
#  Web集成：生成前端JS所需的问题数据和选项
# ═══════════════════════════════════════════════════════════════

def consultation_for_web(
    facts: Dict[str, Any],
    hits: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """生成供 Web 前端 (app.js) 使用的会诊数据。

    Returns:
        {
            "questions": [...],    # 可直接序列化为JSON的问题数组
            "signals": {...},      # 信号摘要
            "layer_summary": {...}, # 每层问题数
            "context": {...}       # 上下文数据
        }
    """
    questions = generate_consultation(facts, hits)
    signals = detect_signals(facts, hits or [])

    # 精简问题数据用于前端
    web_questions = []
    for q in questions:
        web_questions.append({
            "id": q["id"],
            "layer": q["layer"],
            "layer_name": q.get("layer_name", ""),
            "question": q["question"],
            "options": q.get("options", []),
            "affects": q.get("affects", []),
            "order": q.get("dynamic_order", 0),
            "is_core": q.get("core", False),
        })

    layer_summary = {}
    for layer in range(1, 6):
        layer_qs = [q for q in questions if q.get("layer") == layer]
        layer_summary[str(layer)] = {
            "name": {1: "止血层", 2: "诊断层", 3: "决策层", 4: "战略层", 5: "验证层"}.get(layer, ""),
            "count": len(layer_qs),
            "ids": [q["id"] for q in layer_qs],
        }

    return {
        "questions": web_questions,
        "signals": {
            "has_ext_dependency": signals.get("ext_dependency", False),
            "has_negative_margin": signals.get("negative_margin", False),
            "has_teacher_dependency": signals.get("teacher_dependency", False),
            "has_incubation_loss": signals.get("incubation_loss", False),
            "has_retention_dropoff": signals.get("retention_dropoff", False),
            "has_revenue_concentration": signals.get("revenue_concentration", False),
            "priority_modules": signals.get("prioritized_modules", []),
        },
        "layer_summary": layer_summary,
        "context": _extract_context(facts, hits or []),
    }
