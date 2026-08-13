# -*- coding: utf-8 -*-
"""S-D-R 框架 LLM 多代理规则评估器（164 规则）。

接口（与 agent/rules.py 旧 scan_rules 同签名，可直接替换）：
    from agent.sdr_evaluator import scan_rules
    hits = scan_rules(facts, target=25.0, consultation_answers=None)

评估策略（三轮分层）：
1. 加载 agent/config/sdr_rules.json（S → D → R 三层结构）
2. 构建 facts 摘要（每 S 模块 ≤2000 字符，覆盖 bu/cats top10/trend/供水塔/孵化/横复/既有命中）
3. 第一轮 T1（主链规则，59 条）：按 D 节点分组，一个 D 一次 LLM 调用，
   ThreadPoolExecutor(max_workers=8) 并行
4. 第二轮 T2（条件规则，82 条）：第一轮该 D 出现 red/orange 的 → 第二次 LLM 调用
   评估该 D 的 T2；另有 trigger=conditional 且无 T1 规则的 D（S7/S9）→ 附触发说明评估；
   其余 D 的 T2 不触发、不产出（条件规则）
5. T3（补证研究，23 条）：不调 LLM，直接产出 gray「待补证研究」命中
6. H 依赖规则（source 含 "H"）：无会诊答案 → gray「待会诊」命中；有答案 → 进入 LLM 判定
7. 链式逻辑：同一调用内按链顺序逐条判定，前序 fail 后其余规则 pre_blocked（gray）
8. DEEPSEEK_API_KEY 为空或全部 LLM 调用失败 → RuntimeError("LLM评估不可用")，
   供 agent/rules.py 包装层捕获后回退旧逻辑

调试开关：
- SDR_LIMIT_D 环境变量（如 "S1.D1.2"，支持逗号分隔多个 D，或模块级 "S1"），
  只评估指定 D 节点，用于冒烟测试
"""
from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import partial
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

from agent.config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL

# ═══════════════════════════════════════════════
#  常量
# ═══════════════════════════════════════════════
RULES_PATH = Path(__file__).resolve().parent / "config" / "sdr_rules.json"

SYSTEM_PROMPT = "你是经营规则校验专家。基于给定经营数据和规则定义，逐条判定。只输出JSON，不要解释。"

ICONS = {"red": "🔴", "orange": "🟠", "yellow": "🟡", "green": "🟢", "gray": "⚪"}

VERDICTS = ("pass", "fail", "data_gap", "pre_blocked")
LEVELS = ("red", "orange", "yellow", "green", "gray")
LEVEL_BY_VERDICT = {"pass": "green", "fail": "orange", "data_gap": "gray", "pre_blocked": "gray"}

LLM_TEMPERATURE = 0.2
LLM_MAX_TOKENS = 2000
LLM_TIMEOUT = 90
LLM_ATTEMPTS = 3          # 1 次初试 + 2 次重试（针对 JSON 解析失败）
MAX_WORKERS = 8
SUMMARY_CHARS = 2000
ANSWERS_CHARS = 1500

_rules_cache: Dict[str, Any] | None = None


# ═══════════════════════════════════════════════
#  规则加载
# ═══════════════════════════════════════════════
def _load_rules() -> Dict[str, Any]:
    """加载 agent/config/sdr_rules.json（带模块级缓存）。文件缺失时抛 RuntimeError，
    由上层包装（agent/rules.py）捕获后回退旧规则引擎。"""
    global _rules_cache
    if _rules_cache is None:
        if not RULES_PATH.exists():
            raise RuntimeError(f"LLM评估不可用：规则文件不存在 {RULES_PATH}")
        with open(RULES_PATH, "r", encoding="utf-8") as fh:
            _rules_cache = json.load(fh)
    return _rules_cache


def _limit_filter() -> Optional[set]:
    """解析 SDR_LIMIT_D 环境变量：逗号分隔的 D 节点（"S1.D1.2"）或模块（"S1"）。"""
    raw = os.getenv("SDR_LIMIT_D", "").strip()
    if not raw:
        return None
    return {x.strip() for x in raw.split(",") if x.strip()}


def _is_h(rule: Dict[str, Any]) -> bool:
    """H 依赖规则：source 字段含 "H"（如 "H1"/"X/H"），判定依赖会诊答案。"""
    return "H" in str(rule.get("source", "") or "")


def _tier(rule: Dict[str, Any]) -> str:
    """归一化规则层级：未知层级一律按 T3（不调 LLM，gray 补证）处理，避免静默丢弃。"""
    t = str(rule.get("tier", "T3")).upper()
    return t if t in ("T1", "T2") else "T3"


def _sort_by_chain(rules: List[Dict[str, Any]], chain_str: str) -> List[Dict[str, Any]]:
    """按链顺序排列规则：chain 中的 rid 在前，不在 chain 中的保持文件顺序殿后。"""
    order = [x.strip() for x in (chain_str or "").split("→") if x.strip()]
    pos = {rid: i for i, rid in enumerate(order)}

    def key(i_r):
        i, r = i_r
        return pos.get(r.get("rid", ""), len(order) + i)

    valid = [r for r in rules if isinstance(r, dict)]
    return [r for _, r in sorted(enumerate(valid), key=key)]


# ═══════════════════════════════════════════════
#  facts 摘要与会诊答案
# ═══════════════════════════════════════════════
CAT_KEYS = ["n", "tk", "rev", "np", "rev_share", "np_share_pos", "rev_mom",
            "gp_r", "ext_r", "acq_margin", "r1", "int_r", "rate"]


def _compact(d: Dict[str, Any], keys: List[str]) -> str:
    parts = []
    for k in keys:
        v = d.get(k)
        if v is None:
            continue
        if isinstance(v, float):
            v = round(v, 1)
        parts.append(f"{k}={v}")
    return " ".join(parts)


def _build_facts_summary(facts: Dict[str, Any], target: float) -> str:
    """构建紧凑经营数据摘要（≤2000 字符），供每个 D 节点的 LLM 提示词复用。"""
    lines: List[str] = []
    bu = facts.get("bu") or {}
    lines.append("BU: " + json.dumps(bu, ensure_ascii=False, default=str)[:300])
    meta = facts.get("meta") or {}
    n_cats = len(facts.get("cats") or [])
    lines.append(f"目标净利率: {target}% | 最新月份: {meta.get('latest_ym', '')} | 品类数: {n_cats}")
    cats = facts.get("cats") or []
    if cats:
        lines.append("品类TOP10:")
        for c in cats[:10]:
            lines.append("- " + _compact(c, CAT_KEYS))
    trend = facts.get("trend") or []
    if trend:
        lines.append("整体趋势(近6月): " + json.dumps(trend[-6:], ensure_ascii=False, default=str)[:400])
    water = facts.get("water_tower")
    if water:
        lines.append("供水塔: " + _compact(water, ["n", "tk", "rev", "np", "rev_mom", "cum_np5", "cum_rev5", "gp_r"]))
    if facts.get("top3_profit_share"):
        lines.append(f"前3品类利润集中度: {facts['top3_profit_share']}%")
    half = facts.get("half") or {}
    if half:
        lines.append("半年度对比: " + json.dumps(half, ensure_ascii=False, default=str)[:300])
    h_counts = {k: len(facts.get(k) or []) for k in ("H1", "H2", "H3")}
    lines.append(f"供血层级品类数: H1={h_counts['H1']} H2={h_counts['H2']} H3={h_counts['H3']}")
    incubate = facts.get("incubate") or []
    if incubate:
        lines.append("孵化品类: " + json.dumps(incubate[:5], ensure_ascii=False, default=str)[:300])
    cross = facts.get("cross") or {}
    if cross:
        lines.append("横复数据: " + json.dumps(cross, ensure_ascii=False, default=str)[:300])
    hits = facts.get("hits") or []
    if hits:
        brief = [f"{h.get('id')}:{h.get('level')}:{h.get('title')}" for h in hits[:10]]
        lines.append("既有规则命中: " + "；".join(brief))
    return "\n".join(lines)[:SUMMARY_CHARS]


def _fmt_answers(answers: Optional[Dict[str, Any]]) -> str:
    """会诊答案格式化为提示词文本（≤1500 字符）。"""
    if not answers:
        return "未提供"
    parts = []
    for k, v in answers.items():
        if isinstance(v, (dict, list)):
            v = json.dumps(v, ensure_ascii=False, default=str)
        parts.append(f"{k}: {v}")
    return "\n".join(parts)[:ANSWERS_CHARS]


# ═══════════════════════════════════════════════
#  LLM 调用与 JSON 解析
# ═══════════════════════════════════════════════
def _call_llm(messages: List[Dict[str, str]]) -> tuple:
    """调用 DeepSeek chat/completions。返回 (ok, content, err)。"""
    url = DEEPSEEK_BASE_URL.rstrip("/") + "/chat/completions"
    payload = {
        "model": DEEPSEEK_MODEL,
        "messages": messages,
        "temperature": LLM_TEMPERATURE,
        "max_tokens": LLM_MAX_TOKENS,
    }
    headers = {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
    }
    try:
        r = requests.post(url, headers=headers, json=payload, timeout=LLM_TIMEOUT)
        r.raise_for_status()
        content = (r.json().get("choices") or [{}])[0].get("message", {}).get("content", "")
        return True, content or "", ""
    except Exception as e:
        return False, "", str(e)


def _parse_llm_json(content: str) -> Optional[Dict[str, Any]]:
    """解析 LLM 输出 JSON：先剥 markdown 围栏，再整体解析，最后退化为括号配平截取。"""
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    start = text.find("{")
    if start >= 0:
        depth = 0
        for i in range(start, len(text)):
            ch = text[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except Exception:
                        break
    return None


def _normalize_results(parsed: Optional[Dict[str, Any]],
                       rules_sorted: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把 LLM 输出归一化为逐规则判定；缺失/非法字段用安全默认值补齐。"""
    raw = []
    if isinstance(parsed, dict):
        raw = parsed.get("rules", [])
    elif isinstance(parsed, list):
        raw = parsed
    if not isinstance(raw, list):
        raw = []
    by_rid = {item.get("rid"): item for item in raw if isinstance(item, dict) and item.get("rid")}
    out: List[Dict[str, Any]] = []
    for rule in rules_sorted:
        rid = rule.get("rid", "")
        item = by_rid.get(rid)
        if not item:
            out.append({"rid": rid, "verdict": "data_gap", "level": "gray",
                        "evidence": "LLM未输出该规则判定", "action": "重跑评估"})
            continue
        verdict = item.get("verdict", "data_gap")
        if verdict not in VERDICTS:
            verdict = "data_gap"
        level = item.get("level", "")
        # verdict→level 强制映射：fail 的严重度（red/orange）交由 LLM 判断，其余固定
        if verdict == "pass":
            level = "green"
        elif verdict in ("data_gap", "pre_blocked"):
            level = "gray"
        elif verdict == "fail":
            level = level if level in ("red", "orange") else "orange"
        out.append({
            "rid": rid,
            "verdict": verdict,
            "level": level,
            "evidence": str(item.get("evidence", ""))[:500],
            "action": str(item.get("action", ""))[:300],
        })
    return out


def _apply_chain_blocking(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """链式逻辑：同一调用内按链顺序，前序 fail 后其余规则强制 pre_blocked（gray）。"""
    blocked = False
    for r in results:
        if blocked:
            r["verdict"] = "pre_blocked"
            r["level"] = "gray"
            r["evidence"] = "前置规则未满足"
            r["action"] = "待前置规则修复后评估"
        elif r["verdict"] == "fail":
            blocked = True
    return results


def _failure_results(rules_sorted: List[Dict[str, Any]], err: str) -> List[Dict[str, Any]]:
    """该 D 节点全部重试失败时的降级结果：每规则一条 gray 命中。"""
    return [{"rid": r.get("rid", ""), "verdict": "data_gap", "level": "gray",
             "evidence": f"评估失败：{err}", "action": "重跑评估或人工复核"}
            for r in rules_sorted]


# ═══════════════════════════════════════════════
#  提示词构建与单 D 节点评估
# ═══════════════════════════════════════════════
def _build_prompt(s_label: str, d_node: Dict[str, Any],
                  rules_sorted: List[Dict[str, Any]], facts_summary: str,
                  answers_text: str, target: float, round1_text: str = "") -> str:
    lines = [
        f"S模块: {s_label}",
        f"D判断: {d_node.get('label', '')} — {d_node.get('judgment', '')}",
        f"规则链: {d_node.get('chain', '')}",
        "规则定义:",
    ]
    for r in rules_sorted:
        lines.append(
            f"- {r.get('rid', '')}（{r.get('role', '')}，{r.get('tier_label', '')}）："
            f"检查问题={r.get('question', '')}；判断逻辑={r.get('logic', '')}；"
            f"最低证据={r.get('evidence_req', '')}；边界={r.get('boundary', '')}")
    if round1_text:
        lines.append(round1_text)
    lines += [
        "经营数据:",
        facts_summary,
        "会诊答案:",
        answers_text,
        "输出JSON:",
        '{"rules":[{"rid":"S1-R04","verdict":"pass|fail|data_gap|pre_blocked",'
        '"level":"red|orange|yellow|green|gray","evidence":"基于数据的判断依据",'
        '"action":"建议动作（仅判断，不越过动作边界）"}]}',
    ]
    return "\n".join(lines)


def _eval_d_node(sid: str, s_label: str, ckey: str, d_node: Dict[str, Any],
                 rules_sorted: List[Dict[str, Any]], facts_summary: str,
                 answers_text: str, target: float, round1_text: str = "") -> tuple:
    """对单个 D 节点执行一次 LLM 链式评估（最多 3 次尝试，解析失败自动重试）。

    Returns: (results, http_ok)
      - results: 每规则的判定列表；全部失败时为 gray「评估失败」降级结果（不返回 None）
      - http_ok: 是否至少一次 HTTP 调用成功（用于全局离线判定）
    """
    prompt = _build_prompt(s_label, d_node, rules_sorted, facts_summary,
                           answers_text, target, round1_text)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    http_ok_any = False
    last_err = "LLM调用失败"
    for attempt in range(LLM_ATTEMPTS):
        ok, content, err = _call_llm(messages)
        if not ok:
            last_err = err or "LLM调用失败"
            if attempt < LLM_ATTEMPTS - 1:
                time.sleep(1 + attempt)
            continue
        http_ok_any = True
        parsed = _parse_llm_json(content)
        if parsed is not None:
            return _apply_chain_blocking(_normalize_results(parsed, rules_sorted)), http_ok_any
        last_err = "LLM响应解析失败"
        if attempt < LLM_ATTEMPTS - 1:
            time.sleep(1 + attempt)
    return _failure_results(rules_sorted, last_err), http_ok_any


# ═══════════════════════════════════════════════
#  两轮任务编排
# ═══════════════════════════════════════════════
def _collect_d_nodes(data: Dict[str, Any]) -> List[tuple]:
    """收集 (sid, s_label, d_key, d_node) 四元组，受 SDR_LIMIT_D 过滤。"""
    limit = _limit_filter()
    s_modules = data.get("S") or {}
    nodes: List[tuple] = []
    for sid, s_val in s_modules.items():
        if not isinstance(s_val, dict):
            continue
        s_label = s_val.get("label", sid)
        for d_key, d_node in (s_val.get("D") or {}).items():
            if not isinstance(d_node, dict):
                continue
            if limit and not (d_key in limit or sid in limit or f"{sid}.{d_key}" in limit):
                continue
            nodes.append((sid, s_label, d_key, d_node))
    return nodes


def _build_round1_jobs(d_nodes: List[tuple], facts_summary: str, answers_text: str,
                       has_answers: bool, target: float) -> List[Dict[str, Any]]:
    """第一轮任务：含 T1 规则（且非 H 依赖或无答案时排除 H）的 D 节点，一 D 一调用。"""
    jobs = []
    for sid, s_label, d_key, d_node in d_nodes:
        t1 = [r for r in d_node.get("rules", []) if isinstance(r, dict) and _tier(r) == "T1"]
        t1_eval = [r for r in t1 if not (_is_h(r) and not has_answers)]
        if not t1_eval:
            continue
        t1_sorted = _sort_by_chain(t1_eval, d_node.get("chain", ""))
        ckey = f"{sid}.{d_key}"
        jobs.append({
            "ckey": ckey,
            "rules_sorted": t1_sorted,
            "fn": partial(_eval_d_node, sid, s_label, ckey, d_node, t1_sorted,
                          facts_summary, answers_text, target, ""),
        })
    return jobs


def _build_round2_jobs(d_nodes: List[tuple], results1: Dict[str, List[Dict[str, Any]]],
                       facts_summary: str, answers_text: str, has_answers: bool,
                       target: float) -> List[Dict[str, Any]]:
    """第二轮任务：T1 出现 red/orange 的 D 的全部 T2 规则；
    或 trigger=conditional 且无 T1 规则的 D（S7/S9）附触发说明评估。"""
    jobs = []
    for sid, s_label, d_key, d_node in d_nodes:
        rules_all = [r for r in d_node.get("rules", []) if isinstance(r, dict)]
        all_t2 = [r for r in rules_all if _tier(r) == "T2"]
        t2_eval = [r for r in all_t2 if not (_is_h(r) and not has_answers)]
        if not t2_eval:
            continue
        has_t1 = any(_tier(r) == "T1" for r in rules_all)
        ckey = f"{sid}.{d_key}"
        t1_res = results1.get(ckey)
        t1_failed = False
        if t1_res:
            t1_failed = any(r["verdict"] == "fail" or r["level"] in ("red", "orange")
                            for r in t1_res)
        if not t1_failed:
            if has_t1 or not any(str(r.get("trigger", "")) == "conditional" for r in all_t2):
                continue
        if t1_failed:
            round1_text = "第一轮T1结果:\n" + "\n".join(
                f"- {r['rid']}: {r['verdict']}/{r['level']}: {r['evidence']}" for r in t1_res)
        else:
            round1_text = "触发说明: 本D节点无T1规则，T2规则trigger=conditional，按SDR框架直接评估。"
        t2_sorted = _sort_by_chain(t2_eval, d_node.get("chain", ""))
        jobs.append({
            "ckey": ckey,
            "rules_sorted": t2_sorted,
            "fn": partial(_eval_d_node, sid, s_label, ckey, d_node, t2_sorted,
                          facts_summary, answers_text, target, round1_text),
        })
    return jobs


def _run_round(jobs: List[Dict[str, Any]], phase: str,
               progress_cb: Optional[Callable[[str, int, int], None]]) -> tuple:
    """并行执行一轮评估。返回 (results: ckey→判定列表, http_ok_count)。"""
    results: Dict[str, List[Dict[str, Any]]] = {}
    http_ok = 0
    if not jobs:
        return results, http_ok
    total = len(jobs)
    done = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        fut_map = {ex.submit(j["fn"]): j for j in jobs}
        for fut in as_completed(fut_map):
            job = fut_map[fut]
            try:
                res, ok = fut.result()
            except Exception as e:  # 评估器自身异常也降级为 gray，不中断整体
                res = _failure_results(job["rules_sorted"], f"评估器异常: {e}")
                ok = False
            if ok:
                http_ok += 1
            results[job["ckey"]] = res
            done += 1
            if progress_cb is not None:
                try:
                    progress_cb(phase, done, total)
                except Exception:
                    pass
    return results, http_ok


def _make_hit(sid: str, d_key: str, d_node: Dict[str, Any], rule: Dict[str, Any],
              tier: str, res: Dict[str, Any], chain: str) -> Dict[str, Any]:
    """组装单条命中（兼容旧格式 + SDR 注解字段）。"""
    level = res.get("level", "gray")
    return {
        "module": sid,
        "id": rule.get("rid", ""),
        "d_node": d_key,
        "d_label": d_node.get("label", ""),
        "tier": tier,
        "title": rule.get("role", ""),
        "level": level,
        "icon": ICONS.get(level, "⚪"),
        "evidence": res.get("evidence", ""),
        "action": res.get("action", ""),
        "rule_chain": chain,
        "metric": {},
        "verdict": res.get("verdict", "data_gap"),
    }


# ═══════════════════════════════════════════════
#  主入口
# ═══════════════════════════════════════════════
def scan_rules(facts: Dict[str, Any], target: float = 15.0,
               consultation_answers: Optional[Dict[str, Any]] = None,
               progress_cb: Optional[Callable[[str, int, int], None]] = None) -> List[Dict[str, Any]]:
    """S-D-R 框架 LLM 评估主入口。

    Args:
        facts: loader.load_facts() 返回的完整事实字典
        target: 目标净利率（%），写入 facts 摘要供判定参考
        consultation_answers: 会诊答案（H 依赖规则必需），None 时 H 规则产出「待会诊」gray
        progress_cb: 可选进度回调 (phase, done, total)，每个 D 节点评估完成后调用

    Returns:
        命中列表：module/id/d_node/d_label/tier/title/level/icon/evidence/action/
        rule_chain/metric/verdict，与旧 scan_rules 格式兼容并新增 SDR 注解字段

    Raises:
        RuntimeError: DEEPSEEK_API_KEY 为空或全部 LLM 调用失败（供包装层回退旧逻辑）
    """
    facts = facts or {}
    data = _load_rules()
    has_answers = bool(consultation_answers)
    answers_text = _fmt_answers(consultation_answers)
    facts_summary = _build_facts_summary(facts, target)
    d_nodes = _collect_d_nodes(data)

    round1_jobs = _build_round1_jobs(d_nodes, facts_summary, answers_text, has_answers, target)
    if not DEEPSEEK_API_KEY:
        # 无密钥：只要存在需要 LLM 的任务（T1 或 conditional T2）即视为不可用
        if round1_jobs or _build_round2_jobs(d_nodes, {}, facts_summary,
                                             answers_text, has_answers, target):
            raise RuntimeError("LLM评估不可用：未配置 DEEPSEEK_API_KEY")
        # 无任何 LLM 任务 → 跳过两轮，只产出 T3/H 灰色命中

    results1, http_ok1 = _run_round(round1_jobs, "T1", progress_cb)
    round2_jobs = _build_round2_jobs(d_nodes, results1, facts_summary, answers_text,
                                     has_answers, target)
    results2, http_ok2 = _run_round(round2_jobs, "T2", progress_cb)
    if (round1_jobs or round2_jobs) and (http_ok1 + http_ok2) == 0:
        raise RuntimeError("LLM评估不可用：全部 LLM 调用失败")

    # ── 组装命中（按 S → D → 链顺序，确定性输出） ──
    hits: List[Dict[str, Any]] = []
    for sid, s_label, d_key, d_node in d_nodes:
        chain = d_node.get("chain", "")
        ckey = f"{sid}.{d_key}"
        for rule in _sort_by_chain(d_node.get("rules", []), chain):
            if not isinstance(rule, dict):
                continue
            tier = _tier(rule)
            if tier == "T3":
                hits.append(_make_hit(sid, d_key, d_node, rule, "T3", {
                    "verdict": "data_gap", "level": "gray",
                    "evidence": f"待补证研究：{rule.get('evidence_req', '')}",
                    "action": "正式证据补齐后运行",
                }, chain))
                continue
            if _is_h(rule) and not has_answers:
                hits.append(_make_hit(sid, d_key, d_node, rule, tier, {
                    "verdict": "data_gap", "level": "gray",
                    "evidence": f"待会诊：{rule.get('evidence_req', '')}",
                    "action": "进入会诊流程补充答案后重评",
                }, chain))
                continue
            if tier == "T1":
                res_map = {r["rid"]: r for r in (results1.get(ckey) or [])}
            else:  # T2
                if ckey not in results2:
                    continue  # 条件未触发：不产出
                res_map = {r["rid"]: r for r in results2[ckey]}
            res = res_map.get(rule.get("rid", ""))
            if not res:
                res = {"verdict": "data_gap", "level": "gray",
                       "evidence": "LLM未输出该规则判定", "action": "重跑评估"}
            hits.append(_make_hit(sid, d_key, d_node, rule, tier, res, chain))
    return hits


# ═══════════════════════════════════════════════
#  冒烟自测（SDR_LIMIT_D 限定单 D 节点）
# ═══════════════════════════════════════════════
if __name__ == "__main__":
    import sys

    limit = os.getenv("SDR_LIMIT_D", "").strip()
    if not limit:
        print("用法: set SDR_LIMIT_D=S1.D1.2 && python -m agent.sdr_evaluator")
        sys.exit(0)
    fake_facts = {
        "bu": {"name": "测试BU", "rev": 1200, "np": 180, "gp_r": 40},
        "cats": [
            {"n": "测试品类A", "tk": "获客型", "rev": 300, "np": -20, "rev_share": 25.0,
             "np_share_pos": 0.0, "rev_mom": -35, "gp_r": 12.0, "ext_r": 80.0,
             "acq_margin": -68.0},
            {"n": "测试品类B", "tk": "深耕型", "rev": 500, "np": 150, "rev_share": 41.7,
             "np_share_pos": 62.0, "rev_mom": 8, "gp_r": 55.0, "ext_r": 20.0,
             "acq_margin": 35.0},
            {"n": "测试品类C", "tk": "横复型", "rev": 200, "np": 50, "rev_share": 16.7,
             "np_share_pos": 20.0, "rev_mom": 5, "gp_r": 45.0, "ext_r": 10.0,
             "acq_margin": 35.0},
        ],
        "trend": [{"ym": "2026-%02d" % m, "rev": 900 + m * 10, "np": 120 + m * 2}
                  for m in range(1, 7)],
        "water_tower": {"n": "测试品类B", "tk": "深耕型", "rev": 500, "np": 150,
                        "rev_mom": 8, "cum_np5": 620, "cum_rev5": 2100},
        "incubate": [{"n": "孵化品1", "rev": 30, "np": -5}],
        "cross": {"横复收入": 80},
        "top3_profit_share": 82.0,
    }
    hits = scan_rules(fake_facts, target=25.0,
                      progress_cb=lambda p, d, t: print(f"[{p}] {d}/{t}"))
    print(f"共 {len(hits)} 条命中")
    for h in hits:
        print(f"{h['icon']} {h['id']} [{h['tier']}] {h['level']}: {h['title']} — "
              f"{h['evidence'][:60]}")
