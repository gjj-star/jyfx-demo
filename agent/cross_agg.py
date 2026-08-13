# -*- coding: utf-8 -*-
"""横向全量聚合（可单独跑，结果缓存）"""
from __future__ import annotations
import json
from pathlib import Path
from collections import defaultdict
import openpyxl


def aggregate_cross(xlsx_path: Path, cache_path: Path) -> dict:
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    headers = None
    idx_recv = idx_push = idx_conv = idx_ym = None
    pair_cnt = defaultdict(lambda: [0, 0])
    push_cnt = defaultdict(lambda: [0, 0])
    monthly = defaultdict(int)
    total = 0
    converted = 0
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 0:
            headers = [str(x or "") for x in row]
            for j, h in enumerate(headers):
                if "接收" in h:
                    idx_recv = j
                elif "推广" in h and "事业部" not in h:
                    idx_push = j
                elif "销转" in h:
                    idx_conv = j
                elif "下单月" in h or "结营" in h:
                    idx_ym = j
            continue
        if idx_recv is None or idx_push is None:
            break
        total += 1
        push = str(row[idx_push] or "").strip()
        recv = str(row[idx_recv] or "").strip()
        conv = 0
        if idx_conv is not None:
            try:
                conv = int(float(row[idx_conv] or 0))
            except Exception:
                conv = 0
        converted += 1 if conv else 0
        pair_cnt[(push, recv)][0] += 1
        pair_cnt[(push, recv)][1] += conv
        push_cnt[push][0] += 1
        push_cnt[push][1] += conv
        if idx_ym is not None and row[idx_ym] is not None:
            s = str(int(row[idx_ym])) if isinstance(row[idx_ym], (int, float)) else str(row[idx_ym])
            s = "".join(ch for ch in s if ch.isdigit())
            if len(s) >= 6:
                monthly[f"{s[:4]}-{s[4:6]}"] += 1
    wb.close()
    pairs = [
        {"push": k[0], "recv": k[1], "cnt": v[0], "conv": v[1], "rate": round(v[1] / max(v[0], 1) * 100, 1)}
        for k, v in pair_cnt.items()
    ]
    pairs.sort(key=lambda x: x["cnt"], reverse=True)
    pushes = [
        {"push": k, "cnt": v[0], "conv": v[1], "rate": round(v[1] / max(v[0], 1) * 100, 1)}
        for k, v in push_cnt.items()
    ]
    pushes.sort(key=lambda x: x["cnt"], reverse=True)
    mon = [{"_ym": k, "cnt": monthly[k]} for k in sorted(monthly.keys())]
    cross = {
        "total": total,
        "converted": converted,
        "by_pair": pairs[:50],
        "by_push": pushes[:30],
        "monthly": mon,
        "from_cache": False,
    }
    cache_path.write_text(json.dumps(cross, ensure_ascii=False), encoding="utf-8")
    return cross


if __name__ == "__main__":
    from agent.config import DEFAULT_DATA_DIR
    data = Path(DEFAULT_DATA_DIR)
    xlsx = next(p for p in data.glob("*.xlsx") if "横向" in p.name)
    cache = data / "_cross_agg.json"
    print("aggregating", xlsx)
    cross = aggregate_cross(xlsx, cache)
    print("total", cross["total"], "converted", cross["converted"], "pairs", len(cross["by_pair"]))
