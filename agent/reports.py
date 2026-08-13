# -*- coding: utf-8 -*-
"""报告渲染 v2：S1-S10增强 + 总览 + 加减乘除改善计划"""
from __future__ import annotations
import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from agent.rules import lifecycle, lifecycle_action, _score_acq, _score_deep


CSS = """
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#f5f5f7;color:#1d1d1f;margin:0;padding:24px;line-height:1.55}
.wrap{max-width:1060px;margin:0 auto}
h1{font-size:22px;margin:0 0 6px}
h2{font-size:18px;margin:18px 0 8px;border-left:4px solid #0071e3;padding-left:10px}
h3{font-size:15px;margin:0 0 8px}
.meta{color:#86868b;font-size:12px;margin-bottom:16px}
.b{background:#fff;border-radius:12px;padding:14px 16px;margin:0 0 12px;box-shadow:0 1px 3px rgba(0,0,0,.06)}
.bx{border-radius:10px;padding:10px 12px;margin-top:8px;font-size:13px}
.bg{background:#e8f8ef}.by{background:#fff8e6}.br{background:#fdecec}.bo{background:#fff1e6}.bgy{background:#f2f2f7}
.bbl{background:#dbeafe;border-left:4px solid #2563eb}
table{border-collapse:collapse;width:100%;font-size:12px;margin:6px 0;overflow-x:auto}
th,td{border-bottom:1px solid #e5e5ea;padding:6px 8px;text-align:left}
th{background:#fafafa;color:#6e6e73;font-weight:600}
.rd{color:#c0392b;font-weight:600}.gn{color:#1e7e34;font-weight:600}.yl{color:#b78100;font-weight:600}
.tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11px;margin-right:4px}
.tg{background:#d4edda}.tr{background:#f8d7da}.ty{background:#fff3cd}.to{background:#ffe5d0}
.foot{color:#86868b;font-size:11px;margin-top:18px}
a{color:#0071e3;text-decoration:none}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.grid3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px}
@media(max-width:800px){.grid{grid-template-columns:1fr}.grid3{grid-template-columns:1fr}}
"""


def esc(x: Any) -> str:
    s = str(x) if x is not None else ""
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def hdr(bu: str, sid: str, title: str, ym: str, extra: str = "") -> str:
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>{esc(sid)} {esc(title)} · {esc(bu)}</title>
<style>{CSS}</style></head><body><div class="wrap">
<h1>{esc(sid)} · {esc(title)}</h1>
<div class="meta">{esc(bu)}｜数据截止 {esc(ym)}｜生成 {datetime.now().strftime('%Y-%m-%d %H:%M')}｜经营透视智能体 v2{extra}</div>
"""


def ft() -> str:
    return '<div class="foot">计算与规则判定由代码执行；叙事可经 DeepSeek 润色。输出用于经营讨论，不构成审计意见。</div></div></body></html>'


def tbl(headers: List[str], rows: List[List[Any]]) -> str:
    h = "".join(f"<th>{esc(x)}</th>" for x in headers)
    body = []
    for r in rows:
        body.append("<tr>" + "".join(f"<td>{x}</td>" for x in r) + "</tr>")
    return f"<table style='overflow-x:auto'><tr>{h}</tr>{''.join(body)}</table>"


def score_tag(v: float, hi=70, lo=40) -> str:
    if v >= hi:
        cls, icon = "tg", "🟢"
    elif v >= lo:
        cls, icon = "ty", "🟡"
    else:
        cls, icon = "tr", "🔴"
    return f'<span class="tag {cls}">{icon} {v:.0f}</span>'


def hits_of(hits: List[Dict], module: str) -> List[Dict]:
    return [h for h in hits if h["module"] == module]


def icon_tag(level: str) -> str:
    m = {"red": ("tr", "🔴"), "orange": ("to", "🟠"), "yellow": ("ty", "🟡"), "green": ("tg", "🟢"), "gray": ("bgy", "⚪")}
    cls, ic = m.get(level, ("bgy", "⚪"))
    return f'<span class="tag {cls}">{ic} {level}</span>'


def render_hits(hs: List[Dict]) -> str:
    if not hs:
        return '<div class="bx bgy">本模块暂无强信号（或数据不足）。</div>'
    # 统计
    reds = sum(1 for h in hs if h["level"] == "red")
    oranges = sum(1 for h in hs if h["level"] == "orange")
    yellows = sum(1 for h in hs if h["level"] == "yellow")
    greens = sum(1 for h in hs if h["level"] == "green")
    summary = f'<div class="bx bbl"><strong>信号总览</strong>：🔴{reds}条 🟠{oranges}条 🟡{yellows}条 🟢{greens}条 共{len(hs)}条</div>'
    parts = []
    for h in hs:
        cls_map = {"red": "br", "orange": "bo", "yellow": "by", "green": "bg", "gray": "bgy"}
        bx_cls = cls_map.get(h["level"], "bgy")
        # S-D-R 标注：tier 徽章 + d_node 前缀（LEGACY 显示为"离线"）
        tier = h.get("tier", "")
        badge = ""
        if tier:
            tier_label = "离线" if tier == "LEGACY" else tier
            badge = f'<span class="tag">{esc(tier_label)}</span> '
        d_node = h.get("d_node", "")
        title = f"{esc(d_node)} {esc(h['title'])}" if d_node else esc(h["title"])
        parts.append(
            f'<div class="bx {bx_cls}"><strong>{h["icon"]} {esc(h["id"])} · {title}</strong>{badge}<br>'
            f'<span style="color:#4a5568">{esc(h["evidence"])}</span><br>'
            f'<span style="font-weight:500">▶ 动作：{esc(h["action"])}</span></div>'
        )
    return summary + "".join(parts)


def ratio(a, b):
    return round(a / max(b, 0.01) * 100, 1)

# ═══════════════════════════════════════════
#  S1 产品结构诊断（7屏完整版）
# ═══════════════════════════════════════════
def gen_s1(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu, cats = facts["bu"], facts["cats"]
    acq, deep = facts["acq_cats"], facts["deep_cats"]
    water = facts.get("water_tower")
    out = hdr(bu_name, "S1", "产品结构诊断（双轨模型完整版）", bu["ym"])

    # ── 第一屏：产品分类 ──
    out += '<div class="b"><h3>第一屏 · 产品分类——谁管拉新，谁管深耕</h3>'
    out += '<p style="font-size:12px;color:#86868b">铁律：不是"能不能做外部获客"——是用户需不需要先经历什么，才会想要这个产品。获客型与深耕型不放在同一张表比较获客效率。</p>'
    rows = []
    for c in cats[:15]:
        series = c.get("series") or []
        stage = lifecycle(series)
        basis = "独立需求，品类≈搜索词" if c["tk"] == "获客型" else "用户旅程后段，吃老用户池"
        wt_mark = " 💧供水塔" if water and c["n"] == water["n"] else ""
        rows.append([esc(c["n"]) + wt_mark, c["tk"], f'{c["int_r"]:.0f}%', f'{c["ext_r"]:.0f}%', stage, basis])
    out += tbl(["品类", "类型", "内部获客占比*", "外获客率", "生命周期", "判断依据"], rows)
    out += '<p style="font-size:11px;color:#86868b">*内部获客占比：4表无法精确反推，采用已验证常量/启发式，需业务复核。</p></div>'

    # ── 第二屏：获客型五维评分 ──
    out += '<div class="b"><h3>第二屏 · 获客型产品诊断 — 五维经营力</h3>'
    out += '<p style="font-size:11px;color:#86868b">获客可行度(30%)≈边际利润映射｜产品力(20%)=毛利率｜留存力(25%)=一阶复购｜规模动量(15%)=营收环比｜利润贡献(10%)=净利相对</p>'
    max_np = max([c["np"] for c in acq] + [1])
    ke_rows = []
    for c in acq:
        scores = _score_acq(c, max_np)
        wt_mark = " 💧供水塔" if water and c["n"] == water["n"] else ""
        ke_rows.append([
            esc(c["n"]) + wt_mark,
            score_tag(scores["acq"]), score_tag(scores["prod"]), score_tag(scores["ret"]),
            score_tag(scores["mom"]), score_tag(scores["pc"]),
            f'<span class="tag tg">{scores["total"]:.0f} {scores["label"]}</span>',
            f'{c["acq_margin"]:.0f}pp'
        ])
    out += tbl(["品类", "获客可行度", "产品力", "留存力", "规模动量", "利润贡献", "综合评级", "边际利润"], ke_rows)
    # 逐品类
    for c in acq[:6]:
        scores = _score_acq(c, max_np)
        if c["acq_margin"] > 20:
            box, icon = "bg", "🟢"
        elif c["acq_margin"] > 0:
            box, icon = "by", "🟡"
        else:
            box, icon = "br", "🔴"
        action = "守住。获客成本率控制在健康线，一阶复购守住。"
        if c["acq_margin"] < -15:
            action = "先查毛利率根因——获客优化救不了。成本/定价/交付三侧排查。"
        elif c["acq_margin"] < -5:
            action = "双变量根因（毛利+获客）。毛利率未改善前不扩量。"
        if water and c["n"] == water["n"] and c.get("rev_mom", 0) < -20:
            action += " ⚠️供水塔异常验证是第一优先级——两周内完成季节性vs结构性判断。"
        out += (
            f'<div class="bx {box}"><strong>{esc(c["n"])}</strong> {icon} '
            f'评级{scores["label"]}({scores["total"]:.0f}分)｜毛利{c["gp_r"]:.1f}%｜一阶复购{c.get("r1",0):.0f}%｜外获客率{c["ext_r"]:.0f}%｜净利{c["np"]:.0f}万'
            f'<br>根因：{esc(c.get("margin_diag",""))}<br>▶ 动作：{esc(action)}</div>'
        )
    out += "</div>"

    # ── 第三屏：深耕型五维评分 ──
    out += '<div class="b"><h3>第三屏 · 深耕型产品诊断</h3>'
    out += '<p style="font-size:12px;color:#86868b">深耕型考核渗透率(25%)+留存力(25%)+价值拉升力(20%)+规模动量(15%)+反哺力(15%)，而不是外部获客效率。</p>'
    if deep:
        sg_rows = []
        for c in deep:
            scores = _score_deep(c, acq)
            sg_rows.append([
                esc(c["n"]), f'{c["int_r"]:.0f}%', f'{c.get("r1",0):.0f}%', f'{c["rate"]:.1f}%',
                f'{c["rev"]:.0f}', f'{c["np"]:.0f}',
                f'<span class="tag tg">{scores["total"]:.0f} {scores["label"]}</span>'
            ])
        out += tbl(["品类", "内部获客*", "一阶复购", "净利率", "营收(万)", "净利(万)", "综合评级"], sg_rows)
        if acq:
            dens_d = sum(c["np"] for c in deep) / max(sum(c["rev"] for c in deep), 1) * 100
            dens_a = sum(c["np"] for c in acq) / max(sum(c["rev"] for c in acq), 1) * 100
            out += f'<div class="bx by">深耕型利润密度 {dens_d:.1f}% vs 获客型 {dens_a:.1f}%。深耕型往往更健康但体量小，且寄生在获客型用户池上——供水塔一倒，深耕断流。</div>'
    else:
        out += '<div class="bx bgy">暂未识别到深耕型品类。</div>'
    out += "</div>"

    # ── 第四屏：品类损益 ──
    out += '<div class="b"><h3>第四屏 · 品类损益（按类型分组）</h3>'
    # 获客型
    out += '<p style="font-weight:600;margin-top:10px">获客型品类损益</p>'
    if acq:
        rows = [[esc(c["n"]), f'{c["rev"]:.0f}', f'{c["rev_share"]:.1f}%', f'{c["gp_r"]:.1f}%',
                 f'{c["ext_r"]:.1f}%', f'{c["acq_margin"]:.1f}pp', f'{c["np"]:.0f}', f'{c["rate"]:.1f}%'] for c in acq[:8]]
        out += tbl(["品类", "营收", "占比", "毛利率", "外获客率", "获客边际", "净利", "净利率"], rows)
        acq_summary = f"获客型合计：营收{sum(c['rev'] for c in acq):.0f}万／净利{sum(c['np'] for c in acq):.0f}万"
        out += f'<div class="bx bgy">{acq_summary}</div>'
    # 深耕型
    out += '<p style="font-weight:600;margin-top:14px">深耕型品类损益</p>'
    if deep:
        rows = [[esc(c["n"]), f'{c["rev"]:.0f}', f'{c["rev_share"]:.1f}%', f'{c["gp_r"]:.1f}%',
                 f'{c["ext_r"]:.1f}%', f'{c["np"]:.0f}', f'{c["rate"]:.1f}%'] for c in deep[:8]]
        out += tbl(["品类", "营收", "占比", "毛利率", "外获客率", "净利", "净利率"], rows)
        deep_summary = f"深耕型合计：营收{sum(c['rev'] for c in deep):.0f}万／净利{sum(c['np'] for c in deep):.0f}万"
        out += f'<div class="bx bgy">{deep_summary}</div>'
    # 尾部
    tail = [c for c in cats if c.get("rev_share", 0) < 5 and c["np"] < 0]
    if tail:
        out += '<p style="font-weight:600;margin-top:14px;color:#c0392b">尾部品类（营收&lt;5%且净利为负）</p>'
        rows = [[esc(c["n"]), f'{c["rev"]:.0f}', f'{c["np"]:.0f}', f'{c["rate"]:.1f}%'] for c in tail[:10]]
        out += tbl(["品类", "营收", "净利", "净利率"], rows)
    out += f'<div class="bx by">正利润集中度 Top3 = {facts.get("top3_profit_share",0):.1f}%</div></div>'

    # ── 第五屏：月度趋势+生命周期 ──
    out += '<div class="b"><h3>第五屏 · 月度关键信号+生命周期</h3>'
    for c in cats[:10]:
        series = c.get("series") or []
        stage = lifecycle(series)
        signal_text = ""
        if abs(c.get("rev_mom", 0)) >= 15 or abs(c.get("np_mom", 0)) >= 30:
            arrow = "↑" if c.get("rev_mom", 0) > 0 else "↓"
            signal_text = f"  {arrow}营收环比{c.get('rev_mom',0):.0f}%｜净利环比{c.get('np_mom',0):.0f}%"
        color_map = {"成长期": "gn", "成熟期": "", "恶化中": "yl", "衰退期": "rd", "孵化期": ""}
        color = color_map.get(stage, "")
        out += (f'<div class="bx by"><strong class="{color}">{esc(c["n"])}</strong>'
                f' · 生命周期：<b>{stage}</b>｜最新营收{c["rev"]:.0f}/净利{c["np"]:.0f}{signal_text}</div>')
    out += "</div>"

    # ── 第六屏：新品孵化 ──
    out += '<div class="b"><h3>第六屏 · 新品孵化诊断</h3>'
    inc = facts.get("incubate", [])
    if inc:
        rows = [[esc(i["n"]), esc(i["launch"]), esc(i["dur"]), f'{i["cum"]:.0f}', f'{i["monthly"]:.1f}', esc(i["st"])] for i in inc]
        out += tbl(["项目", "上线", "时长", "累计利润(万)", "月均(万)", "状态"], rows)
        succ = [i for i in inc if i["cum"] > 0]
        fail = [i for i in inc if i["cum"] < 0]
        succ_rate = ratio(len(succ), len(inc))
        out += (
            f'<div class="bx {"br" if succ_rate < 30 else "by"}">'
            f'成功{len(succ)}/{len(inc)}（{succ_rate}%）；成功品月造血{sum(i["monthly"] for i in succ):.1f}万，'
            f'失败品月失血{abs(sum(i["monthly"] for i in fail)):.1f}万。'
            f'止损纪律必须产品委员会化。</div>')
        # 成功品模式总结
        if succ:
            out += f'<div class="bx bg">成功品集中在：{"、".join(i["n"] for i in succ)}。共性观察：是否与供水塔延伸线相关？</div>'
    else:
        out += '<div class="bx bgy">无孵化数据</div>'
    out += "</div>"

    # ── 第七屏：诊断结论+加减乘除映射+数据盲区 ──
    out += '<div class="b"><h3>第七屏 · 诊断结论与改善动作</h3>'
    out += render_hits(hits_of(hits, "S1"))
    out += '<div class="bx bg"><strong>S1 一句话</strong>：分轨经营——获客型守获客成本与一阶复购；深耕型靠横复做大，不靠蛮力外投；负边际品类先查毛利根因再谈获客优化。</div>'
    # 加减乘除映射
    out += '<p style="font-weight:600;margin-top:12px">S1 → 加减乘除映射表</p>'
    s1_reds = [h for h in hits if h["module"] == "S1" and h["level"] in ("red", "orange")]
    map_rows = []
    for h in s1_reds[:8]:
        op = "减" if "关停" in h.get("action", "") or "止损" in h.get("action", "") else (
            "乘" if "复制" in h.get("action", "") else (
                "加" if "加码" in h.get("action", "") or "放量" in h.get("action", "") else "除"))
        map_rows.append([h["icon"], esc(h["title"]), op, esc(h["action"])])
    if map_rows:
        out += tbl(["信号", "问题", "加减乘除", "动作"], map_rows)
    # 数据盲区
    out += '<div class="bx bgy"><strong>数据盲区</strong>：内部获客占比为启发式估算；复购率匹配依赖关键词（品类名变化时会失效）；缺少产品NPS/用户满意度数据。</div></div>'
    return out + ft()


# ═══════════════════════════════════════════
#  S2 客户/用户结构诊断
# ═══════════════════════════════════════════
def gen_s2(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu, cats = facts["bu"], facts["cats"]
    out = hdr(bu_name, "S2", "客户/用户结构诊断", bu["ym"])

    out += '<div class="b"><h3>用户双轨：单品用户 vs 生态用户</h3>'
    out += '<p style="font-size:12px;color:#86868b">横复 = 单品→生态的唯一晋升入口。品类视角回答"卖得好不好"；用户视角回答"值不值得深耕"。</p>'
    rows = [[esc(c["n"]), f'{c.get("r1",0):.1f}%', f'{c.get("r2",0):.1f}%',
             f'{c.get("r1_avg3",0):.1f}%', f'{c["rev"]:.0f}', c["tk"]] for c in cats[:14]]
    out += tbl(["品类", "一阶复购", "二阶复购", "一阶近3月均", "营收(万)", "轨道"], rows)
    # 一阶命门
    low_r1 = [c for c in cats if c.get("r1") and 0 < c["r1"] < 30 and c["rev"] > 100]
    if low_r1:
        out += f'<div class="bx br">⚠️ 一阶命门：{len(low_r1)}个品类一阶复购&lt;30%——用户体验完一阶就离开，沉默用户池在积累</div>'
    out += "</div>"

    # 横向复购
    cross = facts.get("cross", {})
    out += '<div class="b"><h3>横向复购（客户资产——三层价值）</h3>'
    if cross.get("total"):
        rate = round(cross["converted"] / max(cross["total"], 1) * 100, 1)
        out += f'<div class="bx bg">横向记录 {cross["total"]}条，销转 {cross["converted"]}（{rate}%）。横复三层价值：增收（LTV）+ 锁客（留存）+ 供血（低成本获客）</div>'
        pairs = cross.get("by_pair", [])[:15]
        if pairs:
            rows = [[esc(p["push"]), esc(p["recv"]), int(p["cnt"]), f'{p["rate"]}%'] for p in pairs]
            out += '<p style="font-weight:600">Top 横复链路</p>'
            out += tbl(["推广品", "接收品", "次数", "销转率"], rows)
        pushes = cross.get("by_push", [])[:10]
        if pushes:
            rows = [[esc(p["push"]), int(p["cnt"]), int(p["conv"]), f'{p["rate"]}%'] for p in pushes]
            out += '<p style="font-weight:600">作为母舰推出</p>'
            out += tbl(["母舰品类", "触达", "销转", "转化率"], rows)
    else:
        out += f'<div class="bx br">横向数据盲区：{esc(cross.get("error","无数据"))}</div>'
    out += "</div>"

    out += '<div class="b"><h3>规则扫描</h3>' + render_hits(hits_of(hits, "S2"))
    out += '<div class="bx by">若缺客户ID级数据，LTV/CAC/沉默用户精确画像会降级为品类级近似——这是S2致命盲区，需补底层。</div></div>'
    return out + ft()


# ═══════════════════════════════════════════
#  S3 渠道结构诊断
# ═══════════════════════════════════════════
def gen_s3(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu, trend = facts["bu"], facts["trend"]
    out = hdr(bu_name, "S3", "渠道结构诊断", bu["ym"])

    out += '<div class="b"><h3>渠道全景：进水口 vs 利用率</h3>'
    out += '<p style="font-size:12px;color:#86868b">体验营补丁：首单ROI&lt;1 ≠ 红灯。核心看进水口萎缩速度是否快于转化改善速度。</p>'
    rows = [[t["ym"], f'{t["rev"]:.0f}', f'{t["ext"]:.0f}', f'{t["ext_r"]:.1f}%', f'{t["ty"]:.0f}', f'{t["int_acq"]:.0f}'] for t in trend[-12:]]
    out += tbl(["月份", "收入", "外部获客", "外获客率", "体验营", "内部获客"], rows)
    int_share = ratio(bu["int_acq"], bu["rev"])
    out += f'<div class="bx by">当月外获客率 {bu["ext_r"]:.1f}%｜内部获客成本 {bu["int_acq"]:.0f}万（占{int_share:.1f}%）｜转介绍佣金 {bu["referral"]:.1f}万（占{ratio(bu["referral"],bu["rev"]):.1f}%）</div></div>'

    out += '<div class="b"><h3>品类渠道依赖诊断</h3>'
    rows = [[esc(c["n"]), f'{c["ext_r"]:.1f}%', f'{c["ext"]:.0f}', f'{c["acq_margin"]:.1f}pp', esc(c.get("margin_diag",""))] for c in facts["cats"][:12]]
    out += tbl(["品类", "外获客率", "外获客成本(万)", "获客边际", "根因诊断"], rows) + "</div>"

    out += '<div class="b"><h3>规则扫描</h3>' + render_hits(hits_of(hits, "S3")) + "</div>"
    return out + ft()


# ═══════════════════════════════════════════
#  S4 市场格局诊断
# ═══════════════════════════════════════════
def gen_s4(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu = facts["bu"]
    out = hdr(bu_name, "S4", "市场格局诊断", bu["ym"])

    out += '<div class="b"><h3>竞争在预算池，不在品类池</h3>'
    out += '<div class="bx by">头号敌人判定：同一竞价池 + 同一关键词 + 同一人群。对兴趣岛四部而言，更可能是三平台信息流KOL，而非传统教培品牌。</div>'
    out += '<div class="bx bgy">本模块外部市占/竞品投放数据多为盲区（当前4表无此字段）。可输出的是：自身预算结构、护城河假设、矛与盾定位。</div></div>'

    out += '<div class="b"><h3>护城河候选</h3>'
    out += tbl(["资产", "状态", "含义", "动作"], [
        ["老师IP", "强但脆弱", "能获客，不可迁移", "培养副老师+内容方法论沉淀"],
        ["横复网络", "中", "用户自发跨品类，未产品化", "产品化设计：打标→话术→计价→复盘"],
        ["班主任体系", "相对强", "平台级服务资产", "从品类支持→用户资产管理"],
        ["品牌", "弱", "用户搜老师名多于平台名", "平台品牌建设+通卡产品"],
    ]) + "</div>"

    out += '<div class="b"><h3>规则/信号</h3>' + render_hits([h for h in hits if h["module"] in ("S4",)])
    out += '<div class="bx by">一句话：品牌不是靠打广告——是靠用户跨品类消费时体验一致积累的。</div></div>'
    return out + ft()


# ═══════════════════════════════════════════
#  S5 收入/利润结构诊断
# ═══════════════════════════════════════════
def gen_s5(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu, trend, half = facts["bu"], facts["trend"], facts["half"]
    out = hdr(bu_name, "S5", "收入/利润结构诊断", bu["ym"])

    out += '<div class="b"><h3>半年度对比（四期）</h3>'
    rows = []
    for k, label in [("h24h2", "24H2"), ("h25h1", "25H1"), ("h25h2", "25H2"), ("h26h1", "26H1")]:
        h = half.get(k, {})
        rows.append([label, h.get("n", 0), f'{h.get("avg_rev",0):.0f}', f'{h.get("rev",0):.0f}', f'{h.get("npf",0):.0f}', f'{h.get("rate",0):.1f}%'])
    out += tbl(["区间", "月数", "月均收入(万)", "区间收入(万)", "区间净利(万)", "净利率"], rows)
    out += "</div>"

    out += '<div class="b"><h3>近12月趋势</h3>'
    rows = [[t["ym"], f'{t["rev"]:.0f}', f'{t["npf"]:.0f}', f'{t["rate"]:.1f}%', f'{t["ext_r"]:.1f}%', f'{t["def"]:.0f}'] for t in trend[-12:]]
    out += tbl(["月", "收入", "净利", "净利率", "外获客率", "未完课"], rows)
    out += f'<div class="bx by">当月收入{bu["rev"]:.0f} 净利{bu["npf"]:.0f} 净利率{bu["rate"]:.1f}%｜未完课{bu["deferred"]:.0f}（占收入{ratio(bu["deferred"],bu["rev"]):.0f}%）｜扣未完课净利{bu.get("np_ex_def",0):.0f}</div></div>'

    # 核心判断
    out += '<div class="b"><h3>核心判断</h3>'
    out += render_hits(hits_of(hits, "S5"))
    h0_rev = half.get("h24h2", {}).get("avg_rev", 0)
    h1_rev = half.get("h26h1", {}).get("avg_rev", 0)
    if h0_rev > 0 and h1_rev > 0:
        chg = ratio(h1_rev - h0_rev, h0_rev)
        if chg < -10:
            out += '<div class="bx br"><strong>核心矛盾</strong>：收入大跌而净利率守住——说明会做减法（砍不赚钱规模），尚未证明加法（新增长路径）。防守过关，进攻缺失。</div>'
        else:
            out += '<div class="bx bg">收入趋势稳定，净利率保持在健康水平。</div>'
    out += "</div>"
    return out + ft()


# ═══════════════════════════════════════════
#  S6 成本/费用结构诊断
# ═══════════════════════════════════════════
def gen_s6(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu, cats = facts["bu"], facts["cats"]
    out = hdr(bu_name, "S6", "成本/费用结构诊断", bu["ym"])

    out += '<div class="b"><h3>成本结构一张表</h3>'
    out += tbl(["科目", "金额(万)", "占收入"], [
        ["收入", f'{bu["rev"]:.0f}', "100%"],
        ["外部获客", f'{bu["ext"]:.0f}', f'{bu["ext_r"]:.1f}%'],
        ["内部获客", f'{bu["int_acq"]:.0f}', f'{ratio(bu["int_acq"], bu["rev"]):.1f}%'],
        ["变动人工", f'{bu["labor"]:.0f}', f'{bu["lab_r"]:.1f}%'],
        ["变动成本", f'{bu["var_cost"]:.0f}', f'{bu["var_r"]:.1f}%'],
        ["毛利润", f'{bu["gp"]:.0f}', f'{bu["gp_r"]:.1f}%'],
        ["固定成本", f'{bu["fixed"]:.0f}', f'{bu["fix_r"]:.1f}%'],
        ["最终净利", f'{bu["npf"]:.0f}', f'{bu["rate"]:.1f}%'],
    ]) + "</div>"

    out += '<div class="b"><h3>品类成本效率排名</h3>'
    sorted_cats = sorted([c for c in cats if c["rev"] > 10], key=lambda x: x.get("rate", 0), reverse=True)
    rows = [[esc(c["n"]), f'{c["gp_r"]:.1f}%', f'{c["ext_r"]:.1f}%', f'{c["acq_margin"]:.1f}pp', f'{c["rate"]:.1f}%', f'{c["np"]:.0f}'] for c in sorted_cats[:14]]
    out += tbl(["品类", "毛利率", "外获客率", "获客边际", "净利率", "净利(万)"], rows) + "</div>"

    out += '<div class="b"><h3>规则扫描</h3>' + render_hits(hits_of(hits, "S6"))
    out += '<div class="bx br">一句话：成本病常不在浪费，而在错配——最会赚钱的品类未必拿到最多预算。</div></div>'
    return out + ft()


# ═══════════════════════════════════════════
#  S7 组织/人才结构诊断
# ═══════════════════════════════════════════
def gen_s7(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu = facts["bu"]
    out = hdr(bu_name, "S7", "组织/人才结构诊断", bu["ym"])

    out += '<div class="b"><h3>品类联邦制：功与债</h3>'
    out += '<div class="bx by">增长期：各自冲锋、独立核算、快速迭代——有效。<br>横复期：联邦制变成系统障碍——不是人不行，是KPI盒子把人锁在品类里。</div>'

    out += '<p style="font-weight:600;margin-top:10px">三大无人区</p>'
    out += tbl(["无人区", "表现", "根因", "动作"], [
        ["生态用户", "沉默用户/横复用户不属于任何品类P&L", "品类KPI只算自己", "设用户资产负责人"],
        ["品类间计价", "导流靠人情不靠制度", "无内部结算机制", "内部计价+共享横复KPI"],
        ["品牌公共品", "无人愿意单独买单", "品牌建设是公共品", "平台级品牌预算单列"],
    ]) + "</div>"

    out += '<div class="b"><h3>人工成本线索</h3>'
    out += f'<div class="bx bgy">变动人工 {bu["labor"]:.0f}万（占收入{bu["lab_r"]:.1f}%）；销售薪资+提成 {bu["sal"]+bu["scom"]:.0f}万；复购薪资+提成 {bu["rsal"]+bu["rcom"]:.0f}万。人服比需编制数据才能精确，当前为费用侧观察。</div></div>'

    out += '<div class="b"><h3>规则扫描</h3>' + render_hits(hits_of(hits, "S7")) + "</div>"
    return out + ft()


# ═══════════════════════════════════════════
#  S8 供应链/交付结构诊断
# ═══════════════════════════════════════════
def gen_s8(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu = facts["bu"]
    water = facts.get("water_tower")
    out = hdr(bu_name, "S8", "供应链/交付结构诊断", bu["ym"])

    out += '<div class="b"><h3>老师与内容供应链</h3>'
    if water:
        out += f'<div class="bx br">最高优先级：{esc(water["n"])} 既是利润引擎也是生态入口。品类名≈老师名时，老师留存=经营风险。不是"怎么留住人"——是"把人的能力留在组织里"。</div>'
    out += tbl(["维度", "当前状态", "风险", "动作"], [
        ["内容模式", "单品类产线", "难支撑跨品类交付", "内容中台：标准框架+可复用素材"],
        ["老师依赖", "IP个人化", "老师走=供应链断", "培养副老师+方法论文档化"],
        ["内容复用", "弱，新品从零开始", "孵化效率低", "建立成功品类内容模版"],
        ["交付质量", f'未完课 {bu["deferred"]:.0f}万（{ratio(bu["deferred"],bu["rev"]):.0f}%）', "预付费+萎缩=现金流幻觉", "完课率+退费率双指标监控"],
    ]) + "</div>"

    out += '<div class="b"><h3>孵化效率</h3>'
    inc = facts.get("incubate", [])
    if inc:
        rows = [[esc(i["n"]), esc(i["dur"]), f'{i["cum"]:.0f}', f'{i["monthly"]:.1f}', esc(i["st"])] for i in inc]
        out += tbl(["项目", "时长", "累计(万)", "月均(万)", "状态"], rows)
        fail = [i for i in inc if i["cum"] < -200]
        if len(fail) >= 2:
            out += f'<div class="bx br">{len(fail)}个孵化品累亏超200万——选品逻辑而非执行能力是根因</div>'
    out += "</div>"

    out += '<div class="b"><h3>规则扫描</h3>' + render_hits(hits_of(hits, "S8")) + "</div>"
    return out + ft()


# ═══════════════════════════════════════════
#  S9 资产/资金结构诊断
# ═══════════════════════════════════════════
def gen_s9(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu = facts["bu"]
    out = hdr(bu_name, "S9", "资产/资金结构诊断", bu["ym"])

    out += '<div class="b"><h3>四层资产——S1-S8底层共因</h3>'
    out += tbl(["资产层", "强度", "判断", "可做事"], [
        ["品牌", "弱", "用户搜老师名非平台名", "平台品牌建设"],
        ["产品IP", "弱", "内容绑在老师身上", "方法论文档化"],
        ["客户关系", "弱", "锁定/数据/关系机制不足", "通卡+客户数据打通"],
        ["组织能力", "中—偏弱", "联邦制阻碍协同", "内部计价+共享KPI"],
        ["班主任体系", "相对强", "少有的平台级资产", "产品化+用户资产管理者"],
        ["横复网络", "中", "有协同未产品化", "设计→运营→计价"],
    ])
    out += '<div class="bx br">四个P0动作往往不需要新增预算：内部计价 + 共享KPI + 班主任产品化 + 客户数据打通。</div></div>'

    out += '<div class="b"><h3>资金/利润质量线索</h3>'
    out += f'<div class="bx by">未完课 {bu["deferred"]:.0f}万 ｜扣未完课净利 {bu.get("np_ex_def",0):.0f}万 ｜账面净利 {bu["npf"]:.0f}万（未完课是利润的{ratio(bu["deferred"],max(bu["npf"],1)):.0f}%）</div>'
    out += f'<div class="bx bgy">预付费模式下，利润可能是纸面。关注：退费率/完课率/交付完成率。</div></div>'

    out += '<div class="b"><h3>规则扫描</h3>' + render_hits(hits_of(hits, "S9")) + "</div>"
    return out + ft()


# ═══════════════════════════════════════════
#  S10 业务组合诊断
# ═══════════════════════════════════════════
def gen_s10(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu = facts["bu"]
    H1, H2, H3 = facts.get("H1", []), facts.get("H2", []), facts.get("H3", [])
    out = hdr(bu_name, "S10", "业务组合诊断", bu["ym"])

    out += '<div class="b"><h3>H1 / H2 / H3 三层分类</h3>'
    out += '<p style="font-size:12px;color:#86868b">H1=核心盘（营收>200 & 净利>50）；H2=增长盘（净利>0）；H3=资产/孵化盘（净利≤0）</p>'
    rows = []
    for label, arr, color in [("H1 核心盘", H1, "gn"), ("H2 增长盘", H2, "yl"), ("H3 资产/孵化盘", H3, "rd")]:
        for c in arr:
            rows.append([f'<span class="{color}">{label}</span>', esc(c["n"]), f'{c["rev"]:.0f}', f'{c["np"]:.0f}', f'{c["rate"]:.1f}%'])
    out += tbl(["层级", "品类", "营收(万)", "净利(万)", "净利率"], rows)

    h1p = sum(c["np"] for c in H1)
    h3l = abs(sum(c["np"] for c in H3 if c["np"] < 0))
    destroy = round(h3l / max(h1p, 1) * 100, 1) if h1p else 0
    h1_rev_share = ratio(sum(c["rev"] for c in H1), sum(c["rev"] for c in facts["cats"])) if facts["cats"] else 0
    h2_rev_share = ratio(sum(c["rev"] for c in H2), sum(c["rev"] for c in facts["cats"])) if facts["cats"] else 0

    out += f'<div class="bx {"br" if destroy > 20 else ("by" if destroy > 10 else "bg")}">'
    out += f'利润破坏率 {destroy}% （H3亏损{abs(sum(c["np"] for c in H3 if c["np"]<0)):.0f}万 / H1利润{h1p:.0f}万）<br>'
    out += f'H1营收占比 {h1_rev_share}%｜H2营收占比 {h2_rev_share}%'
    out += '</div></div>'

    out += '<div class="b"><h3>增长路径与资源分配</h3>'
    out += tbl(["路径", "条件", "当前状态", "动作"], [
        ["H1 守住", f"{len(H1)}个品类，利润{h1p:.0f}万", "供水塔需验证异常", "获客成本不反弹+验证5月波动"],
        ["H2 接住", f"{len(H2)}个品类", f"营收占比{h2_rev_share}%", "横复产品化+内部计价+有限外放"],
        ["H3 止损/种因", f"{len(H3)}个品类", f"利润破坏率{destroy}%", "孵化纪律：满期+亏损阈值强制复核"],
    ]) + "</div>"

    out += '<div class="b"><h3>咬合结论</h3>' + render_hits(hits_of(hits, "S10"))
    out += '<div class="bx bg"><strong>总指向</strong>：守住供水塔 → 产品化横复 → 激活内部渠道 → 建设品牌/IP/客户资产。三步走：第1步验证供水塔异常（2周）；第2步试点横复链路（1月）；第3步组织制度调整（1季）。</div></div>'
    return out + ft()


# ═══════════════════════════════════════════
#  总览 + 改善计划
# ═══════════════════════════════════════════
def gen_overview(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu = facts["bu"]
    out = hdr(bu_name, "S0", "经营透视总览", bu["ym"])

    out += '<div class="b"><h3>当月快照</h3>'
    out += '<div class="grid">'
    for label, val, unit in [
        ("收入", f'{bu["rev"]:.0f}', "万"),
        ("最终净利", f'{bu["npf"]:.0f}', "万"),
        ("净利率", f'{bu["rate"]:.1f}', "%"),
        ("毛利率", f'{bu["gp_r"]:.1f}', "%"),
        ("外获客率", f'{bu["ext_r"]:.1f}', "%"),
        ("获客边际", f'{bu["acq_margin"]:.1f}', "pp"),
        ("未完课", f'{bu["deferred"]:.0f}', "万"),
        ("品类数", str(facts["meta"]["n_cats"]), "个"),
    ]:
        out += f'<div class="bx bgy"><strong>{label}</strong><br><span style="font-size:20px;font-weight:700">{val}</span> {unit}</div>'
    out += "</div></div>"

    # 信号总览
    out += '<div class="b"><h3>信号灯总览</h3>'
    reds = sum(1 for h in hits if h["level"] == "red")
    oranges = sum(1 for h in hits if h["level"] == "orange")
    yellows = sum(1 for h in hits if h["level"] == "yellow")
    greens = sum(1 for h in hits if h["level"] == "green")
    out += f'<div class="bx bbl"><strong>信号总览</strong>：🔴{reds}条 🟠{oranges}条 🟡{yellows}条 🟢{greens}条 共{len(hits)}条</div>'
    rows = [[h["icon"], esc(h["module"]), esc(h["id"]), esc(h["title"]), esc(h["evidence"][:80])] for h in hits[:40]]
    out += tbl(["灯", "模块", "规则", "标题", "证据"], rows) + "</div>"

    out += '<div class="b"><h3>十大模块入口</h3><div class="grid">'
    for sid, name in [
        ("S1", "产品结构"), ("S2", "客户结构"), ("S3", "渠道结构"), ("S4", "市场格局"),
        ("S5", "收入利润"), ("S6", "成本费用"), ("S7", "组织人才"), ("S8", "供应链"),
        ("S9", "资产资金"), ("S10", "业务组合"), ("PLAN", "加减乘除改善计划"),
    ]:
        out += f'<div class="bx bgy"><strong>{sid}</strong><br>{name}</div>'
    out += "</div></div>"

    water = facts.get("water_tower")
    if water:
        out += f'<div class="b"><div class="bx by"><strong>💧 供水塔</strong>：{esc(water["n"])} 营收{water["rev"]:.0f}万 净利{water["np"]:.0f}万 环比{water.get("rev_mom",0):.0f}% 近5月累计净利{water.get("cum_np5",0):.0f}万</div></div>'
    return out + ft()


def gen_improve_plan(facts: Dict, hits: List[Dict], bu_name: str) -> str:
    bu = facts["bu"]
    water = facts.get("water_tower")
    out = hdr(bu_name, "PLAN", "经营改善计划（加减乘除）", bu["ym"])

    out += '<div class="b"><h3>加减乘除作战地图</h3>'
    out += '<p style="font-size:12px;color:#86868b">对标高维「经营改善计划」：建议动作 / 预期成果 / 资源投入</p>'

    plus, minus, multi, div_ = [], [], [], []

    # 加
    deep = facts.get("deep_cats", [])
    if deep:
        plus.append({
            "name": "内部高ROI流量加码",
            "action": "把内部流量/横向复购作为下月增量主战场，优先承接深耕型已验证盈利品类",
            "result": "降低对外部信息流的单点依赖，整体CAC被拉低",
            "res": "从低ROI外投预算中调拨10%-15%；一张内部流量ROI周报",
        })
    plus.append({
        "name": "四阶/后端复购修复",
        "action": "把后端从普通后链路改成利润漏斗专项：一阶→二阶→三阶→四阶断点单拆",
        "result": "后端LTV明确提升抓手，而不是只靠新开首单",
        "res": "一阶周用户漏斗表；社群/班主任联合复盘",
    })
    if water and len(deep) >= 2:
        plus.append({
            "name": f"供水塔→深耕品导流加码",
            "action": f"把{water['n']}的转化/班主任动作模块化，向关联深耕品类导流产品化",
            "result": "横复从自然发生变成可运营系统",
            "res": "选定1-2条主横复链路做试点；周转化漏斗",
        })

    # 减
    bad = [c for c in facts["cats"] if c.get("acq_margin", 0) < 0 and c.get("ext", 0) > 50]
    for c in bad[:4]:
        minus.append({
            "name": f"外投收缩·{c['n']}",
            "action": f"对 {c['n']} 建立红线：获客边际<0 则停扩量/降预算；先查毛利根因",
            "result": "避免越投越亏，释放预算给健康品类",
            "res": "每日ROI看板；财务BP周校一次",
        })
    for inc in facts.get("incubate", []):
        if inc["cum"] < -200:
            minus.append({
                "name": f"孵化止血·{inc['n']}",
                "action": f"{inc['n']} 累计{inc['cum']:.0f}万，按产品委员会规则复核关停/并入",
                "result": "止住失血，释放团队注意力",
                "res": "一次项目复盘 + 孵化损益清单",
            })
    # H3尾部减
    tail = [c for c in facts["cats"] if c.get("rev_share", 0) < 3 and c["np"] < -50]
    for c in tail[:2]:
        minus.append({
            "name": f"尾部止损·{c['n']}",
            "action": f"营收仅{c['rev']:.0f}万但月亏损{abs(c['np']):.0f}万——止损/并入",
            "result": "清理注意力分散项",
            "res": "品类决策委员会决议",
        })

    # 乘
    good = [c for c in facts["cats"] if c["np"] > 50 and c.get("rate", 0) > 15]
    if len(good) >= 1:
        multi.append({
            "name": "盈利品类打法复制",
            "action": f"提炼 {'、'.join(c['n'] for c in good[:2])} 的共性打法，形成可复制项目立项标准",
            "result": "新品不再靠感觉孵化，减少'新活法活不下来'",
            "res": "一次2小时复盘会 + 一页新品立项标准",
        })
    if water:
        multi.append({
            "name": f"供水塔能力外溢·{water['n']}",
            "action": "把母舰的获客/转化/班主任动作模块化，向关联深耕品类导流",
            "result": "横复从自然发生变成可运营系统",
            "res": "选定1-2条主横复链路做试点",
        })
    cross = facts.get("cross", {})
    if cross.get("total", 0) > 5000:
        multi.append({
            "name": "横复链路产品化",
            "action": f"基于{cross['total']}条自然流转数据，定向设计3-5条产品化横复路径",
            "result": "把用户自发行为变成可运营系统，边际成本~2%",
            "res": "产品运营各1人 + 2周试点",
        })

    # 除
    div_.append({
        "name": "拆除协同障碍——内部计价+共享KPI",
        "action": "上线内部计价 + 横复共享KPI，避免联邦制下导流靠人情",
        "result": "组织从品类时代迈向平台时代的最小制度集",
        "res": "制度一页纸 + 试点品类对",
    })
    div_.append({
        "name": "预算错配矫正——按边际利润排序",
        "action": "按获客边际与净利率重排投放预算，而不是按历史惯性",
        "result": "同样花费更高利润",
        "res": "月度预算会改用边际利润排序",
    })
    div_.append({
        "name": "去老师单点依赖——方法论文档化",
        "action": "把成功品类的课程方法论、获客动作、转化话术文档化",
        "result": "老师走不走不再是生死问题",
        "res": "选定1个供水塔品类试点内容资产化",
    })

    def block(title, color, emoji, items):
        html = f'<div class="b"><h3>{emoji} {title}</h3>'
        if not items:
            return html + '<div class="bx bgy">暂无</div></div>'
        rows = [[esc(i["name"]), esc(i["action"]), esc(i["result"]), esc(i["res"])] for i in items]
        html += tbl(["建议动作", "怎么做", "预期成果", "资源投入"], rows)
        return html + "</div>"

    out += block("加 · 加大投入", "bg", "＋", plus)
    out += block("减 · 收缩停止", "br", "－", minus)
    out += block("乘 · 复制放大", "by", "×", multi)
    out += block("除 · 去除结构障碍", "bo", "÷", div_)

    # 从命中规则生成补充
    out += '<div class="b"><h3>由规则引擎自动带出的优先动作</h3>'
    reds = [h for h in hits if h["level"] in ("red", "orange")][:15]
    rows = [[h["icon"] + " " + esc(h["id"]), esc(h["title"]), esc(h["action"])] for h in reds]
    out += tbl(["信号", "问题", "动作"], rows) + "</div>"
    return out + ft()


GENERATORS = {
    "S1": gen_s1, "S2": gen_s2, "S3": gen_s3, "S4": gen_s4, "S5": gen_s5,
    "S6": gen_s6, "S7": gen_s7, "S8": gen_s8, "S9": gen_s9, "S10": gen_s10,
}


def md_to_html(md: str) -> str:
    """Markdown 子集 → HTML（标题/列表/加粗/分隔线/段落），与其他报告同风格。"""
    out: List[str] = []
    in_list = False
    for line in md.splitlines():
        s = line.strip()
        if not s:
            if in_list:
                out.append("</ul>")
                in_list = False
            continue
        if s.startswith("### "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h3>{esc(s[4:])}</h3>")
        elif s.startswith("## "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h2>{esc(s[3:])}</h2>")
        elif s.startswith("# "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h1>{esc(s[2:])}</h1>")
        elif s.startswith("- ") or s.startswith("* "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            # 加粗 **text** → <b>
            item = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(s[2:]))
            out.append(f"<li>{item}</li>")
        elif s == "---":
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append("<hr style='border:0;border-top:1px solid #e5e5ea;margin:14px 0'>")
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            para = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(s))
            out.append(f"<p style='margin:6px 0'>{para}</p>")
    if in_list:
        out.append("</ul>")
    return "".join(out)


def gen_master(bu_name: str, ym: str, master_md: str, hits: List[Dict]) -> str:
    """经营分析总报告 — 卡片风格，纯内容无信号灯。"""
    out = hdr(bu_name, "MASTER", "经营分析总报告", ym)
    out += '<div class="b">' + md_to_html(master_md) + "</div>"
    return out + ft()
