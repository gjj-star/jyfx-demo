# -*- coding: utf-8 -*-
"""规则引擎 v2：确定性扫描 + 生命周期判定 + 双轨五维评分  80+规则

两种模式：
- S-D-R 模式（默认）：scan_rules 包装器调用 agent/sdr_evaluator 的 LLM 驱动评估
  （scan_rules(facts, target, consultation_answers, progress_cb)），命中即返回，
  每条命中附 tier/d_node/d_label/rule_chain 元数据。
- LEGACY 回退模式：sdr_evaluator 缺失或评估失败/无命中时，回退到
  scan_rules_legacy 的旧硬编码规则（本文件下半部分，80+条确定性规则）。
"""
from __future__ import annotations
from typing import Any, Dict, List, Optional
from agent.config import get_config

_cfg = get_config()
RC = _cfg.rules  # shorthand for rule thresholds


def ratio(a, b):
    return round(a / max(b, 0.01) * 100, 1)


def signal(level: str) -> str:
    return {"red": "🔴", "orange": "🟠", "yellow": "🟡", "green": "🟢", "gray": "⚪"}.get(level, "⚪")


# ═══════════════════════════════════════════════
#  生命周期判定
# ═══════════════════════════════════════════════
def lifecycle(series: List[Dict]) -> str:
    """基于近6月趋势自动分类：孵化期/成长期/成熟期/恶化中/衰退期"""
    rl = _cfg.rules
    if not series or len(series) < rl.lifecycle_min_months:
        return "孵化期"
    recent = series[-6:] if len(series) >= 6 else series
    revs = [x.get("rev", 0) for x in recent]
    nps = [x.get("np", 0) for x in recent]
    avg_rev = sum(revs) / max(len(revs), 1)
    if avg_rev < 10:
        return "孵化期"
    # 趋势判断
    if len(recent) >= rl.lifecycle_min_months:
        first3 = sum(revs[:3]) / 3
        last3 = sum(revs[-3:]) / 3
        chg = (last3 - first3) / max(first3, 0.01) * 100 if first3 > 0 else 0
        if chg > rl.lifecycle_growth_threshold and all(n >= 0 for n in nps[-3:]):
            return "成长期"
        if chg < rl.lifecycle_decline_threshold and sum(1 for n in nps if n < 0) >= len(nps) // 2:
            return "衰退期"
        if chg < -10:
            return "恶化中"
    if all(n >= 0 for n in nps[-3:]) and avg_rev > rl.lifecycle_mature_rev:
        return "成熟期"
    return "孵化期"


def lifecycle_action(stage: str, cat_name: str) -> str:
    actions = {
        "孵化期": f"{cat_name} 处于孵化期，核心指标是信号验证（非利润），设12月止损线",
        "成长期": f"{cat_name} 处于成长期，核心指标是增速和获客效率，设ROI底线和放量条件",
        "成熟期": f"{cat_name} 处于成熟期，核心指标是利润贡献和防御，守住复购率和获客成本",
        "恶化中": f"{cat_name} 恶化中，立即诊断根因（季节性/结构性/竞争），限时整改",
        "衰退期": f"{cat_name} 处于衰退期，启动收缩或转型，不做蛮力拯救",
    }
    return actions.get(stage, "")


# ═══════════════════════════════════════════════
#  双轨五维评分模型
# ═══════════════════════════════════════════════
def _score_acq(c: Dict, max_np: float) -> Dict[str, Any]:
    """获客型五维评分：获客可行度30% + 产品力20% + 留存力25% + 规模动量15% + 利润贡献10%"""
    w = _cfg.rules.score_acq_weights
    acq_s = max(0, min(100, 50 + c.get("acq_margin", 0) * 2))
    prod_s = max(0, min(100, c.get("gp_r", 0) * 2))
    ret_s = max(0, min(100, c.get("r1", 0) * 2))
    mom_s = max(0, min(100, 50 + c.get("rev_mom", 0)))
    pc_s = max(0, min(100, 25 + c.get("np", 0) / max(max_np, 1) * 50))
    total = acq_s * w.acquisition + prod_s * w.product + ret_s * w.retention + mom_s * w.momentum + pc_s * w.profit
    return {
        "acq": round(acq_s, 1), "prod": round(prod_s, 1), "ret": round(ret_s, 1),
        "mom": round(mom_s, 1), "pc": round(pc_s, 1), "total": round(total, 1),
        "weights": "获客30%+产品20%+留存25%+规模15%+利润10%",
        "rating": "A" if total >= 75 else ("B" if total >= 55 else ("C" if total >= 35 else "D")),
        "label": "健康金牛" if total >= 75 else ("供给稳定" if total >= 55 else ("结构脆弱" if total >= 35 else "攻坚"))
    }


def _score_deep(c: Dict, acq_cats: List[Dict]) -> Dict[str, Any]:
    """深耕型五维评分：渗透力25% + 留存力25% + 价值拉升力20% + 规模动量15% + 反哺力15%"""
    w = _cfg.rules.score_deep_weights
    pen_s = max(0, min(100, c.get("int_r", 0) * 1.5))
    ret_s = max(0, min(100, c.get("r1", 0) * 2))
    val_s = max(0, min(100, c.get("rate", 0) * 3))
    mom_s = max(0, min(100, 50 + c.get("rev_mom", 0)))
    # 反哺力：对其他品类导流贡献（近似——横复数据中间接估算）
    fb_s = max(0, min(100, 30 if c.get("rate", 0) > 15 else 10))
    total = pen_s * w.penetration + ret_s * w.retention + val_s * w.value + mom_s * w.momentum + fb_s * w.feedback
    return {
        "pen": round(pen_s, 1), "ret": round(ret_s, 1), "val": round(val_s, 1),
        "mom": round(mom_s, 1), "fb": round(fb_s, 1), "total": round(total, 1),
        "weights": "渗透25%+留存25%+拉升20%+规模15%+反哺15%",
        "rating": "A" if total >= 75 else ("B" if total >= 55 else ("C" if total >= 35 else "D")),
        "label": "高密利润" if total >= 75 else ("稳健深耕" if total >= 55 else ("有待放量" if total >= 35 else "需要供血"))
    }


# ═══════════════════════════════════════════════
#  规则引擎主函数
# ═══════════════════════════════════════════════
def scan_rules_legacy(facts: Dict[str, Any], target: float = 15.0) -> List[Dict[str, Any]]:
    rl = _cfg.rules
    hits: List[Dict[str, Any]] = []
    bu = facts["bu"]
    cats = facts["cats"]
    acq = facts.get("acq_cats", [])
    deep = facts.get("deep_cats", [])
    water = facts.get("water_tower")
    top3 = facts.get("top3_profit_share", 0)
    incubate = facts.get("incubate", [])
    cross = facts.get("cross", {})
    half = facts.get("half", {})
    trend = facts.get("trend", [])
    H1 = facts.get("H1", [])
    H2 = facts.get("H2", [])
    H3 = facts.get("H3", [])

    def add(module, rid, title, level, evidence, action, metric=None):
        hits.append({
            "module": module,
            "id": rid,
            "title": title,
            "level": level,
            "icon": signal(level),
            "evidence": evidence,
            "action": action,
            "metric": metric or {},
        })

    # ═══════════════════ S1 产品结构 ~40条 ═══════════════════
    # R1 尾部品类
    tail = [c for c in cats if c.get("rev_share", 0) < rl.revenue_share_tail and c["np"] < 0]
    if tail:
        add("S1", "R1", "尾部品类", "red",
            f"{len(tail)}个品类营收<5%且净利为负：" + "、".join(c["n"] for c in tail[:5]),
            "优先做减法：关停/整改/并入其他品类",
            {"count": len(tail)})

    # R2 利润集中度
    if top3 >= rl.profit_concentration_red:
        add("S1", "R2", "利润集中度过高", "red",
            f"前3正利润品类合计占正利润 {top3}%（>80%生存级风险）",
            "识别利润奶牛依赖，加速第二曲线", {"top3": top3})
    elif top3 >= rl.profit_concentration_yellow:
        add("S1", "R2", "利润集中度偏高", "yellow",
            f"前3正利润品类合计占正利润 {top3}%",
            "适度分散，培育第二利润支柱", {"top3": top3})
    else:
        add("S1", "R2", "利润集中度健康", "green",
            f"前3正利润占比 {top3}%",
            "保持，警惕集中度快速上升", {"top3": top3})

    # R3 供水塔识别
    if water:
        level = "red" if water.get("rev_mom", 0) < -20 else ("yellow" if water.get("rev_mom", 0) < -5 else "green")
        add("S1", "R3", "供水塔识别", level,
            f"{water['n']} 为获客型中最大正利润品类：营收{water['rev']:.0f}万 净利{water['np']:.0f}万 环比营收{water.get('rev_mom',0):.0f}% 近5月累计净利{water.get('cum_np5',0):.0f}万",
            "验证异常是季节性还是结构性；守住获客成本与一阶复购",
            {"name": water["n"], "rev": water["rev"], "np": water["np"], "cum_np5": water.get("cum_np5", 0)})

    # R4 供水塔环比大幅下降（季节性vs结构性区分）
    if water and water.get("rev_mom", 0) < -20:
        add("S1", "R4", "供水塔大幅下滑——判断季节性vs结构性", "red",
            f"{water['n']} 营收环比{water.get('rev_mom',0):.0f}%。若去年同期也类似幅度，则为季节性；若去年同期无此规律，则为结构性恶化",
            "两周内拉去年同期数据+历史月度对比，完成判断",
            {"rev_mom": water.get("rev_mom", 0)})

    # R5 品类数量过多
    if len(cats) > rl.category_count_warning:
        add("S1", "R5", "品类数量过多，管理注意力分散", "yellow",
            f"共{len(cats)}个品类，其中{len(tail)}个亏损品类。品类池越大，决策者注意力越分散",
            "合并相似品类，把品类当作战单元而非SKU",
            {"total": len(cats)})

    # R6 获客型营收占比过高
    if acq and cats:
        acq_rev = sum(c["rev"] for c in acq)
        total_rev = sum(c["rev"] for c in cats)
        acq_share = ratio(acq_rev, total_rev)
        if acq_share > rl.acquisition_share_warning:
            add("S1", "R6", "获客型营收占比过高，外部依赖深", "yellow",
                f"获客型营收占比 {acq_share}%，生态脆弱——外部获客环境一变，收入塌方",
                "加速深耕型放量和横复产品化，降低单点依赖",
                {"acq_share": acq_share})

    # R7 增速>30%但毛利为负
    for c in cats:
        if c.get("rev_share", 0) < 0.5:
            continue
        if c.get("rev_mom", 0) > rl.growth_gp_warning and c.get("gp_r", 0) < 0:
            add("S1", "R7", f"{c['n']} 增速>30%但毛利为负", "red",
                f"环比+{c['rev_mom']:.0f}% 但毛利率{c['gp_r']:.1f}%，越做越亏",
                "立即停止蛮力增长，先查供给端成本结构",
                {"cat": c["n"], "rev_mom": c["rev_mom"], "gp_r": c["gp_r"]})

    # R8 连续衰退预警（修复：需要连续3月环比下降且绝对值下降）
    for c in cats:
        series = c.get("series") or []
        if len(series) < 4:
            continue
        recent4 = series[-4:]
        revs = [x.get("rev", 0) for x in recent4]
        # 连续3个月环比下降 且 绝对值下降>15%
        declines = 0
        for i in range(2, len(revs)):
            if revs[i] < revs[i-1] * 0.95:
                declines += 1
            else:
                declines = 0
        if declines >= 2 and revs[-1] < revs[0] * 0.85:
            stage = lifecycle(series)
            add("S1", "R8", f"{c['n']} 连续衰退", "red" if stage == "衰退期" else "orange",
                f"近4月：{revs[0]:.0f}→{revs[1]:.0f}→{revs[2]:.0f}→{revs[3]:.0f}，连续{declines}月环比下降>5%，累计降幅{(1-revs[-1]/max(revs[0],1))*100:.0f}%。生命周期：{stage}",
                "启动衰退诊断：是品类生命周期结束，还是运营动作失误",
                {"cat": c["n"], "stage": stage, "decline_pct": round((1 - revs[-1] / max(revs[0], 1)) * 100, 1)})

    # R9 获客边际利润
    for c in cats:
        if c.get("rev_share", 0) < 0.5:
            continue
        if c["acq_margin"] < rl.margin_red:
            add("S1", "R9", f"{c['n']} 获客边际严重为负", "red",
                f"毛利率{c['gp_r']:.1f}% - 外获客率{c['ext_r']:.1f}% = {c['acq_margin']:.1f}pp。{c.get('margin_diag','')}",
                "先查毛利率根因——获客优化救不了毛利缺失",
                {"cat": c["n"], "acq_margin": c["acq_margin"]})
        elif c["acq_margin"] < rl.margin_orange:
            add("S1", "R9", f"{c['n']} 获客边际利润临界", "orange",
                f"获客边际 {c['acq_margin']:.1f}pp。{c.get('margin_diag','')}",
                "双变量改善：毛利+获客",
                {"cat": c["n"], "acq_margin": c["acq_margin"]})

    # R10 毛利率<同品类标准×60%
    if cats:
        avg_gp = sum(c["gp_r"] for c in cats if c["gp_r"] > 0) / max(sum(1 for c in cats if c["gp_r"] > 0), 1)
        for c in cats:
            if c.get("gp_r", 0) > 0 and c["gp_r"] < avg_gp * 0.6 and c.get("rev_share", 0) >= 1:
                add("S1", "R10", f"{c['n']} 毛利率严重低于均线", "orange",
                    f"毛利率{c['gp_r']:.1f}% vs 品类均线{avg_gp:.1f}%，低{ratio(avg_gp-c['gp_r'],avg_gp):.0f}%",
                    "触发产品力审查：是定价偏低/老师成本高/交付成本高",
                    {"cat": c["n"], "gp_r": c["gp_r"], "avg_gp": round(avg_gp, 1)})

    # R11 产品力骤降
    for c in cats:
        series = c.get("series") or []
        if len(series) < rl.lifecycle_min_months:
            continue
        recent_gp = [(s.get("gp_r", 0) or 0) for s in series[-6:]]
        if len(recent_gp) >= 4 and max(recent_gp) - min(recent_gp) > 15:
            add("S1", "R11", f"{c['n']} 毛利率波动过大", "yellow",
                f"近6月毛利率范围 {min(recent_gp):.1f}%~{max(recent_gp):.1f}%，波动{max(recent_gp)-min(recent_gp):.0f}pp",
                "查供给端异常：老师更替/内容重构/促销折扣",
                {"cat": c["n"], "gp_range": round(max(recent_gp) - min(recent_gp), 1)})

    # R12 获客型与深耕型比例失衡
    if acq and deep:
        acq_rev = sum(c["rev"] for c in acq)
        deep_rev = sum(c["rev"] for c in deep)
        bal = ratio(deep_rev, acq_rev + deep_rev)
        if bal < rl.deep_share_warning and acq_rev > 0:
            add("S1", "R12", "深耕型占比过低，利润结构脆弱", "yellow",
                f"深耕型营收仅占比 {bal}%，整个事业部利润绑在获客型上",
                "至少将深耕型营收占比提升到30%+",
                {"deep_share": bal})

    # R13 利润密度异常
    if deep and acq:
        dens_d = sum(c["np"] for c in deep) / max(sum(c["rev"] for c in deep), 1) * 100
        dens_a = sum(c["np"] for c in acq) / max(sum(c["rev"] for c in acq), 1) * 100
        if dens_d < dens_a:
            add("S1", "R13", "深耕型利润密度反低于获客型——不该如此", "orange",
                f"深耕型利润密度 {dens_d:.1f}% vs 获客型 {dens_a:.1f}%。深耕型本该利润密度更高",
                "深耕型如果赚不了钱，问题在定价或成本结构，不在获客",
                {"deep_density": round(dens_d, 1), "acq_density": round(dens_a, 1)})

    # R14 H3品类净利持续为负
    h3_bads = [c for c in H3 if c["np"] < 0 and c.get("rev_share", 0) >= 1]
    if len(h3_bads) >= 3:
        add("S1", "R14", "H3亏损品类过多", "red",
            f"{len(h3_bads)}个H3品类月月亏损：" + "、".join(c["n"] for c in h3_bads[:5]),
            "设孵化/创新品类的亏损上限和退出机制",
            {"count": len(h3_bads)})

    # R15 缺少百万级品类
    bigs = [c for c in cats if c["rev"] >= 100]
    if len(bigs) < 3 and len(cats) >= 5:
        add("S1", "R15", "缺少足够的百万级品类", "yellow",
            f"月营收≥100万的仅{len(bigs)}个品类。品类池深度不足",
            "集中资源打透2-3个品类，而非撒胡椒面",
            {"big_count": len(bigs)})

    # R16 产品结构"两头大中间小"——获客型多、深耕型少但寄生于获客型
    if len(acq) >= 5 and len(deep) <= 2:
        add("S1", "R16", "产品结构漏斗形态——拉新多、深耕少", "orange",
            f"获客型{len(acq)}个 vs 深耕型{len(deep)}个。大量用户拉进来没有升级路径",
            "产品map上补深耕型产品，让用户有'下一站'",
            {})

    # 生命周期判定
    for c in cats[:15]:
        series = c.get("series") or []
        stage = lifecycle(series)
        if stage in ("衰退期", "恶化中"):
            add("S1", f"LIFE_{c['n'][:10]}", f"{c['n']} 处于{stage}", "red" if stage == "衰退期" else "orange",
                f"生命周期判定：{stage}。{lifecycle_action(stage, c['n'])}",
                "按阶段匹配经营动作——不同阶段不同指标",
                {"cat": c["n"], "stage": stage})
        elif stage == "成长期":
            add("S1", f"LIFE_{c['n'][:10]}", f"{c['n']} 处于{stage}", "green",
                f"生命周期判定：{stage}。增速健康，设ROI底线",
                "放量窗口期，设回撤线后加大投入",
                {"cat": c["n"], "stage": stage})

    # ═══════════════════ 孵化项目 ═══════════════════
    for inc in incubate:
        score = 0
        reasons = []
        if inc["months"] >= rl.incubation_months_threshold:
            score += 1
            reasons.append("满12个月")
        if inc["cum"] < rl.incubation_loss_threshold:
            score += 1
            reasons.append(f"累计亏损{inc['cum']:.0f}万>200万")
        if inc["monthly"] < 0:
            score += 1
            reasons.append(f"月均{inc['monthly']:.1f}万为负")
        if score >= 3:
            level, title = "red", "强制关停候选"
        elif score == 2:
            level, title = "orange", "建议关停/整改"
        elif score == 1:
            level, title = "yellow", "建议整改"
        else:
            continue
        add("S1", "INCUBATE", f"孵化品 {inc['n']} · {title}", level,
            f"时长{inc['dur']} 累计{inc['cum']:.0f}万 月均{inc['monthly']:.1f}万；命中：{'、'.join(reasons)}",
            "按产品委员会6条规则复核后决策", inc)

    # 孵化成功率
    if incubate:
        succ = [i for i in incubate if i["cum"] > 0]
        fail = [i for i in incubate if i["cum"] < rl.incubation_loss_threshold]
        if len(succ) <= 1 and len(incubate) >= 3:
            add("S1", "INCUB2", "孵化成功率极低", "red",
                f"{len(incubate)}个孵化项目中仅{len(succ)}个正向（{ratio(len(succ),len(incubate))}%），{len(fail)}个累亏超200万",
                "重审选品逻辑：不是多试，是精选后饱和投入",
                {"success_rate": ratio(len(succ), len(incubate))})

    # ═══════════════════ S2 客户/用户结构 ~15条 ═══════════════════
    # R_FUNNEL 一阶→二阶复购
    for c in cats:
        if c.get("r1") and 0 < c["r1"] < rl.r1_lethal and c["rev"] > 100:
            add("S2", "R20", f"{c['n']} 一阶→二阶复购<30%（命门级）", "red",
                f"一阶复购率 {c['r1']:.1f}%。用户体验完一阶就离开了",
                "定位为一阶结束运营问题；设计唤回与二阶转化钩子",
                {"r1": c["r1"]})
        elif c.get("r1") and 0 < c["r1"] < rl.r1_warning and c["rev"] > 100:
            add("S2", "R21", f"{c['n']} 一阶复购偏低（<40%）", "orange",
                f"一阶复购率 {c['r1']:.1f}%",
                "优化一阶交付体验+二阶钩子设计",
                {"r1": c["r1"]})
        if c.get("r2") and c["r2"] > rl.r2_healthy:
            add("S2", "R22", f"{c['n']} 二阶后留存健康", "green",
                f"二阶复购率 {c['r2']:.1f}%——过了二阶的用户粘住了",
                "把一阶运营动作对齐二阶成功要素，提升一阶→二阶转化",
                {"r2": c["r2"]})

    # 横复资产
    if cross.get("total"):
        rate = round(cross["converted"] / max(cross["total"], 1) * 100, 1)
        total_level = "green" if cross["total"] > 50000 else ("yellow" if cross["total"] > 10000 else "gray")
        add("S2", "R23", "横向复购资产规模", total_level,
            f"横向记录 {cross['total']} 条，销转 {cross['converted']}（{rate}%）。横复=单品→生态的唯一晋升入口",
            "把横复从自然发生升级为被设计的用户旅程",
            {"total": cross["total"], "converted": cross["converted"], "rate": rate})
        # 横复转化率低
        if rate < 5 and cross["total"] > 1000:
            add("S2", "R24", "横复转化率极低", "orange",
                f"横复销转率仅 {rate}%，{cross['total']}次流转中大部分未转化",
                "优化横复试探体验：降低首次跨品类门槛",
                {"rate": rate})
    else:
        add("S2", "R23", "横向数据缺失", "gray",
            "横向表未聚合或为空——品类间流转是用户升级的命脉数据",
            "补全横向数据后激活完整S2诊断", {})

    # 用户双轨
    if acq and deep:
        add("S2", "R25", "用户双轨：单品用户→生态用户路径存在", "green" if cross.get("total", 0) > 1000 else "yellow",
            f"获客型{len(acq)}个品类负责拉新，深耕型{len(deep)}个品类承接升级。横复{'{:,}'.format(cross.get('total',0))}次记录",
            "设计用户从获客品→深耕品的推荐路径，而非靠用户自探索",
            {"acq_n": len(acq), "deep_n": len(deep)})

    # 沉默用户风险（基于一阶复购率推断）
    low_r1 = [c for c in cats if c.get("r1") and c["r1"] < rl.r1_lethal and c["rev"] > 50]
    if len(low_r1) >= 2:
        add("S2", "R26", "多个品类一阶流失严重，沉默用户池积累", "orange",
            f"{len(low_r1)}个品类一阶复购<30%：" + "、".join(c["n"] for c in low_r1[:4]),
            "做一次全量沉默用户分析：唤回率即使5%也是巨大增量",
            {"count": len(low_r1)})

    # 复购占比变化趋势
    for c in cats[:8]:
        series = c.get("series") or []
        if len(series) >= 4:
            early_r1 = c.get("r1_avg3", 0) or 0
            if early_r1 > 0 and c.get("r1", 0) < early_r1 * 0.7:
                add("S2", "R27", f"{c['n']} 一阶复购率趋势下降", "orange",
                    f"一阶复购 {c['r1']:.1f}% vs 近3月均{early_r1:.1f}%，下降{ratio(early_r1-c['r1'],early_r1):.0f}%",
                    "查一阶交付内容/服务质量是否退化",
                    {"cat": c["n"], "r1": c["r1"]})

    # LTV/CAC盲区声明
    add("S2", "R28", "LTV/CAC精确数据缺失", "gray",
        "当前无客户ID级数据，LTV/CAC/沉默用户精确画像降级为品类级近似——这是S2致命盲区",
        "长期：打通订单系统→客户ID→行为数据链路", {})

    # ═══════════════════ S3 渠道结构 ~12条 ═══════════════════
    # 外部获客依赖
    if bu["ext_r"] > rl.ext_dependency_red:
        add("S3", "R30", "外部获客严重依赖", "red",
            f"外部获客成本率 {bu['ext_r']:.1f}%（成本{bu['ext']:.0f}/营收{bu['rev']:.0f}）。超过一半收入绑在外部投放上",
            "结构极不健康——必须开拓内部/横复/转介绍",
            {"ext_r": bu["ext_r"]})
    elif bu["ext_r"] > rl.ext_dependency_orange:
        add("S3", "R30", "外部获客依赖偏高", "orange",
            f"外部获客成本率 {bu['ext_r']:.1f}%（成本{bu['ext']:.0f}/营收{bu['rev']:.0f}）",
            "体验营模式下首单ROI<1不直接标红；关注进水口萎缩速度 vs 转化改善",
            {"ext_r": bu["ext_r"]})

    # 进水口萎缩
    if len(trend) >= 12:
        early = sum(t["ext"] for t in trend[:6]) / 6
        late = sum(t["ext"] for t in trend[-6:]) / 6
        if early > 0 and late < early * rl.intake_warning_red:
            add("S3", "R31", "外部进水口萎缩", "red",
                f"前6月均外获客成本 {early:.0f} → 近6月 {late:.0f}（{(late/early-1)*100:.0f}%）",
                "转化优化追不上池子干涸时，必须开拓内部/横复/转介绍",
                {"early": early, "late": late, "drop_pct": round((1 - late / max(early, 1)) * 100, 1)})
        elif early > 0 and late < early * rl.intake_warning_yellow:
            add("S3", "R31", "外部进水口在收窄", "yellow",
                f"前6月均外获客成本 {early:.0f} → 近6月 {late:.0f}（{(late/early-1)*100:.0f}%）",
                "监控但暂不报警——若转化在改善，ROI可能持平",
                {"drop_pct": round((1 - late / max(early, 1)) * 100, 1)})

    # 内部渠道占比
    if bu.get("int_acq", 0) > 0:
        int_share = ratio(bu["int_acq"], bu["rev"])
        if int_share < rl.int_share_warning:
            add("S3", "R32", "内部渠道几乎为零", "orange",
                f"内部获客成本仅占收入 {int_share}%——品类间导流靠人情不靠制度",
                "设立内部计价+共享KPI，把内部渠道从意愿变成制度",
                {"int_share": int_share})

    # 转介绍缺失
    if bu["referral"] < bu["rev"] * (rl.referral_share_warning / 100):
        add("S3", "R33", "转介绍渠道几乎为零", "yellow",
            f"转介绍佣金仅 {bu['referral']:.1f}万（占收入{ratio(bu['referral'],bu['rev']):.1f}%）",
            "老用户转介绍是成本最低的获客渠道——设计激励机制",
            {"referral_share": ratio(bu["referral"], bu["rev"])})

    # 三条增长路径边际成本对比
    ext_mc = bu["ext_r"]
    cross_mc = 2.0  # 横复边际成本约2%
    ref_mc = ratio(bu["referral"], bu["rev"])
    mc_gap = round(ext_mc / max(cross_mc, 0.01), 1) if ext_mc > 0 else 0
    add("S3", "R34", "三条增长路径边际成本差", "green" if mc_gap < rl.gap_green else ("yellow" if mc_gap < rl.gap_yellow else "orange"),
        f"外部获客 {ext_mc:.1f}% vs 横复~2% vs 转介绍 {ref_mc:.1f}%。横复成本仅为外部获客的 1/{mc_gap:.0f}",
        "增长预算排序：横复>转介绍>内部获客>外部获客",
        {"ext_mc": ext_mc, "cross_mc": cross_mc, "ref_mc": ref_mc, "gap": mc_gap})

    # 内部获客能力vs外部获客效率
    acq_int_high = [c for c in cats if c.get("int_r", 0) > rl.int_share_green and c.get("acq_margin", 0) > 0]
    acq_ext_low = [c for c in cats if c.get("ext_r", 0) > 40 and c.get("acq_margin", 0) < 0]
    if acq_int_high and acq_ext_low:
        add("S3", "R35", "品类间KPI机制阻碍内部渠道", "red",
            f"内部获客>10%且盈利的品类有{len(acq_int_high)}个；高外投负边际品类有{len(acq_ext_low)}个。组织问题导致渠道问题",
            "品类联邦制下，没有品类愿意为其他品类获客——需制度破解",
            {})

    # 体验营进水口质量
    if len(trend) >= 3:
        recent_ty = [t["ty"] for t in trend[-3:]]
        ty_trend = sum(recent_ty) / 3 if recent_ty else 0
        early_ty = sum(t["ty"] for t in trend[-6:-3]) / 3 if len(trend) >= 6 else ty_trend
        if ty_trend > 0 and early_ty > 0 and ty_trend < early_ty * 0.7:
            add("S3", "R36", "体验营进水口在萎缩", "orange",
                f"近3月均体验营 {ty_trend:.0f} vs 前3月均 {early_ty:.0f}，下降{(1-ty_trend/max(early_ty,1))*100:.0f}%",
                "体验营是获客漏斗最前端的池子——进水口枯，后面都受影响",
                {"drop": round((1 - ty_trend / max(early_ty, 1)) * 100, 1)})

    # ═══════════════════ S4 市场格局 ~6条 ═══════════════════
    add("S4", "R40", "竞争在预算池，不在品类池", "yellow",
        "头号敌人判定：同一竞价池+同一关键词+同一人群。对在线教育而言，更可能是三平台信息流KOL而非传统教培品牌",
        "每月拉竞品投放关键词变化，判断进攻/防守方向", {})

    # 护城河评估
    add("S4", "R41", "护城河薄弱——品牌/产品IP/客户关系三层皆弱", "red",
        "品牌：用户搜老师名多于平台名；产品IP绑在老师身上；客户关系缺少锁定机制",
        "P0动作往往不需新预算：内部计价+共享KPI+班主任产品化+客户数据打通", {})

    # TAM估算缺失
    add("S4", "R42", "TAM/市占/竞品投放数据多为盲区", "gray",
        "当前4表无外部市占/竞品投放字段。需要至少补充：目标人群规模、主要竞品投放预算、平台竞价关键词变化",
        "列入下一阶段数据采集计划", {})

    # 品类定位：矛与盾
    if acq:
        add("S4", "R43", f"品类定位矩阵：{len(acq)}矛（攻击）+ {len(deep)}盾（防守）", "green",
            f"获客型{len(acq)}个品类承担进攻职责，深耕型{len(deep)}个品类承担防守/利润职责",
            "矛（获客型）考核新客数+获客成本；盾（深耕型）考核留存+横复转化",
            {"矛": len(acq), "盾": len(deep)})

    # 品牌/平台识别度
    add("S4", "R44", "品牌=老师名：用户不认识平台只认识老师", "orange",
        "用户搜索行为反映品牌薄弱——老师一走，用户也走",
        "逐步建立平台品牌：精选频道/平台级内容/通卡，让用户先认平台再认老师", {})

    # ═══════════════════ S5 收入/利润 ~12条 ═══════════════════
    # 半年度对比
    h1 = half.get("h26h1", {})
    h0 = half.get("h24h2", {}) or half.get("h25h1", {})
    if h0.get("avg_rev") and h1.get("avg_rev"):
        chg = ratio(h1["avg_rev"] - h0["avg_rev"], h0["avg_rev"])
        rate_chg = round(h1.get("rate", 0) - h0.get("rate", 0), 1)
        if chg < -15 and abs(rate_chg) < 5:
            add("S5", "R50", "利润结构健康，增长路径堵塞（'赚着缩'）", "red",
                f"月均收入 {h0['avg_rev']:.0f}→{h1['avg_rev']:.0f}（{chg:.0f}%），净利率 {h0.get('rate',0):.1f}%→{h1.get('rate',0):.1f}% 基本持平。团队会做减法，尚未证明加法",
                "核心任务：找到新增长路径。不是砍成本，是打开收入",
                {"rev_chg": chg, "rate_chg": rate_chg})
        elif chg < -10:
            add("S5", "R50", "收入下行", "orange",
                f"半年度月均收入变化 {chg:.0f}%，净利率变化{rate_chg:+.1f}pp",
                "拆分品类/渠道贡献，定位萎缩来源",
                {"rev_chg": chg, "rate_chg": rate_chg})

    # 目标净利率缺口
    if bu["rate"] < target - rl.rate_gap_red:
        add("S5", "R51", "净利率显著低于目标", "red",
            f"当前净利率 {bu['rate']:.1f}% vs 目标 {target:.0f}%（差{bu['rate']-target:.1f}pp）",
            "按品类拆解缺口：获客/毛利/费用——哪个是主因",
            {"rate": bu["rate"], "target": target})
    elif bu["rate"] < target:
        add("S5", "R51", "净利率略低于目标", "yellow",
            f"当前净利率 {bu['rate']:.1f}% vs 目标 {target:.0f}%",
            "在目标线附近，保持关注",
            {"rate": bu["rate"], "target": target})

    # 未完课风险
    if bu["deferred"] > bu["rev"] * rl.deferred_warning:
        add("S5", "R52", "未完课隐藏风险——预付费现金流幻觉", "red",
            f"未完课 {bu['deferred']:.0f}万，占当月收入 {ratio(bu['deferred'], bu['rev']):.0f}%。扣未完课后净利 {bu.get('np_ex_def',0):.0f}万",
            "预付费模式下利润可能是纸面——关注交付完成率",
            {"deferred": bu["deferred"], "ratio": ratio(bu["deferred"], bu["rev"])})

    # 利润质量：复购占比过高但无锁客
    if bu["rep_share"] > rl.rep_share_warning:
        add("S5", "R53", "复购占比高但锁客机制弱", "yellow",
            f"复购占收入 {bu['rep_share']:.1f}%。高复购占比说明用户有需求，但若无锁客产品（如通卡），收入不稳定",
            "设计变美/运动通卡，从单课销售升级为关系锁定",
            {"rep_share": bu["rep_share"]})

    # 利润区迁移分析（近12月趋势）
    if len(trend) >= 12:
        early_np = sum(t.get("npf", 0) for t in trend[:6])
        late_np = sum(t.get("npf", 0) for t in trend[-6:])
        np_shift = late_np - early_np
        if np_shift > 0:
            add("S5", "R54", "利润在改善", "green",
                f"近6月净利润{late_np:.0f}万 vs 前6月{early_np:.0f}万，增加{np_shift:.0f}万",
                "保持趋势，确认利润增量来自哪些品类",
                {"shift": np_shift})
        elif np_shift < -500:
            add("S5", "R54", "利润在恶化", "orange",
                f"近6月净利润{late_np:.0f}万 vs 前6月{early_np:.0f}万，减少{abs(np_shift):.0f}万",
                "利润区在萎缩，定位消失的利润去了哪里",
                {"shift": np_shift})

    # 收入波动性
    if len(trend) >= 6:
        revs = [t["rev"] for t in trend[-6:]]
        avg_rev = sum(revs) / len(revs)
        if avg_rev > 0:
            volatility = max(abs(r/avg_rev - 1) for r in revs) * 100
            if volatility > rl.volatility_warning:
                add("S5", "R55", "月度收入波动过大", "yellow",
                    f"近6月收入波动幅度 {volatility:.0f}%，收入可预测性差",
                    "降低波动优先于追求增长——稳定后才好做预算",
                    {"volatility": round(volatility, 1)})

    # ═══════════════════ S6 成本费用 ~12条 ═══════════════════
    if bu["fix_r"] > rl.fix_cost_red:
        add("S6", "R60", "固定成本占比过高", "red",
            f"固定成本占收入 {bu['fix_r']:.1f}%",
            "刚性费用压舱，优先做结构降本", {"fix_r": bu["fix_r"]})
    else:
        add("S6", "R60", "固定成本结构安全", "green",
            f"固定成本仅占收入 {bu['fix_r']:.1f}%",
            "固定成本不是致命伤；真正问题在变动成本配置", {"fix_r": bu["fix_r"]})

    if bu["var_r"] > rl.var_cost_warning:
        add("S6", "R61", "变动成本占比偏高", "orange",
            f"变动成本占收入 {bu['var_r']:.1f}%——变动≠可自由裁：人工有刚性",
            "变动成本中人工占比高的品类需要专项降本", {"var_r": bu["var_r"]})

    # 盈亏平衡点
    if bu["gp_r"] > 0:
        bep = round(bu["fixed"] / (bu["gp_r"] / 100), 1)
        margin = round((bu["rev"] - bep) / max(bep, 1) * 100, 1)
        level = "green" if margin > rl.margin_safety_green else ("yellow" if margin > rl.margin_safety_yellow else "red")
        add("S6", "R62", "盈亏平衡点", level,
            f"固定成本{bu['fixed']:.0f} / 毛利率{bu['gp_r']:.1f}% ≈ 盈亏平衡营收 {bep:.0f}万/月；当前{bu['rev']:.0f}万（安全边际{margin}%）",
            "用三场景（守/稳/攻）推演BEP压力",
            {"bep": bep, "rev": bu["rev"], "margin": margin})

    # 预算错配
    rich = [c for c in cats if c.get("rate", 0) > 20 and c.get("ext_r", 0) < 20 and c["np"] > 0]
    poor = [c for c in cats if c.get("acq_margin", 0) < 0 and c.get("ext", 0) > 100]
    if rich and poor:
        add("S6", "R63", "预算错配——高利润（少投放） vs 负边际（高投放）", "red",
            f"高利润低获客：{'、'.join(c['n'] for c in rich[:3])}；高投放负边际：{'、'.join(c['n'] for c in poor[:3])}",
            "把预算从ROI差的外投品类挪向高利润深耕/健康获客品类",
            {})
    elif rich and not poor:
        add("S6", "R63", "预算配置合理", "green",
            f"{len(rich)}个高利润低获客品类没有明显被挤压",
            "保持预算纪律", {})

    # 毛利率与获客成本匹配度
    for c in cats[:10]:
        if c.get("gp_r", 0) > 0 and c.get("ext_r", 0) > c.get("gp_r", 0) * 0.8:
            add("S6", "R64", f"{c['n']} 外获客成本逼近毛利率", "red",
                f"毛利率{c['gp_r']:.1f}% vs 外获客率{c['ext_r']:.1f}%——获客吃掉毛利后几乎没有空间覆盖固定成本",
                "要么降获客成本，要么提毛利率——两者必须有一个改变",
                {"cat": c["n"]})

    # 人力成本效率
    if bu["lab_r"] > rl.lab_cost_warning:
        add("S6", "R65", "人力成本占收入偏高", "yellow",
            f"变动人工 {bu['labor']:.0f}万（占收入{bu['lab_r']:.1f}%）。在线教育人工占比一般20-30%",
            "按品类拆解人效：高营收品类人效是否也在下降",
            {"lab_r": bu["lab_r"]})

    # 横复边际成本对比
    add("S6", "R66", "横复边际成本~2% vs 外部获客~40%——20倍差距", "green",
        f"外部获客成本率{bu['ext_r']:.1f}%。横复是成本最低的增长路径",
        "资源优先级：横复产品化 > 内部导流 > 转介绍 > 外部获客", {})

    # ═══════════════════ S7 组织人才 ~8条 ═══════════════════
    add("S7", "R70", "品类联邦制：功与债", "yellow",
        "增长期联邦制有效——各自冲锋、独立核算；横复期联邦制变成系统障碍——KPI盒子把人锁在品类里",
        "设立内部计价 + 班主任横复KPI + 生态用户责任人", {})

    add("S7", "R71", "生态用户无人区", "orange",
        "沉默用户/横复用户不属于任何一个品类的P&L——23万级沉默用户若存在，无人负责唤回",
        "设用户资产负责人（不隶属任何品类），对生态用户LTV负责", {})

    add("S7", "R72", "品牌公共品无人买单", "yellow",
        "品牌建设是公共品——每个品类都想用但没人愿意单独付费",
        "平台级品牌预算单列，不摊到品类头上", {})

    add("S7", "R73", "班主任体系——唯一跨品类的组织资产", "green",
        "班主任是少有的平台级能力：跨品类触达、了解用户生命周期",
        "把班主任从品类支持角色升级为用户资产管理者", {})

    # 组织诊断：无人区
    add("S7", "R74", "品类间导流靠人情，缺制度保障", "orange",
        "品类KPI只看自己P&L——导流给别人是纯成本，没人有动力",
        "内部计价+横复共享KPI是组织从品类时代迈入平台时代的最小制度集", {})

    # ═══════════════════ S8 供应链 ~7条 ═══════════════════
    if water:
        add("S8", "R80", "老师单点依赖——品类名称≈老师名称", "red",
            f"供水塔 {water['n']} 与老师IP强绑定。老师走=供应链断=利润引擎停",
            "培养副老师/内容方法论沉淀/课程产品化，降低单点风险",
            {"water": water["n"]})

    # 内容复用
    add("S8", "R81", "内容模式为单品类产线——难支撑跨品类交付", "yellow",
        "每个品类的内容从零开始做，没有方法论/素材复用",
        "建立内容中台：标准化课程框架+可复用素材库", {})

    # 交付质量
    if bu.get("deferred", 0) > bu.get("rev", 0) * 0.15:
        add("S8", "R82", "未完课占比高——交付完成率存疑", "yellow",
            f"未完课 {bu['deferred']:.0f}万（占收入{ratio(bu['deferred'],bu['rev']):.0f}%）",
            "预付费+萎缩=交付可能更马虎——查完课率和退费率趋势",
            {"deferred_rate": ratio(bu["deferred"], bu["rev"])})

    # 老师供给
    add("S8", "R83", "老师供给：IP化 vs 产品化", "orange",
        "老师IP化=获客强但迁移弱；内容产品化=获客弱但可持续。两者需要并行",
        "课程方法论文档化+副老师培养计划+内容素材库建设", {})

    # 孵化效率
    inc_fail = [i for i in incubate if i["cum"] < 0]
    if len(inc_fail) >= 3:
        add("S8", "R84", "孵化选品重复踩坑", "yellow",
            f"{len(inc_fail)}个孵化品亏损。问题不在孵化能力，在选品逻辑——重复试错无学习",
            "做一次孵化复盘：成功品（如有）和失败品的选品差异是什么",
            {"fail_count": len(inc_fail)})

    # ═══════════════════ S9 资产资金 ~8条 ═══════════════════
    add("S9", "R90", "四层资产偏弱——S1-S8底层共因", "red",
        "品牌/产品IP/客户关系三层皆弱，班主任体系相对强。平台拥有的资产只有一层半",
        "四个P0动作往往不需要新增预算：内部计价、共享KPI、班主任产品化、客户数据打通", {})

    add("S9", "R91", "预付费现金流——纸面利润 vs 真实利润", "yellow",
        f"未完课 {bu['deferred']:.0f}万（是利润的{ratio(bu['deferred'],max(bu['npf'],1)):.0f}%）。预付费模式下利润可能是幻觉",
        "关注现金利润而非账面利润——扣未完课后利润才更接近真实",
        {"deferred": bu["deferred"], "npf": bu["npf"]})

    # 班主任资产
    add("S9", "R92", "班主任体系——唯一跨品类的组织资产识别", "green",
        "班主任同时触达多个品类用户，了解用户生命周期，是平台最被低估的资产",
        "班主任产品化：横复引导权+生态用户唤回权+客户数据录入权", {})

    # 横复网络资产
    if cross.get("total", 0) > 1000:
        add("S9", "R93", "横复网络是隐藏资产", "green",
            f"{cross['total']}条用户自发跨品类流转——证明需求存在但未被产品化",
            "把横复网络从自然现象升级为可运营资产",
            {"total": cross["total"]})

    # 利润留存/再投资
    if bu["rate"] > 15 and bu["npf"] > 100:
        add("S9", "R94", "有利润积累但再投资路径模糊", "yellow",
            f"月净利 {bu['npf']:.0f}万（净利率{bu['rate']:.1f}%）。利润该往哪投——品牌？内容中台？新品类？",
            "明确利润再投资的优先序：品牌>内容中台>班主任体系>新品类",
            {"npf": bu["npf"]})

    # ═══════════════════ S10 业务组合 ~7条 ═══════════════════
    h1p = sum(c["np"] for c in H1)
    h3l = abs(sum(c["np"] for c in H3 if c["np"] < 0))
    destroy = round(h3l / max(h1p, 1) * 100, 1) if h1p else 0
    add("S10", "R100", "H1/H2/H3组合", "orange" if destroy > rl.destroy_warning else "green",
        f"H1利润{h1p:.0f}万 / H3亏损{h3l:.0f}万，利润破坏率 {destroy}%",
        "守住H1供水塔 → 产品化横复接H2 → H3止损纪律",
        {"destroy": destroy, "h1": h1p, "h3": h3l})

    # H1占比过高+增速为负
    h1_rev = sum(c["rev"] for c in H1)
    total_rev_all = sum(c["rev"] for c in cats)
    h1_share = ratio(h1_rev, total_rev_all) if total_rev_all else 0
    if h1_share > rl.h1_share_warning and len(H1) >= 1:
        add("S10", "R101", "H1占比过高+核心盘在老化", "orange",
            f"H1营收占比{h1_share}%。如果核心盘停止生长、利润被H3吃掉，组合结构脆弱",
            "H2接棒计划必须明确：哪些品类在加速从H2→H1",
            {"h1_share": h1_share})

    # H2不足
    h2_share = ratio(sum(c["rev"] for c in H2), total_rev_all) if total_rev_all else 0
    if h2_share < rl.h2_share_warning and len(H1) >= 2:
        add("S10", "R102", "H2引擎在转但没人踩油门", "orange",
            f"H2营收占比仅{h2_share}%。增长盘太小——未来利润来源悬空",
            "H2需要专项资源：横复导流+有限外放+班主任指标",
            {"h2_share": h2_share})

    # H3考核方式错误
    if len(H3) >= 2:
        add("S10", "R103", "H3不能用利润考核", "yellow",
            f"{len(H3)}个H3品类若用利润考核，等于判死刑。正确指标是信号验证（用户留/复购/需求真实性）",
            "H3设阶段性信号验证KPI，12月为一周期止损复核",
            {"h3_n": len(H3)})

    # 总指向
    add("S10", "R104", "业务组合总指向", "green" if destroy < rl.destroy_orange else "yellow",
        "守住供水塔 → 产品化横复 → 激活内部渠道 → 建设品牌/IP/客户资产",
        "三步走：第一步验证供水塔异常（2周）；第二步试点横复链路（1月）；第三步组织制度调整（1季）",
        {})

    # ═══════════════════ 咬合验证 ═══════════════════
    # 跨模块信号一致性检查
    s1_reds = sum(1 for h in hits if h["module"] == "S1" and h["level"] == "red")
    s5_reds = sum(1 for h in hits if h["module"] == "S5" and h["level"] == "red")
    s3_reds = sum(1 for h in hits if h["module"] == "S3" and h["level"] == "red")

    if s1_reds >= 2 and s3_reds >= 1:
        add("咬合", "X1", "S1产品结构+S3渠道同时亮红灯——结构性矛盾", "red",
            f"S1红灯{s1_reds}条 + S3红灯{s3_reds}条。产品问题+渠道问题可能同源：供给侧弱导致对渠道无议价力",
            "先解决供给侧（产品力），再优化渠道——顺序不能反",
            {})

    if destroy > rl.destroy_orange and s1_reds >= 1:
        add("咬合", "X2", "H3吃掉H1利润 + 产品结构有红灯——孵化纪律失效", "red",
            f"利润破坏率{destroy}%，同时S1命中{s1_reds}条红灯",
            "孵化纪律必须强制执行——不能既亏钱又不改",
            {})

    if cross.get("total", 0) > 5000 and destroy > 10:
        add("咬合", "X3", "横复有量+但有利润破坏——增长在错误的地方", "orange",
            f"横复{cross['total']}条但利润破坏率{destroy}%。横复渠道成本低，应该优先产品化而非继续高价外投",
            "横复产品化可能让利润破坏率下降——路径存在但未被组织采纳",
            {})

    return hits


# ═══════════════════════════════════════════════
#  S-D-R 包装器（LLM 驱动评估 + 离线回退）
# ═══════════════════════════════════════════════
def scan_rules(facts: Dict[str, Any], target: float = 15.0,
               consultation_answers: Optional[Dict[str, Any]] = None,
               progress_cb=None) -> List[Dict[str, Any]]:
    """S-D-R LLM 驱动评估，失败回退旧硬编码规则。

    sdr_evaluator 提供 scan_rules(facts, target, consultation_answers, progress_cb)，
    返回带 tier/d_node/d_label/rule_chain 元数据的命中列表；模块缺失、异常或无命中时
    回退到 scan_rules_legacy（补上同名字段，tier 标记为 LEGACY）。
    """
    try:
        from agent.sdr_evaluator import scan_rules as sdr_scan
        hits = sdr_scan(facts, target, consultation_answers=consultation_answers,
                        progress_cb=progress_cb)
        if hits:
            return hits
    except Exception:
        pass
    # 离线回退
    hits = scan_rules_legacy(facts, target)
    for h in hits:
        h.setdefault("tier", "LEGACY")
        h.setdefault("d_node", "")
        h.setdefault("d_label", "")
        h.setdefault("rule_chain", "")
    return hits
