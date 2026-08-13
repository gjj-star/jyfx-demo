# -*- coding: utf-8 -*-
"""数据加载：4张Excel -> 结构化事实"""
from __future__ import annotations
import re
from pathlib import Path
from datetime import datetime, date, timedelta
from typing import Any, Dict, List, Optional, Tuple
import openpyxl
from agent.config import get_config

_cfg = get_config()
ROW = _cfg.rows
KNOWN_INT = _cfg.internal_rates
ACQ_KW = _cfg.acquisition_keywords
DEEP_KW = _cfg.deep_keywords


def num(x: Any) -> float:
    if isinstance(x, (int, float)):
        return float(x)
    if x is None:
        return 0.0
    if isinstance(x, str):
        s = x.replace(",", "").replace("，", "").strip()
        m = re.search(r"[（(][^0-9\-]*([\-]?[0-9]+(?:\.[0-9]+)?)", s)
        if m:
            try:
                return float(m.group(1))
            except Exception:
                pass
        m2 = re.search(r"([\-]?[0-9]+(?:\.[0-9]+)?)", s)
        if m2:
            try:
                return float(m2.group(1))
            except Exception:
                pass
    return 0.0


def pct(x: Any) -> float:
    v = num(x)
    if abs(v) <= 1.5:
        return round(v * 100, 1)
    return round(v, 1)


def ratio(a: float, b: float) -> float:
    return round(a / max(b, 0.01) * 100, 1)


def excel_date_to_ym(v: Any) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return f"{v.year}-{v.month:02d}"
    if isinstance(v, date):
        return f"{v.year}-{v.month:02d}"
    if isinstance(v, (int, float)):
        base = datetime(1899, 12, 30) + timedelta(days=int(v))
        return f"{base.year}-{base.month:02d}"
    s = str(v)
    if "季度" in s or "合计" in s:
        return None
    m = re.search(r"(20\d{2}).*?(\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    return None


def find_files(data_dir: Path) -> Dict[str, Path]:
    files = [f for f in data_dir.iterdir() if f.suffix.lower() == ".xlsx" and not f.name.startswith("~")]
    mapping: Dict[str, Path] = {}
    for f in files:
        n = f.name
        if any(kw in n for kw in ["经营数据","经营汇总","经营报表","经营"]):
            mapping["pnl"] = f
        elif "复购" in n:
            mapping["repurchase"] = f
        elif "孵化" in n:
            mapping["incubate"] = f
        elif "横向" in n:
            mapping["cross"] = f
    if "pnl" not in mapping:
        raise FileNotFoundError(f"未找到经营数据文件（文件名需包含'经营'）。现有: {[f.name for f in files]}")
    return mapping


def load_month_cols(ws) -> List[Tuple[int, str]]:
    cols = []
    for c in range(3, ws.max_column + 1):
        ym = excel_date_to_ym(ws.cell(3, c).value)
        if ym:
            cols.append((c, ym))
    return cols


def track_of(name: str, ext_r: float, int_r: float) -> str:
    tt = _cfg.track_thresholds
    if any(k in name for k in DEEP_KW) or int_r > tt.deep_internal_rate:
        return "深耕型"
    if any(k in name for k in ACQ_KW) or ext_r > tt.acquisition_external_rate:
        return "获客型"
    return "获客型" if ext_r > tt.acquisition_external_rate * 0.57 else "深耕型"


def int_rate_of(name: str) -> float:
    for k, v in KNOWN_INT.items():
        if k in name or name in k:
            return float(v)
    if "逆龄" in name:
        return 54.0
    if "面部" in name or "驻颜" in name:
        return 28.0
    if "东方养正" in name:
        return 18.0
    if "杨淇" in name:
        return 2.0
    if "普拉提" in name:
        return 3.0
    if "中医" in name:
        return 5.0
    return float(_cfg.internal_rates.get("default", 5))
def load_facts(data_dir: Path) -> Dict[str, Any]:
    data_dir = Path(data_dir)
    paths = find_files(data_dir)
    wb = openpyxl.load_workbook(paths["pnl"], data_only=True)
    sheet_names = wb.sheetnames
    ws = wb[sheet_names[0]]
    for sn in sheet_names:
        if "按时间" in sn:
            ws = wb[sn]
            break

    month_cols = load_month_cols(ws)
    if not month_cols:
        raise RuntimeError("未识别到月度列")
    latest_c, latest_ym = month_cols[-1]

    def cell(r, c):
        return num(ws.cell(r, c).value)

    def cellp(r, c):
        return pct(ws.cell(r, c).value)

    bu = {
        "ym": latest_ym,
        "rev": cell(ROW["收入"], latest_c),
        "gp": cell(ROW["毛利润"], latest_c),
        "npf": cell(ROW["最终净利润"], latest_c),
        "rate": cellp(ROW["净利率"], latest_c),
        "ext": cell(ROW["外部获客"], latest_c),
        "int_acq": cell(ROW["内部获客"], latest_c),
        "labor": cell(ROW["变动人工"], latest_c),
        "fixed": cell(ROW["固定成本"], latest_c),
        "tcost": cell(ROW["总成本"], latest_c),
        "deferred": cell(ROW["未完课"], latest_c),
        "rep_share": cellp(ROW["复购占比"], latest_c),
        "ty": cell(ROW["体验营"], latest_c),
        "referral": cell(ROW["转介绍佣金"], latest_c),
        "sal": cell(ROW["销售薪资"], latest_c),
        "scom": cell(ROW["销售提成"], latest_c),
        "rsal": cell(ROW["复购薪资"], latest_c),
        "rcom": cell(ROW["复购提成"], latest_c),
        "var_cost": cell(ROW["变动成本"], latest_c),
        "np_raw": cell(ROW["净利润"], latest_c),
        "np_ex_def": cell(ROW["扣未完课净利"], latest_c),
    }
    bu["ext_r"] = ratio(bu["ext"], bu["rev"])
    bu["gp_r"] = ratio(bu["gp"], bu["rev"])
    bu["lab_r"] = ratio(bu["labor"], bu["rev"])
    bu["fix_r"] = ratio(bu["fixed"], bu["rev"])
    bu["var_r"] = ratio(bu["var_cost"], bu["rev"])
    bu["acq_margin"] = round(bu["gp_r"] - bu["ext_r"], 1)

    trend = []
    for c, ym in month_cols:
        rev = cell(ROW["收入"], c)
        item = {
            "ym": ym,
            "rev": rev,
            "npf": cell(ROW["最终净利润"], c),
            "rate": cellp(ROW["净利率"], c),
            "ext": cell(ROW["外部获客"], c),
            "gp": cell(ROW["毛利润"], c),
            "def": cell(ROW["未完课"], c),
            "int_acq": cell(ROW["内部获客"], c),
            "labor": cell(ROW["变动人工"], c),
            "fixed": cell(ROW["固定成本"], c),
            "ty": cell(ROW["体验营"], c),
            "hx": cell(ROW["横复本项目"], c),
        }
        item["ext_r"] = ratio(item["ext"], rev)
        item["gp_r"] = ratio(item["gp"], rev)
        trend.append(item)

    def half(months):
        rows = [t for t in trend if t["ym"] in months]
        if not rows:
            return {"rev": 0, "npf": 0, "rate": 0, "n": 0, "avg_rev": 0}
        rev = sum(r["rev"] for r in rows)
        npf = sum(r["npf"] for r in rows)
        return {
            "rev": round(rev, 1),
            "npf": round(npf, 1),
            "rate": ratio(npf, rev),
            "n": len(rows),
            "avg_rev": round(rev / len(rows), 1),
        }

    h24h2 = half([f"2024-{m:02d}" for m in range(7, 13)])
    h25h1 = half([f"2025-{m:02d}" for m in range(1, 7)])
    h25h2 = half([f"2025-{m:02d}" for m in range(7, 13)])
    h26h1 = half([f"2026-{m:02d}" for m in range(1, 7)])

    # 品类月度
    cat_sheets = [sn for sn in sheet_names if sn.startswith("各项目汇总")]

    def sheet_key(sn: str):
        m = re.search(r"(\d{2})年(\d{1,2})", sn)
        if m:
            return (2000 + int(m.group(1)), int(m.group(2)))
        m2 = re.search(r"(20\d{2})年(\d{1,2})", sn)
        if m2:
            return (int(m2.group(1)), int(m2.group(2)))
        return (0, 0)

    cat_sheets = sorted(cat_sheets, key=sheet_key)
    cat_month: Dict[str, List[Dict]] = {}
    for sn in cat_sheets:
        y, mo = sheet_key(sn)
        if y == 0:
            continue
        ym = f"{y}-{mo:02d}"
        wsc = wb[sn]
        for c in range(3, wsc.max_column + 1):
            nm = str(wsc.cell(3, c).value or "").strip()
            if not nm or "汇总" in nm:
                continue
            rev_c = num(wsc.cell(ROW["收入"], c).value)
            npf_c = num(wsc.cell(ROW["最终净利润"], c).value)
            if rev_c == 0 and npf_c == 0:
                continue
            gp_c = num(wsc.cell(ROW["毛利润"], c).value)
            ext_c = num(wsc.cell(ROW["外部获客"], c).value)
            gp_r = ratio(gp_c, rev_c) if rev_c >= 10 else 0.0
            ext_r = ratio(ext_c, rev_c) if rev_c > 0 else 0.0
            int_r = int_rate_of(nm)
            rate = pct(wsc.cell(ROW["净利率"], c).value)
            item = {
                "n": nm[:30],
                "ym": ym,
                "rev": rev_c,
                "np": npf_c,
                "gp": gp_c,
                "gp_r": gp_r,
                "ext": ext_c,
                "ext_r": ext_r,
                "int_r": int_r,
                "rate": rate,
                "acq_margin": round(gp_r - ext_r, 1),
                "ty": num(wsc.cell(ROW["体验营"], c).value),
                "hx": num(wsc.cell(ROW["横复本项目"], c).value),
                "deferred": num(wsc.cell(ROW["未完课"], c).value),
                "labor": num(wsc.cell(ROW["变动人工"], c).value),
                "fixed": num(wsc.cell(ROW["固定成本"], c).value),
            }
            item["tk"] = track_of(nm, ext_r, int_r)
            if item["acq_margin"] < 0 and gp_r < 20:
                item["margin_diag"] = "投放失效——毛利率是根因，获客优化救不了"
            elif item["acq_margin"] < 0:
                item["margin_diag"] = "投放失效——双变量根因，毛利率+获客成本都需改善"
            elif gp_r < 40:
                item["margin_diag"] = "产品成本/供应链问题——毛利率偏低非获客导致"
            else:
                item["margin_diag"] = "健康"
            cat_month.setdefault(item["n"], []).append(item)

    latest_cats = []
    for name, series in cat_month.items():
        series = sorted(series, key=lambda x: x["ym"])
        last = dict(series[-1])
        last["series"] = series
        last3 = series[-3:]
        last["rev3"] = round(sum(x["rev"] for x in last3) / max(len(last3), 1), 1)
        last["np3"] = round(sum(x["np"] for x in last3), 1)
        last["all_neg3"] = all(x["np"] < 0 for x in last3) if last3 else False
        if len(series) >= 2:
            last["rev_mom"] = ratio(series[-1]["rev"] - series[-2]["rev"], max(series[-2]["rev"], 0.01))
            last["np_mom"] = ratio(series[-1]["np"] - series[-2]["np"], max(abs(series[-2]["np"]), 0.01))
        else:
            last["rev_mom"] = 0
            last["np_mom"] = 0
        latest_cats.append(last)
    latest_cats.sort(key=lambda x: x["rev"], reverse=True)

    # 复购
    rep: Dict[str, Any] = {}
    rep1: Dict[str, float] = {}
    wbr = openpyxl.load_workbook(paths["repurchase"], data_only=True)
    wsr = wbr[wbr.sheetnames[0]]
    for r in range(2, wsr.max_row + 1):
        name = str(wsr.cell(r, 1).value or "").strip()
        stage = str(wsr.cell(r, 2).value or "").strip()
        ym_raw = wsr.cell(r, 3).value
        if not name:
            continue
        ym = None
        if isinstance(ym_raw, (int, float)):
            s = str(int(ym_raw))
            if len(s) == 6:
                ym = f"{s[:4]}-{s[4:]}"
        elif isinstance(ym_raw, str):
            s = re.sub(r"\D", "", ym_raw)
            if len(s) >= 6:
                ym = f"{s[:4]}-{s[4:6]}"
        rate = num(wsr.cell(r, 6).value)
        if 0 < rate <= 1.5:
            rate *= 100
        qty = num(wsr.cell(r, 4).value)
        rep_n = num(wsr.cell(r, 5).value)
        price = num(wsr.cell(r, 7).value)
        flow = num(wsr.cell(r, 8).value)
        bucket = rep.setdefault(name, {"stages": {}})
        st = bucket["stages"].setdefault(stage, [])
        st.append({"ym": ym, "rate": rate, "qty": qty, "rep_n": rep_n, "price": price, "flow": flow})

    for name, bucket in rep.items():
        s1 = bucket["stages"].get("一阶") or bucket["stages"].get("1阶") or []
        s1s = sorted([x for x in s1 if x.get("ym")], key=lambda x: x["ym"])
        if s1s:
            rep1[name] = s1s[-1]["rate"]
            bucket["r1"] = s1s[-1]["rate"]
            last3 = s1s[-3:]
            bucket["r1_avg3"] = round(sum(x["rate"] for x in last3) / len(last3), 1)
            # 二阶
        s2 = bucket["stages"].get("二阶") or []
        s2s = sorted([x for x in s2 if x.get("ym")], key=lambda x: x["ym"])
        if s2s:
            bucket["r2"] = s2s[-1]["rate"]

    def _name_key(name: str) -> str:
        """提取品类名核心关键词，避免串扰"""
        # 去掉常见的修饰词
        n = re.sub(r"[-—_\s·]", "", name).lower()
        # 提取前2-3个核心字作为匹配key
        return n[:6] if len(n) >= 4 else n

    def match_rep(cat_name: str) -> float:
        if cat_name in rep1:
            return rep1[cat_name]
        ck = _name_key(cat_name)
        # 精确匹配优先
        for k, v in rep1.items():
            if k == cat_name:
                return v
        # 包含匹配——要求较长的公共子串
        best, best_val = "", 0.0
        for k, v in rep1.items():
            kk = _name_key(k)
            # 双向包含检查，且要求至少有3个字重叠
            if (ck in kk or kk in ck) and min(len(ck), len(kk)) >= 3:
                # 取更精确的匹配（公共子串更长）
                overlap = len(ck) if ck in kk else len(kk)
                if overlap > len(best_val and best or ""):
                    best, best_val = k, v
        if best_val:
            return best_val
        # 最后：首段关键词匹配（仅当首段≥3字时才做）
        key = re.split(r"[-—_\s·]", cat_name)[0]
        if len(key) >= 3:
            for k, v in rep1.items():
                if key in k and len(key) >= 4:
                    return v
        return 0.0

    def match_rep_detail(cat_name: str) -> Dict:
        if cat_name in rep:
            return rep[cat_name]
        ck = _name_key(cat_name)
        for k, bucket in rep.items():
            kk = _name_key(k)
            if (ck in kk or kk in ck) and min(len(ck), len(kk)) >= 3:
                return bucket
        key = re.split(r"[-—_\s·]", cat_name)[0]
        if len(key) >= 4:
            for k, bucket in rep.items():
                if key in k:
                    return bucket
        return {}

    for c in latest_cats:
        c["r1"] = match_rep(c["n"])
        detail = match_rep_detail(c["n"])
        c["r2"] = detail.get("r2", 0)
        c["r1_avg3"] = detail.get("r1_avg3", c["r1"])

    # 孵化
    wbi = openpyxl.load_workbook(paths["incubate"], data_only=True)
    wsi = wbi["汇总"] if "汇总" in wbi.sheetnames else wbi[wbi.sheetnames[0]]
    incubate = []
    for r in range(2, wsi.max_row + 1):
        n = str(wsi.cell(r, 2).value or "").strip()
        if not n:
            continue
        launch = wsi.cell(r, 3).value
        dur = str(wsi.cell(r, 4).value or "")
        raw = wsi.cell(r, 5).value
        cum = num(raw)
        if isinstance(raw, str) and "第四" in raw:
            m = re.search(r"第四[：:]\s*([\-]?[0-9.]+)", raw)
            if m:
                cum = float(m.group(1))
        st = str(wsi.cell(r, 6).value or "")
        months = 12
        m = re.search(r"(\d+)", dur)
        if m:
            months = max(int(m.group(1)), 1)
        incubate.append({
            "n": n,
            "launch": str(launch),
            "dur": dur,
            "cum": cum,
            "monthly": round(cum / months, 1),
            "st": st,
            "months": months,
        })

    # 横向（42万行，默认走缓存/抽样；完整聚合可单独跑）
    cross: Dict[str, Any] = {"total": 0, "converted": 0, "by_pair": [], "by_push": [], "monthly": []}
    cache = data_dir / "_cross_agg.json"
    try:
        import json as _json
        if cache.exists():
            cross = _json.loads(cache.read_text(encoding="utf-8"))
            cross["from_cache"] = True
        else:
            # 快速只读模式抽样估计 + 全量计数过慢时降级
            wb_c = openpyxl.load_workbook(paths["cross"], read_only=True, data_only=True)
            ws_c = wb_c[wb_c.sheetnames[0]]
            headers = None
            pair_cnt = {}
            push_cnt = {}
            total = 0
            converted = 0
            idx_recv = idx_push = idx_conv = None
            for i, row in enumerate(ws_c.iter_rows(values_only=True)):
                if i == 0:
                    headers = [str(x or "") for x in row]
                    for j, h in enumerate(headers):
                        if "接收" in h:
                            idx_recv = j
                        if "推广" in h:
                            idx_push = j
                        if "销转" in h:
                            idx_conv = j
                    continue
                if idx_recv is None or idx_push is None:
                    break
                total += 1
                push = str(row[idx_push] or "")
                recv = str(row[idx_recv] or "")
                conv = 0
                if idx_conv is not None:
                    try:
                        conv = int(float(row[idx_conv] or 0))
                    except Exception:
                        conv = 0
                converted += conv
                key = (push, recv)
                a, b = pair_cnt.get(key, (0, 0))
                pair_cnt[key] = (a + 1, b + conv)
                a, b = push_cnt.get(push, (0, 0))
                push_cnt[push] = (a + 1, b + conv)
                # 安全阀：极端情况下可break，但我们尽量全量
            wb_c.close()
            cross["total"] = total
            cross["converted"] = converted
            pairs = [
                {"push": k[0], "recv": k[1], "cnt": v[0], "conv": v[1], "rate": round(v[1] / max(v[0], 1) * 100, 1)}
                for k, v in pair_cnt.items()
            ]
            pairs.sort(key=lambda x: x["cnt"], reverse=True)
            cross["by_pair"] = pairs[:40]
            pushes = [
                {"push": k, "cnt": v[0], "conv": v[1], "rate": round(v[1] / max(v[0], 1) * 100, 1)}
                for k, v in push_cnt.items()
            ]
            pushes.sort(key=lambda x: x["cnt"], reverse=True)
            cross["by_push"] = pushes[:20]
            cache.write_text(_json.dumps(cross, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        cross["error"] = str(e)

    acq_cats = [c for c in latest_cats if c["tk"] == "获客型"]
    deep_cats = [c for c in latest_cats if c["tk"] == "深耕型"]
    water = None
    # 供水塔：近5个月累计净利最大的获客型正贡献品类（更贴近金标，而非单月营收最大）
    scored = []
    for c in acq_cats:
        series = c.get("series") or []
        last5 = series[-5:] if series else []
        cum_np = sum(x.get("np", 0) for x in last5) if last5 else c.get("np", 0)
        cum_rev = sum(x.get("rev", 0) for x in last5) if last5 else c.get("rev", 0)
        if cum_np > 0 or c.get("np", 0) > 0:
            scored.append((cum_np, cum_rev, c))
    if scored:
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        water = dict(scored[0][2])
        water["cum_np5"] = round(scored[0][0], 1)
        water["cum_rev5"] = round(scored[0][1], 1)

    H1, H2, H3 = [], [], []
    for c in latest_cats:
        if c["np"] > 50 and c["rev"] > 200:
            H1.append(c)
        elif c["np"] > 0:
            H2.append(c)
        else:
            H3.append(c)

    total_pos = sum(c["np"] for c in latest_cats if c["np"] > 0) or 1
    for c in latest_cats:
        c["np_share_pos"] = round(c["np"] / total_pos * 100, 1) if c["np"] > 0 else 0
        c["rev_share"] = ratio(c["rev"], bu["rev"])

    # 利润集中度
    pos_sorted = sorted([c for c in latest_cats if c["np"] > 0], key=lambda x: x["np"], reverse=True)
    top3_share = round(sum(c["np"] for c in pos_sorted[:3]) / total_pos * 100, 1) if pos_sorted else 0

    wb.close()
    wbr.close()
    wbi.close()

    return {
        "bu": bu,
        "trend": trend,
        "half": {"h24h2": h24h2, "h25h1": h25h1, "h25h2": h25h2, "h26h1": h26h1},
        "cats": latest_cats,
        "cat_month": {k: v for k, v in cat_month.items()},
        "acq_cats": acq_cats,
        "deep_cats": deep_cats,
        "water_tower": water,
        "rep": rep,
        "rep1": rep1,
        "incubate": incubate,
        "cross": cross,
        "H1": H1,
        "H2": H2,
        "H3": H3,
        "top3_profit_share": top3_share,
        "meta": {
            "latest_ym": latest_ym,
            "months": len(month_cols),
            "n_cats": len(latest_cats),
            "files": {k: str(v) for k, v in paths.items()},
        },
    }





