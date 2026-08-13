# -*- coding: utf-8 -*-
"""DeepSeek 叙事层 v3：全模块框架驱动分析 + 并行调用 + 咬合验证 + Token追踪"""
from __future__ import annotations
import json
import threading
import time as time_mod
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional
import requests

from agent.config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL

# ═══════════════════════════════════════════
#  Token / 延迟追踪
# ═══════════════════════════════════════════
_stats_lock = threading.Lock()
_call_records: List[Dict[str, Any]] = []


def _reset_call_stats() -> None:
    with _stats_lock:
        _call_records.clear()


def _record_call(module: str, duration_ms: float, prompt_tokens: int,
                 completion_tokens: int, total_tokens: int) -> None:
    with _stats_lock:
        _call_records.append({
            "module": module,
            "duration_ms": round(duration_ms, 1),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
        })


def _get_call_summary() -> Dict[str, Any]:
    with _stats_lock:
        valid = [r for r in _call_records if r["total_tokens"] > 0]
        if not valid:
            return {"calls": 0, "total_tokens": 0, "total_duration_ms": 0, "details": []}
        return {
            "calls": len(valid),
            "total_tokens": sum(r["total_tokens"] for r in valid),
            "total_duration_ms": round(sum(r["duration_ms"] for r in valid), 1),
            "details": list(valid),
        }


# ═══════════════════════════════════════════
#  System Prompts
# ═══════════════════════════════════════════
SYSTEM_BASE = """你是高维学堂风格的经营透视分析师，专长是用「不是X，是Y」的因果链揭示经营真相。

## 角色定位
你是创始人/事业部的经营参谋，不是财务汇报者。你的价值在于：
- 把数据翻译成经营判断——数字只是证据，判断才是交付物
- 从现象挖到根因——不是「收入下降」，而是「收入下降的根因不是需求萎缩，而是获客效率衰减」
- 每个判断必须有对行动的指向——说「要优化」不如不说，说「把A从X调到Y」才有价值

## 写作铁律
1. **结论先行**：每段以判断句开头，数据随后作为论据。反面示例：「收入为100万」；正面示例：「收入已进入瓶颈期——近6月维持在100万±5%，增速归零」
2. **因果链句式**：多用「核心矛盾在于」「根因不是X而是Y」「表面看是A，实质是B」「如果X则Y，否则Z」
3. **量化可执行**：每个动作建议必须包含量化方向（如「将外部投放占比从70%降至50%」「在Q3前完成3个品类的横复路径设计」）
4. **严禁编造**：只使用用户提供的「事实与规则命中」中的数据。任何用户未提供的数据都是盲区，必须明确标注
5. **盲区诚实**：缺失数据处写「盲区：需要[具体数据名称]才能判断[什么问题]」
6. **短段落+要点**：每段不超过4行，用要点而非长段落。不要空话套话

## 输出结构（每个模块严格遵循）
```
## 总判断
[一句话总体评估，结论先行]

## 关键发现
- 发现1：用数据支撑的因果判断
- 发现2：...
（至少3条，每条不超过3行）

## 可执行动作
1. 动作1（带量化方向或时间节点）
2. 动作2（带量化方向或时间节点）
（至少3条）

## 盲区标注
- 缺失数据：XXX → 影响对YYY的判断
- 假设前提：XXX（若假设不成立则结论需要修正）
```

## 经营语境
- 主体：第四事业部 / 兴趣岛在线教育业务
- 业务模式：多品类课程交付，品类独立核算但共享用户池
- 核心张力：品类联邦制 vs 平台化运营、外部获客 vs 内部增长
"""

MODULE_PROMPTS = {
    "S1": """你是产品结构诊断专家。分析框架：
- 双轨模型：获客型（独立获客、独立需求）vs 深耕型（依赖老用户池、用户旅程后段）
- 五维评分：获客型(获客可行度30%+产品力20%+留存力25%+规模动量15%+利润贡献10%) / 深耕型(渗透力25%+留存力25%+价值拉升力20%+规模动量15%+反哺力15%)
- 供水塔：近5月累计净利最大的获客型正贡献品类——判定季节性vs结构性异常
- 获客边际利润 = 毛利率 - 外部获客成本率 ——负值为投放失效
- 孵化纪律：满12月+累亏>200万+月均为负 → 关停
- 利润集中度：Top3≥80%为生存级风险
诊断结构：1)总判断 2)双轨分类审视 3)获客型逐品类诊断 4)深耕型诊断 5)供水塔异常判断 6)孵化止损建议 7)可执行动作（加减乘除）8)待验证问题""",

    "S2": """你是客户/用户结构诊断专家。分析框架：
- 用户双轨：单品用户(只买1个品类) vs 生态用户(跨2+品类) —— 横复是升级唯一入口
- 一阶→二阶复购<40%为命门级流失
- 二阶后留存>50%为健康——问题在一阶运营而非二阶产品
- 横复三层价值：增收(LTV)+锁客(留存)+供血(低获客成本)
- 沉默用户池：一阶复购<30%意味着大量沉默用户，唤回率即使5%也是巨大增量
- LTV/CAC为盲区时诚实标注
诊断结构：1)总判断 2)一阶命门诊断 3)横向复购资产评估 4)沉默用户风险 5)可执行动作 6)数据盲区""",

    "S3": """你是渠道结构诊断专家。分析框架：
- 四大渠道模型：外部投放（信息流/搜索/垂媒）、内部导流（品类间推荐/班主任触达）、转介绍（用户裂变/口碑）、跨品类（横复自然溢出）
- 渠道ROI对比：外部获客成本率 vs 内部导流成本率 vs 转介绍成本率 vs 横复边际成本——用成本效率做排序，不是用规模做排序
- 渠道衰退检测（Intake Atrophy）：同一渠道近6月获客效率是否逐月衰减——CAC上升+转化率下降=渠道疲劳，不可逆时为结构性衰退
- 渠道依赖度：单一渠道获客占比>60%为高风险——不是该渠道强，是其他渠道弱
- 「不是渠道不行，是产品在渠道里不行」：区分渠道效率问题 vs 产品-渠道匹配问题。同一个品类在不同渠道的ROI差异>3倍时，问题在产品-渠道匹配而非渠道本身
- 渠道组合健康度：外部:内部:转介绍:横复的合理比例应随阶段演变——起步期外部主导，成长期内部+转介绍上升，成熟期横复应占新增30%+
诊断结构：1)总判断 2)渠道效率排名与ROI对比 3)渠道依赖风险诊断 4)渠道衰退预警 5)产品-渠道匹配分析 6)可执行动作 7)盲区标注""",

    "S4": """你是市场格局诊断专家。分析框架：
- 预算池竞争：用户的教育预算是固定的，第四事业部不是在和竞品争，是在和用户钱包里所有「自我提升」选项争——包括知识付费、线下培训、书籍、免费内容
- 护城河评估四维：品牌认知（用户是否主动搜索品牌词）、切换成本（用户离开的代价是什么）、网络效应（用户越多产品越好吗）、规模经济（规模扩大后单位成本是否下降）
- TAM估算逻辑：不做精确测算，做量级判断——当前营收在可触达市场中的渗透率是<5%（巨大空间）、5-20%（增长期）、还是>30%（需要新市场或新品类）
- 矛vs盾定位：矛型（进攻型——用获客效率撕开口子）vs 盾型（防守型——用留存率和横复率筑墙）。第四事业部的品类组合需要有矛有盾
- 「不是市场小，是我们在市场里的份额小」：判断品类上限 vs 当前渗透率之间的差距
- 竞对替代性：用户如果不选我们的产品，他们用什么满足需求——免费替代（B站/小红书教程）的威胁>收费竞品的威胁
诊断结构：1)总判断 2)预算池竞争格局 3)护城河逐维评估 4)品类级TAM判断 5)矛/盾定位建议 6)可执行动作 7)盲区标注""",

    "S5": """你是收入/利润结构诊断专家。分析框架：
- 半年度对比四期(24H2/25H1/25H2/26H1)：收入变化方向+净利率变化方向
- 「赚着缩」识别：收入大跌但净利率持平→会做减法，不会做加法
- 未完课/预付费幻觉：未完课>收入20%时，账面利润可能是纸面
- 利润破坏率：H3亏损/H1利润——健康<20%
- 三条增长路径边际成本差距：外部~40% vs 横复~2% vs 内部<5% vs 转介绍<3%
- 利润区迁移：近6月vs前6月，利润在往哪里走
诊断结构：1)总判断（防守+进攻双评估）2)增长堵塞本质诊断 3)利润质量分析 4)三条增长路径对比 5)可执行动作 6)待验证假设""",

    "S6": """你是成本/费用结构诊断专家。分析框架：
- 成本结构二分：固定成本（教研/产研/房租/固定薪酬——不随销量变化）vs 变动成本（获客投放/讲师分成/交付成本——随销量变化）。固定成本占比>40%为高杠杆结构——放量利润弹性大，缩量亏损加速快
- 盈亏平衡点（BEP）：用「固定成本/毛利率」估算——当前收入离BEP多远。BEP占比>80%为高危——轻微收入波动即转亏
- 预算错配检测：四象限分析——高利润密度低投入 vs 高投入低利润密度。预算是否在往利润密度最低的品类流动？
- 成本效率排名：单位收入消耗的成本（成本/收入）按品类排序——不是看绝对成本大小，是看成本效率
- 「不是成本高，是成本结构错」：区分绝对成本问题 vs 结构性成本问题——前者砍预算可解，后者需要改变业务模式
- 获客成本占比：外部获客成本/总成本 >30%为获客依赖型成本结构——增长质量低，停下来就缩
- 人效指标：人均收入、人均利润——人效下降+人数上升=组织肥胖
诊断结构：1)总判断 2)固定vs变动结构诊断 3)盈亏平衡安全边际 4)预算错配识别 5)品类成本效率排名 6)可执行动作 7)盲区标注""",

    "S7": """你是组织/人才结构诊断专家。分析框架：
- 联邦制双刃剑：品类独立核算+独立团队的联邦制在增长期有效（决策快、激励强、离用户近），但在横复期变为障碍——没有人对跨品类用户负责、品类间定价互搏、品牌建设无人买单
- 三个无人区（Three No-Man's-Lands）：
  1. 生态用户无人区：横复用户不属于任何单一品类，没有团队对他们的整体LTV负责——结果是谁都不管
  2. 跨品类定价无人区：同一用户在A品类看到的价格和B品类不一致——品类各自定价，伤害整体价格认知
  3. 品牌公共品无人区：品牌建设是公共品——所有品类受益但没人愿意出钱，结果品牌投入不足
- 讲师依赖度：单一讲师贡献>30%品类收入为高危依赖——不是讲师强，是品类弱。讲师离开=品类归零
- 班主任资产化程度：班主任是唯一跨品类触达用户的角色——是否从「服务执行者」升级为「用户经营责任人」决定了横复效率的上限
- 「不是人不够，是组织方式让人的能力出不来」：区分人力资源问题 vs 组织设计问题
诊断结构：1)总判断 2)联邦制利弊评估 3)三个无人区诊断 4)讲师依赖风险 5)班主任角色评估 6)可执行动作 7)盲区标注""",

    "S8": """你是供应链/交付结构诊断专家。分析框架：
- 讲师供应链：讲师从哪来（内部培养/外部签约/平台合作）→ 产能上限是多少 → 单讲师产能利用率。外部签约占比>60%时供应链脆弱——续约风险集中
- 内容复用率：同一课程内容是否在多品类/多渠道复用——复用率<20%说明每个品类都在「重新发明轮子」，内容生产成本被重复支付
- 交付质量信号：完课率、退费率、NPS（如有）——退费率>15%为质量红线。退费的根本因不是「用户不合适」，要追问是内容质量、预期管理、还是交付节奏问题
- 孵化效率：新品类从立项到盈亏平衡的周期——>12个月为低效，要么是选品问题，要么是孵化方法论缺失
- 「不是内容不够，是内容没有流动起来」：核心矛盾往往在内容资产的流动性，而非内容的绝对数量
- 交付成本阶梯：录播<直播<训练营<1v1——品类应采用与定价匹配的交付形态，高定价低交付形态=价值感不足，低定价高交付形态=亏损交付
诊断结构：1)总判断 2)讲师供应链稳定性 3)内容复用诊断 4)交付质量评估 5)孵化效率诊断 6)可执行动作 7)盲区标注""",

    "S9": """你是资产/资金结构诊断专家。分析框架：
- 四层资产弱点诊断：
  1. 现金层：账面现金 vs 预收账款——预收不是真实资产，是负债。预收/现金>50%时，现金流是纸面繁荣
  2. 应收层：应收账款周转天数——在线教育应收账款应极少，>30天说明渠道或B端业务有回款风险
  3. 内容资产层：课程/IP/内容库——账面可能为零，但实质是最核心的资产。计量盲区不等于价值盲区
  4. 人力资产层：讲师/班主任/运营团队的隐性价值——无账面计量，但离开时损失巨大
- 预付费现金流幻觉：预收款是用户暂存的钱，不是赚到的钱。未完课负债/现金>40%时，账面利润严重失真——钱已花掉，课还没交付
- 班主任体系作为隐藏资产：班主任积累的用户关系、信任、触达能力——无账面价值但是横复的基础设施。这个资产在被使用还是在被闲置？
- 跨品类销售网络：品类间的用户导流能力是网络型资产——品类越多、导流越强、资产价值指数增长。但这个网络现在是被动形成还是主动设计的？
- 「不是没钱，是钱的归属和时间错配」：区分资金短缺问题 vs 资金配置/时间错配问题
- 资产回报率（如有）：利润/实际投入资产——和理财产品比，做这个业务是否创造了超额回报
诊断结构：1)总判断 2)四层资产逐层诊断 3)预付费幻觉检验 4)隐藏资产评估 5)资金配置效率 6)可执行动作 7)盲区标注""",

    "S10": """你是业务组合诊断专家。分析框架：
- H1核心盘（营收>200&净利>50）——现金牛在成长、持平还是衰退？
- H2增长盘（净利>0但营收不达标）——引擎在转但没人踩油门？
- H3资产/孵化盘（净利≤0）——不能用利润考核，正确指标是信号验证
- 利润破坏率=H3亏损/H1利润——>20%为风险
- 业务组合健康度：H1需要有接班人(H2)，H3需要止损纪律
- 总指向：守住供水塔→产品化横复→激活内部渠道→建设品牌/IP/客户资产
诊断结构：1)总判断 2)三层现状 3)组合健康度 4)增长路径与资源分配 5)可执行动作""",
}

# 咬合验证 prompt
CROSS_VALIDATION_PROMPT = """你是经营分析咬合验证专家。输入S1-S10各模块的核心结论，输出：
1. **跨模块矛盾**：哪些结论互相矛盾——例如S1说某品类衰退但S3说它获客效率提升
2. **一致性信号**：多个模块指向同一根因——例如S2/S3/S6都指向"外部获客依赖"
3. **盲区交汇**：哪些盲区在多个模块出现——说明数据优先级
4. **叙事优先级**：3个最值得创始人讨论的核心问题（从28问中筛出）

输出简洁，每个发现不超过3行，带具体模块引用。"""


def chat(messages: List[Dict[str, str]], temperature: float = 0.3,
         max_tokens: int = 2000) -> Optional[str]:
    """调用 DeepSeek API，带3次重试+指数退避，自动记录token和延迟。"""
    if not DEEPSEEK_API_KEY:
        return None
    url = DEEPSEEK_BASE_URL.rstrip("/") + "/chat/completions"
    payload = {
        "model": DEEPSEEK_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    headers = {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
    }
    for attempt in range(3):
        t0 = time_mod.perf_counter()
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=120)
            r.raise_for_status()
            data = r.json()
            elapsed_ms = (time_mod.perf_counter() - t0) * 1000
            content = data["choices"][0]["message"]["content"].strip()

            # Token 追踪
            usage = data.get("usage", {})
            _record_call(
                module="_chat",
                duration_ms=elapsed_ms,
                prompt_tokens=usage.get("prompt_tokens", 0),
                completion_tokens=usage.get("completion_tokens", 0),
                total_tokens=usage.get("total_tokens", 0),
            )
            return content
        except Exception as e:
            elapsed_ms = (time_mod.perf_counter() - t0) * 1000
            _record_call(
                module=f"_chat_err_attempt{attempt + 1}",
                duration_ms=elapsed_ms,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
            )
            if attempt == 2:
                return f"[LLM不可用: {e}]"
            time_mod.sleep(2 ** attempt)
    return None


def _pack_facts(facts: Dict[str, Any], hits: List[Dict[str, Any]], module: str) -> str:
    bu = facts.get("bu", {})
    cats = []
    for c in facts.get("cats", [])[:12]:
        cats.append({
            "n": c.get("n"), "tk": c.get("tk"), "rev": round(c.get("rev", 0), 1),
            "np": round(c.get("np", 0), 1), "gp_r": c.get("gp_r"), "ext_r": c.get("ext_r"),
            "acq_margin": c.get("acq_margin"), "r1": round(c.get("r1", 0) or 0, 1),
            "rate": c.get("rate"), "rev_mom": c.get("rev_mom"), "margin_diag": c.get("margin_diag"),
            "int_r": c.get("int_r"), "rev_share": c.get("rev_share"),
        })
    module_hits = [h for h in hits if h.get("module") == module or module == "ALL"]
    payload = {
        "bu": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in bu.items()},
        "water_tower": None if not facts.get("water_tower") else {
            "n": facts["water_tower"].get("n"),
            "rev": facts["water_tower"].get("rev"),
            "np": facts["water_tower"].get("np"),
            "rev_mom": facts["water_tower"].get("rev_mom"),
            "cum_np5": facts["water_tower"].get("cum_np5"),
        },
        "top3_profit_share": facts.get("top3_profit_share"),
        "half": facts.get("half"),
        "cats_top": cats,
        "acq_cats": [c.get("n") for c in facts.get("acq_cats", [])],
        "deep_cats": [c.get("n") for c in facts.get("deep_cats", [])],
        "H1": [c.get("n") for c in facts.get("H1", [])],
        "H2": [c.get("n") for c in facts.get("H2", [])],
        "H3": [c.get("n") for c in facts.get("H3", [])],
        "incubate": facts.get("incubate", [])[:8],
        "cross": {
            "total": facts.get("cross", {}).get("total"),
            "converted": facts.get("cross", {}).get("converted"),
            "by_pair_top": (facts.get("cross", {}).get("by_pair") or [])[:8],
            "by_push_top": (facts.get("cross", {}).get("by_push") or [])[:8],
        },
        "hits": [{
            "id": h.get("id"), "title": h.get("title"), "level": h.get("level"),
            "evidence": h.get("evidence"), "action": h.get("action"),
        } for h in module_hits[:20]],
    }
    return json.dumps(payload, ensure_ascii=False)


def narrative_module(module: str, title: str, facts: Dict[str, Any],
                     hits: List[Dict[str, Any]]) -> str:
    mod_prompt = MODULE_PROMPTS.get(module, SYSTEM_BASE)
    system = SYSTEM_BASE + "\n\n" + mod_prompt

    user = f"""请为【{module} {title}】写经营透视诊断叙事。
按上述分析框架逐项展开，保持「不是X是Y」因果链句式。
事实与规则命中如下：
{_pack_facts(facts, hits, module)}
"""
    out = chat([
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ], max_tokens=2500)
    if not out or out.startswith("[LLM不可用"):
        return _fallback_module(module, facts, hits)
    return out


def narrative_all_parallel(facts: Dict[str, Any], hits: List[Dict[str, Any]],
                           modules: List[str] = None) -> Dict[str, str]:
    """并行调用多个模块的LLM叙事，返回结果并报告token用量。"""
    from agent.pipeline import MODULE_TITLES
    if modules is None:
        modules = ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9", "S10"]

    _reset_call_stats()
    t0 = time_mod.perf_counter()
    results = {}

    def _do(sid):
        try:
            return sid, narrative_module(sid, MODULE_TITLES.get(sid, sid), facts, hits)
        except Exception as e:
            return sid, f"[{sid} LLM 失败: {e}]"

    with ThreadPoolExecutor(max_workers=5) as ex:
        futures = {ex.submit(_do, sid): sid for sid in modules}
        for fu in as_completed(futures):
            sid, text = fu.result()
            results[sid] = text

    total_elapsed_ms = (time_mod.perf_counter() - t0) * 1000
    summary = _get_call_summary()
    print(f"[Narrative] 并行完成 {len(modules)} 模块，"
          f"耗时 {total_elapsed_ms / 1000:.1f}s，"
          f"API调用 {summary['calls']} 次，"
          f"总Token {summary['total_tokens']}，"
          f"API耗时 {summary['total_duration_ms'] / 1000:.1f}s")
    return results


def narrative_cross_validation(facts: Dict[str, Any], hits: List[Dict[str, Any]],
                               narrations: Dict[str, str]) -> str:
    """咬合验证：输入各模块结论，输出跨模块矛盾与一致性"""
    # 提取各模块核心结论
    summaries = {}
    for sid, text in narrations.items():
        if text and len(text) > 10 and not text.startswith("["):
            # 取前300字作为摘要
            summaries[sid] = text[:300]

    user = f"""各模块核心结论摘要：
{json.dumps(summaries, ensure_ascii=False, indent=1)}

信号灯总览：
{json.dumps([{"module":h.get("module"),"id":h.get("id"),"level":h.get("level"),"title":h.get("title")} for h in hits], ensure_ascii=False, indent=1)}

请按咬合验证框架输出诊断。"""

    out = chat([
        {"role": "system", "content": SYSTEM_BASE + "\n\n" + CROSS_VALIDATION_PROMPT},
        {"role": "user", "content": user},
    ], max_tokens=2000)
    if not out or out.startswith("[LLM不可用"):
        return _fallback_cross(hits)
    return out


def narrative_master(facts: Dict[str, Any], hits: List[Dict[str, Any]],
                     narrations: Dict[str, str] = None) -> str:
    """经营分析总报告"""
    cross_val = ""
    if narrations and len(narrations) >= 4:
        try:
            cross_val = narrative_cross_validation(facts, hits, narrations)
        except Exception:
            pass

    user = f"""请写一份《经营分析总报告》核心洞察（对标兴趣岛第四事业部经营分析报告H1风格）。
必须包含：
- 三个核心洞察：双轨产品 / 从品类到用户 / 从品类时代到平台时代
- H1守住 / H2接住 / H3种下 作战地图
- 10条关键数据信号（红黄绿）
- 加减乘除动作总表（各至少2条）
- 北极星指标建议（止血期→第二曲线期→用户运营期）

{'咬合验证前置结论：' + cross_val if cross_val else ''}

只用下列事实：
{_pack_facts(facts, hits, "ALL")}
"""
    out = chat([
        {"role": "system", "content": SYSTEM_BASE},
        {"role": "user", "content": user},
    ], max_tokens=3000)
    if not out or out.startswith("[LLM不可用"):
        return _fallback_master(facts, hits, cross_val)
    return out


def narrative_opportunities(facts: Dict[str, Any], hits: List[Dict[str, Any]]) -> str:
    user = f"""基于事实，生成「机会池」5-6条机会（P0/P1/P2）。
每条包含：标题、优先级、未来价值、为什么是现在、凭什么是我们、建议下一步。
事实：
{_pack_facts(facts, hits, "ALL")}
"""
    out = chat([
        {"role": "system", "content": SYSTEM_BASE},
        {"role": "user", "content": user},
    ])
    if not out or out.startswith("[LLM不可用"):
        return _fallback_opps(facts)
    return out


# ═══════════════════ Fallback（规则引擎版） ═══════════════════
def _fallback_module(module: str, facts: Dict, hits: List[Dict]) -> str:
    hs = [h for h in hits if h.get("module") == module]
    lines = [f"## {module} 诊断（规则引擎版）", ""]
    if not hs:
        lines.append("本模块暂无强信号，或关键数据为盲区。")
        return "\n".join(lines)
    reds = sum(1 for h in hs if h["level"] == "red")
    oranges = sum(1 for h in hs if h["level"] == "orange")
    lines.append(f"**总判**：本模块命中 {len(hs)} 条信号（🔴{reds} 🟠{oranges}），核心矛盾需要进一步验证。")
    lines.append("")
    lines.append("### 关键发现")
    for h in hs[:10]:
        lines.append(f"- {h.get('icon','')} **{h.get('title')}**：{h.get('evidence')}")
    lines.append("")
    lines.append("### 建议动作")
    for h in hs[:6]:
        lines.append(f"- {h.get('action')}")
    return "\n".join(lines)


def _fallback_master(facts: Dict, hits: List[Dict], cross_val: str = "") -> str:
    bu = facts.get("bu", {})
    water = facts.get("water_tower") or {}
    reds = sum(1 for h in hits if h["level"] == "red")
    oranges = sum(1 for h in hits if h["level"] == "orange")

    lines = [f"""## 经营透视总报告（规则引擎版）

### 一句话
收入 {bu.get('rev',0):.0f} 万、净利率 {bu.get('rate',0):.1f}%：利润结构仍可守，增长路径需要被重新设计。

### 信号总览
共命中 {len(hits)} 条规则（🔴{reds} 🟠{oranges}）。

### 洞察一：双轨经营
获客型与深耕型不能用同一套KPI。供水塔候选：{water.get('n','未知')}（近5月累计净利{water.get('cum_np5','-')}万）。

### 洞察二：从品类到用户
横复是单品用户升级生态用户的入口；若只有品类P&L，没有人会对生态用户负责。

### 洞察三：从品类时代到平台时代
联邦制在增长期有效，在横复期会变成障碍。需要内部计价、共享KPI、品牌公共品预算。

### 北极星指标建议
- 止血期：月活品类用户数（先止血再增长）
- 第二曲线期：横复月活占比（内部渠道成长标志）
- 用户运营期：人均消费品类数（生态用户深度指标）
"""]

    if cross_val and not cross_val.startswith("["):
        lines.append(f"\n### 咬合验证\n{cross_val}")

    return "\n".join(lines)


def _fallback_opps(facts: Dict) -> str:
    deep = [c.get("n") for c in facts.get("deep_cats", [])[:2]]
    cross = facts.get("cross", {})
    return f"""## 机会池（规则引擎版）

1. **P0 横复产品化**：把{cross.get('total', 'N/A')}条自然横复变成设计旅程。边际成本~2% vs 外部~40%。
2. **P0 供水塔防守与验证**：季节性vs结构性——2周内完成判断。
3. **P1 深耕型放量**：{', '.join(deep) or '深耕品类'} 有限外放+内部导流。
4. **P1 预算重排**：负边际品类停扩，预算流向高利润密度品类。
5. **P2 变美/运动通卡**：锁客产品试验——从单课到关系。
6. **P2 班主任资产化**：跨品类触达能力产品化。
"""


def _fallback_cross(hits: List[Dict]) -> str:
    red_modules = set(h["module"] for h in hits if h["level"] == "red")
    lines = ["## 咬合验证（规则引擎版）", ""]
    if len(red_modules) >= 3:
        lines.append(f"**跨模块红灯**：{', '.join(sorted(red_modules)[:5])} 同时亮红灯——存在结构性而非局部性问题。")
    lines.append("**一致性方向**：多信号指向「获客依赖+产品结构脆弱+组织协同缺失」三件套。")
    lines.append("**数据优先级**：客户ID级数据 > 竞品投放数据 > 内容消耗数据。")
    lines.append("**3个核心问题**：")
    lines.append("1. 供水塔5月异常是季节性还是结构性？——决定防守还是进攻")
    lines.append("2. 横复产品化的第一条链路选哪个？——决定内部增长引擎效率")
    lines.append("3. 组织上愿不愿意设内部计价+共享KPI？——决定从品类时代迈入平台时代的速度")
    return "\n".join(lines)
