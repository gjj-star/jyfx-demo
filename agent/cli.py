# -*- coding: utf-8 -*-
"""CLI 入口：一键生成经营透视报告"""
import argparse
import json
from pathlib import Path
from datetime import datetime

from agent.config import BU_NAME, TARGET_NET_MARGIN, DEFAULT_DATA_DIR, DEFAULT_OUT_DIR
from agent.loader import load_facts
from agent.rules import scan_rules
from agent.reports import GENERATORS, gen_overview, gen_improve_plan
from agent.narrative import narrative_module, narrative_master, narrative_opportunities
from agent.opportunity import build_opportunities, build_campaigns, render_opportunity_html
from agent.pipeline import run_pipeline


def main():
    parser = argparse.ArgumentParser(description="经营透视智能体")
    sub = parser.add_subparsers(dest="cmd")

    p_run = sub.add_parser("run", help="一键生成诊断报告")
    p_run.add_argument("--data", type=str, default=str(DEFAULT_DATA_DIR), help="含4张Excel的目录")
    p_run.add_argument("--out", type=str, default=str(DEFAULT_OUT_DIR), help="输出目录")
    p_run.add_argument("--bu", type=str, default=BU_NAME)
    p_run.add_argument("--target", type=float, default=TARGET_NET_MARGIN)
    p_run.add_argument("--llm", action="store_true", default=True, help="启用DeepSeek叙事（可选）")

    p_serve = sub.add_parser("serve", help="启动Web界面")
    p_serve.add_argument("--port", type=int, default=8765, help="端口号")
    p_serve.add_argument("--host", type=str, default="127.0.0.1", help="监听地址")

    args = parser.parse_args()
    if args.cmd == "run" or args.cmd is None:
        run_pipeline(args.data, args.out, args.bu, args.target, args.llm)
    elif args.cmd == "serve":
        from agent.server import serve_webapp
        serve_webapp(args.host, args.port)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
