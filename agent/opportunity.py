# -*- coding: utf-8 -*-
"""机会池 + 关键战役（对标高维 Web 第7/8步）"""
from __future__ import annotations
from typing import Any, Dict, List


def build_opportunities(facts: Dict[str, Any], hits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    water = facts.get("water_tower") or {}
    deep = facts.get("deep_cats") or []
    bad = [c for c in facts.get("cats", []) if c.get("acq_margin", 0) < 0 and c.get("ext", 0) > 50]
    cross = facts.get("cross") or {}
    opps = []

    opps.append({
        "id": "O1", "priority": "P0",
        "title": "横复产品化：把自然升级变成可运营系统",
        "future": "单品用户→生态用户的LTV可提升3-5倍，且几乎零外部获客成本",
        "why_now": f"横向已发生{cross.get('total', 0)}次记录级流转，但组织仍按品类P&L考核，没人推动升级",
        "why_us": "多品类矩阵+班主任体系已具备跨品类触达能力，缺的是制度和产品化路径",
        "next": "选1条主链路（如瑜伽→逆龄）试点：打标、话术、内部计价、周复盘",
    })
    if water:
        opps.append({
            "id": "O2", "priority": "P0",
            "title": f"供水塔防守与验证：{water.get('n')}",
            "future": "守住内部获客池源头，避免深耕型全面断流",
            "why_now": f"最新营收{water.get('rev',0):.0f}万、净利{water.get('np',0):.0f}万，环比{water.get('rev_mom',0):.0f}%",
            "why_us": "它不只是金牛，还是生态用户池进水口",
            "next": "2周内完成季节性vs结构性判定；设获客成本与一阶复购双红线",
        })
    if deep:
        names = "、".join(c.get("n", "") for c in deep[:2])
        dens = 0
        if deep:
            dens = sum(c.get("np", 0) for c in deep) / max(sum(c.get("rev", 0) for c in deep), 1) * 100
        opps.append({
            "id": "O3", "priority": "P1",
            "title": f"深耕型有限放量：{names}",
            "future": f"深耕型利润密度约{dens:.1f}%，是更健康的利润模型，但体量仍小",
            "why_now": "若只优化获客型外投，最多改善利润率几个点；改变收入趋势的力量在新链路",
            "why_us": "已有内部获客基础与后端复购健康度，不需要从零冷启动",
            "next": "外放设回撤线；预算优先来自负边际品类收缩",
        })
    if bad:
        opps.append({
            "id": "O4", "priority": "P1",
            "title": "负边际投放止损与预算重排",
            "future": "同样花费换更高利润，停止越投越亏",
            "why_now": "高投放负边际品类：" + "、".join(c.get("n","") for c in bad[:3]),
            "why_us": "有清晰的获客边际利润口径，可按品类重排预算",
            "next": "建立日报红线：获客边际<0停扩；月度预算会改用边际排序",
        })
    opps.append({
        "id": "O5", "priority": "P2",
        "title": "变美/运动通卡（锁客产品）试验",
        "future": "从单课销售升级为关系锁定，提升续费与跨品类消费",
        "why_now": "多品类同属40+女性变美健康需求带，隐藏一致性高",
        "why_us": "品类矩阵完整，缺的是前端订阅型融合产品",
        "next": "小范围会员权益卡试点，先做前端订阅而非只做后端高阶通行",
    })
    opps.append({
        "id": "O6", "priority": "P2",
        "title": "班主任资产化 + 客户数据打通",
        "future": "把平台唯一较强的组织资产产品化，支撑用户视角经营",
        "why_now": "联邦制留下生态用户无人区；沉默用户无法被品类P&L认领",
        "why_us": "班主任体系已在服务现场，补数据与KPI即可放大",
        "next": "客户ID级横复标签 + 班主任横复引导KPI试点",
    })
    return opps


def build_campaigns(facts: Dict[str, Any], opps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    water = (facts.get("water_tower") or {}).get("n", "核心获客品类")
    campaigns = [
        {
            "id": "C1",
            "name": "战役一：守塔",
            "dao": f"守住{water}与东方养正构成的核心利润盘",
            "fa": "验证5月异常；获客成本不反弹；副老师备份",
            "shu": "双周经营复盘 + 红线看板（外获客率/一阶复购/净利）",
            "qi": "品类P&L周报、投放日报、老师产能表",
            "linked_opp": "O2",
        },
        {
            "id": "C2",
            "name": "战役二：横复引擎",
            "dao": "把用户资产从单品规模迁移到跨品类LTV",
            "fa": "一条主链路产品化 + 内部计价 + 班主任KPI",
            "shu": "选瑜伽→逆龄/驻颜试点，周转化漏斗",
            "qi": "横向流转表、内部结算规则一页纸、话术包",
            "linked_opp": "O1",
        },
        {
            "id": "C3",
            "name": "战役三：止损重排",
            "dao": "去掉结构失血，让预算流向会赚钱的地方",
            "fa": "负边际停扩；孵化品委员会规则强制复核",
            "shu": "预算会改排序键=获客边际利润；孵化6条关停规则上会",
            "qi": "品类获客边际表、孵化损益清单",
            "linked_opp": "O4",
        },
    ]
    return campaigns


def render_opportunity_html(bu_name: str, ym: str, opps: List[Dict], campaigns: List[Dict], llm_text: str = "") -> str:
    from agent.reports import CSS, esc, hdr, ft, tbl
    out = hdr(bu_name, "OPP", "机会扫描 · 机会池", ym)
    if llm_text:
        out += f'<div class="b"><h3>AI 机会叙事</h3><pre style="white-space:pre-wrap;font-family:inherit;font-size:13px">{esc(llm_text)}</pre></div>'
    rows = []
    for o in opps:
        rows.append([
            o["priority"], esc(o["title"]),
            esc(o["future"]), esc(o["why_now"]), esc(o["why_us"]), esc(o["next"])
        ])
    out += '<div class="b"><h3>机会池</h3>'
    out += tbl(["优先级", "机会", "未来价值", "为什么是现在", "凭什么是我们", "下一步"], rows)
    out += "</div>"

    out += '<div class="b"><h3>关键战役（道法术器）</h3>'
    for c in campaigns:
        out += (
            f'<div class="bx by"><strong>{esc(c["name"])}</strong> · 关联机会 {esc(c.get("linked_opp",""))}<br>'
            f'<b>道</b>：{esc(c["dao"])}<br>'
            f'<b>法</b>：{esc(c["fa"])}<br>'
            f'<b>术</b>：{esc(c["shu"])}<br>'
            f'<b>器</b>：{esc(c["qi"])}</div>'
        )
    out += "</div>"
    return out + ft()
