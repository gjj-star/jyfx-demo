# -*- coding: utf-8 -*-
"""经营透视智能体 Web 服务 v4 — 8步锁定 SPA 仪表板"""
from flask import Flask, request, jsonify, send_from_directory, send_file
from pathlib import Path
import json
import io
import shutil
import threading
import traceback
from datetime import datetime
import requests as req_lib

from agent.config import (
    DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL,
    DEFAULT_OUT_DIR, DEFAULT_UPLOAD_DIR,
)

ROOT = Path(__file__).resolve().parent.parent
WEB = DEFAULT_OUT_DIR / "web"

_STEP_LABELS = {
    1: "企业建档", 2: "数据扫描", 3: "初诊信号",
    4: "深度会诊", 5: "经营分析报告", 6: "经营改善计划",
    7: "机会扫描", 8: "关键战役",
}

# ── Step state ──
_step_state = {}
_step_lock = threading.Lock()
_STEP_FILE = DEFAULT_OUT_DIR / "_steps.json"

_STEP_DEFAULTS = {
    1: {"label": "企业建档", "msg": "上传经营数据 Excel 文件"},
    2: {"label": "数据扫描", "msg": "等待数据导入后自动触发"},
    3: {"label": "初诊信号", "msg": "等待数据扫描后自动触发"},
    4: {"label": "深度会诊", "msg": "Agent 生成诊断问题，用户作答"},
    5: {"label": "经营分析报告", "msg": "S1-S10 报告"},
    6: {"label": "经营改善计划", "msg": "加减乘除框架"},
    7: {"label": "机会扫描", "msg": "机会池 + 关键战役"},
    8: {"label": "关键战役", "msg": "道法术器战役卡片"},
}


def _save_steps():
    """Persist step state to disk"""
    try:
        with _step_lock:
            data = {str(k): dict(v) for k, v in _step_state.items()}
        _STEP_FILE.parent.mkdir(parents=True, exist_ok=True)
        _STEP_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        traceback.print_exc()


def _load_steps():
    """Load step state from disk if available"""
    if _STEP_FILE.exists():
        try:
            data = json.loads(_STEP_FILE.read_text(encoding="utf-8"))
            return {int(k): v for k, v in data.items()}
        except Exception:
            traceback.print_exc()
    return None


def _init_steps():
    global _step_state
    # Always start fresh. Pipeline is ephemeral — user uploads data each session.
    with _step_lock:
        _step_state = {}
        for i in range(1, 9):
            _step_state[i] = {
                "status": "active" if i == 1 else "locked",
                "label": _STEP_LABELS.get(i, f"Step{i}"),
                "msg": _STEP_DEFAULTS.get(i, {}).get("msg", ""),
                "error": "",
            }
    _save_steps()


def _set_step(step, status, msg="", error=""):
    with _step_lock:
        if step in _step_state:
            _step_state[step]["status"] = status
            if msg:
                _step_state[step]["msg"] = msg
            _step_state[step]["error"] = str(error) if error else ""
    _save_steps()  # Persist on every change


def _unlock_next(current):
    if current < 8:
        _set_step(current + 1, "active",
                  _STEP_DEFAULTS.get(current + 1, {}).get("msg", ""))


def _ensure_web_dir():
    WEB.mkdir(parents=True, exist_ok=True)
    (WEB / "reports").mkdir(exist_ok=True)
    if not (WEB / "data.js").exists():
        (WEB / "data.js").write_text(
            "window.__JT_FACTS__={};window.__JT_NARRATIONS__={};"
            "window.__JT_CONSULTATION_QUESTIONS__={questions:[]};",
            encoding="utf-8")
    from agent.webapp import INDEX_HTML, APP_JS, STYLES
    (WEB / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (WEB / "app.js").write_text(APP_JS, encoding="utf-8")
    (WEB / "styles.css").write_text(STYLES, encoding="utf-8")


def _has_uploads():
    if not DEFAULT_UPLOAD_DIR.exists():
        return False
    excels = list(DEFAULT_UPLOAD_DIR.glob("*.xlsx"))
    return len(excels) > 0


def _pipeline_running():
    with _step_lock:
        return any(s["status"] == "loading" for s in _step_state.values())


# ── Initialize ──
_ensure_web_dir()
_init_steps()

app = Flask(__name__, static_folder=str(WEB))

# ── Cache control: never cache API responses ──
@app.after_request
def _no_cache(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


# ═══════════════════════════════════════
#  Static file serving
# ═══════════════════════════════════════
@app.route("/")
def index():
    return send_from_directory(WEB, "index.html")


@app.route("/<path:path>")
def static_files(path):
    return send_from_directory(WEB, path)


# ═══════════════════════════════════════
#  API: Health
# ═══════════════════════════════════════
@app.route("/api/health")
def api_health():
    return jsonify({"status": "ok", "timestamp": datetime.now().isoformat()})


# ═══════════════════════════════════════
#  API: Data Upload (Step 1)
# ═══════════════════════════════════════
@app.route("/api/upload", methods=["POST"])
def api_upload():
    if _pipeline_running():
        return jsonify({"error": "流水线正在运行，请等待完成后再上传"}), 409

    DEFAULT_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    uploaded = []
    # Accept ALL .xlsx files regardless of form field name or order.
    # loader.py auto-detects file types by sheet content keywords.
    for field in request.files:
        f = request.files[field]
        if f.filename and f.filename.lower().endswith(".xlsx"):
            save_path = DEFAULT_UPLOAD_DIR / f.filename
            f.save(str(save_path))
            uploaded.append(f.filename)

    if not uploaded:
        return jsonify({"error": "未收到有效的 Excel 文件"}), 400

    shutil.rmtree(str(DEFAULT_OUT_DIR), ignore_errors=True)
    DEFAULT_OUT_DIR.mkdir(parents=True, exist_ok=True)
    (DEFAULT_OUT_DIR / "web").mkdir(parents=True, exist_ok=True)

    _ensure_web_dir()
    _set_step(1, "done", f"已上传 {len(uploaded)} 个文件")
    _unlock_next(1)

    return jsonify({
        "ok": True,
        "uploaded": uploaded,
        "message": f"成功上传 {len(uploaded)} 个文件",
    })


# ═══════════════════════════════════════
#  API: Pipeline Start (Steps 2-3 auto)
# ═══════════════════════════════════════
@app.route("/api/pipeline/start", methods=["POST"])
def api_pipeline_start():
    if _pipeline_running():
        return jsonify({"error": "流水线已在运行中"}), 409

    if not _has_uploads():
        return jsonify({"error": "请先上传数据文件（.xlsx 格式）"}), 400

    data = request.json or {}
    run_llm = data.get("run_llm", True)

    def _run_steps_2_3():
        try:
            # ── Step 2: Load Data ──
            _set_step(2, "loading", "正在加载数据文件…")
            from agent.loader import load_facts
            facts = load_facts(DEFAULT_UPLOAD_DIR)
            from agent.config import BU_NAME
            facts["bu_name"] = BU_NAME
            facts["generated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            DEFAULT_OUT_DIR.mkdir(parents=True, exist_ok=True)
            (DEFAULT_OUT_DIR / "facts.json").write_text(
                json.dumps(facts, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8")

            cats_count = len(facts.get("cats", []))
            trend_count = len(facts.get("trend", []))
            _set_step(2, "done", f"数据加载完成：{cats_count}个品类，{trend_count}个月")
            _unlock_next(2)

            # ── Step 3: Run Rules ──
            _set_step(3, "loading", "正在扫描经营信号…")
            from agent.rules import scan_rules
            from agent.config import TARGET_NET_MARGIN
            hits = scan_rules(facts, TARGET_NET_MARGIN)
            facts["hits"] = hits

            (DEFAULT_OUT_DIR / "facts.json").write_text(
                json.dumps(facts, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8")

            hits_count = len(hits)
            _set_step(3, "done", f"规则扫描完成：{hits_count}条经营信号")
            _unlock_next(3)

            # ── Build initial web with empty narrations ──
            from agent.webapp import build_webapp_standalone
            build_webapp_standalone(WEB, facts, {}, DEFAULT_OUT_DIR)

            _set_step(4, "active", "请参与深度会诊，回答经营诊断问题")

        except Exception as e:
            traceback.print_exc()
            # Mark the currently-loading step as errored with diagnostic info
            for s in [2, 3]:
                if _step_state.get(s, {}).get("status") == "loading":
                    _set_step(s, "error",
                              msg=f"步骤失败: {e}",
                              error=f"步骤{s}执行异常: {e}")
                    break

    threading.Thread(target=_run_steps_2_3, daemon=True).start()

    return jsonify({"ok": True, "message": "流水线已启动（步骤2-3）"})


# ═══════════════════════════════════════
#  Consultation State
# ═══════════════════════════════════════
_consultation_data = {
    "questions": [],
    "answers": {},
    "notes": {},
    "generated": False,
    "analyzed": False,
    "analysis_result": {},
}


# ═══════════════════════════════════════
#  API: Consultation
# ═══════════════════════════════════════
@app.route("/api/consultation/generate", methods=["POST"])
def api_consultation_generate():
    global _consultation_data

    facts_path = DEFAULT_OUT_DIR / "facts.json"
    if not facts_path.exists():
        return jsonify({"error": "请先运行流水线导入数据"}), 400

    _set_step(4, "loading", "正在生成会诊问题…")

    try:
        facts = json.loads(facts_path.read_text(encoding="utf-8"))
    except Exception:
        traceback.print_exc()
        facts = {}

    questions = None
    if DEEPSEEK_API_KEY:
        try:
            questions = _generate_consultation_questions_via_llm(facts)
        except Exception:
            traceback.print_exc()
            questions = None

    if not questions:
        questions = _hardcoded_consultation_questions(facts)

    _consultation_data = {
        "questions": questions,
        "answers": {},
        "notes": {},
        "generated": True,
        "analyzed": False,
        "analysis_result": {},
    }

    _set_step(4, "active", f"已生成 {len(questions)} 道会诊问题，请开始作答")

    return jsonify({
        "ok": True,
        "questions": questions,
        "count": len(questions),
    })


@app.route("/api/consultation/questions", methods=["GET"])
def api_consultation_questions():
    return jsonify({
        "questions": _consultation_data.get("questions", []),
        "answers": _consultation_data.get("answers", {}),
        "notes": _consultation_data.get("notes", {}),
        "generated": _consultation_data.get("generated", False),
        "analyzed": _consultation_data.get("analyzed", False),
    })


@app.route("/api/consultation/analyze", methods=["POST"])
def api_consultation_analyze():
    global _consultation_data

    data = request.json or {}
    answers = data.get("answers", {})
    notes = data.get("notes", {})

    _consultation_data["answers"] = answers
    _consultation_data["notes"] = notes

    _set_step(4, "loading", "正在分析会诊答案…")

    facts = {}
    facts_path = DEFAULT_OUT_DIR / "facts.json"
    if facts_path.exists():
        try:
            facts = json.loads(facts_path.read_text(encoding="utf-8"))
        except Exception:
            traceback.print_exc()

    analysis = {}
    if DEEPSEEK_API_KEY and answers:
        try:
            analysis = _analyze_consultation_via_llm(
                facts, answers, notes, _consultation_data.get("questions", []))
        except Exception:
            traceback.print_exc()
            analysis = _basic_consultation_analysis(
                answers, _consultation_data.get("questions", []))
    else:
        analysis = _basic_consultation_analysis(
            answers, _consultation_data.get("questions", []))

    _consultation_data["analyzed"] = True
    _consultation_data["analysis_result"] = analysis

    (DEFAULT_OUT_DIR / "consultation_answers.json").write_text(
        json.dumps({
            "answers": answers,
            "notes": notes,
            "analysis": analysis,
            "questions": _consultation_data.get("questions", []),
        }, ensure_ascii=False, indent=2),
        encoding="utf-8")

    _set_step(4, "done", f"会诊完成：已回答 {len(answers)} 题")

    # Unlock Steps 5-8
    for s in range(5, 9):
        _set_step(s, "active", _STEP_DEFAULTS.get(s, {}).get("msg", ""))

    return jsonify({
        "ok": True,
        "analysis": analysis,
        "message": f"会诊分析完成，已回答 {len(answers)} 题",
    })


# ═══════════════════════════════════════
#  API: Generate Reports (Steps 5-8)
# ═══════════════════════════════════════
@app.route("/api/pipeline/generate_reports", methods=["POST"])
def api_pipeline_generate_reports():
    if _pipeline_running():
        return jsonify({"error": "流水线已在运行中"}), 409

    facts_path = DEFAULT_OUT_DIR / "facts.json"
    if not facts_path.exists():
        return jsonify({"error": "请先运行流水线导入数据"}), 400

    data = request.json or {}
    run_llm = data.get("run_llm", True)

    def _run_steps_5_8():
        try:
            facts = json.loads(facts_path.read_text(encoding="utf-8"))
            from agent.config import BU_NAME
            hits = facts.get("hits", [])
            bu_name = BU_NAME or facts.get("bu_name", "待导入")

            # ── Step 5: Generate S1-S10 + S0 HTML reports ──
            _set_step(5, "loading", "正在生成经营分析报告…")
            from agent.reports import GENERATORS, gen_overview

            for sid, gen_fn in GENERATORS.items():
                try:
                    html = gen_fn(facts, hits, bu_name)
                    if html and isinstance(html, str) and len(html) > 100:
                        (DEFAULT_OUT_DIR / f"{sid}.html").write_text(
                            html, encoding="utf-8")
                except Exception:
                    traceback.print_exc()

            try:
                overview = gen_overview(facts, hits, bu_name)
                if overview:
                    (DEFAULT_OUT_DIR / "S0_overview.html").write_text(
                        overview, encoding="utf-8")
            except Exception:
                traceback.print_exc()

            _set_step(5, "done", "经营分析报告生成完成（S0-S10）")
            _unlock_next(5)

            # ── Step 6: Generate improve plan ──
            _set_step(6, "loading", "正在生成经营改善计划…")
            from agent.reports import gen_improve_plan

            try:
                plan_html = gen_improve_plan(facts, hits, bu_name)
                if plan_html:
                    (DEFAULT_OUT_DIR / "improve_plan.html").write_text(
                        plan_html, encoding="utf-8")
            except Exception:
                traceback.print_exc()

            _set_step(6, "done", "经营改善计划生成完成")
            _unlock_next(6)

            # ── Step 7: Generate opportunities + campaigns ──
            _set_step(7, "loading", "正在生成机会扫描与关键战役…")
            from agent.opportunity import (
                build_opportunities, build_campaigns, render_opportunity_html,
            )

            opps = build_opportunities(facts, hits)
            campaigns = build_campaigns(facts, opps)
            facts["opps"] = opps
            facts["campaigns"] = campaigns

            try:
                opp_html = render_opportunity_html(
                    bu_name, facts.get("bu", {}).get("ym", ""),
                    opps, campaigns, "")
                if opp_html:
                    (DEFAULT_OUT_DIR / "opportunities.html").write_text(
                        opp_html, encoding="utf-8")
            except Exception:
                traceback.print_exc()

            _set_step(7, "done",
                      f"机会扫描完成：{len(opps)}条机会，{len(campaigns)}场战役")
            _unlock_next(7)

            # ── Step 8: Save campaigns.json ──
            _set_step(8, "loading", "正在保存战役数据…")

            (DEFAULT_OUT_DIR / "campaigns.json").write_text(
                json.dumps(campaigns, ensure_ascii=False, indent=2),
                encoding="utf-8")

            (DEFAULT_OUT_DIR / "facts.json").write_text(
                json.dumps(facts, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8")

            _set_step(8, "done", f"关键战役保存完成：{len(campaigns)}场战役")

            # ── Master report (always generate, LLM-enhanced if available) ──
            master_md = f"## {bu_name} 经营分析总报告\n\n数据截至: {facts.get('bu',{}).get('ym','-')}\n品类数: {len(facts.get('cats',[]))}\n信号数: {len(hits)}\n机会数: {len(opps)}\n\n### 关键指标\n- 月收入: {facts.get('bu',{}).get('rev',0):.0f}万\n- 月净利: {facts.get('bu',{}).get('npf',0):.0f}万\n- 净利率: {facts.get('bu',{}).get('rate',0):.1f}%\n- 外获客率: {facts.get('bu',{}).get('ext_r',0):.1f}%\n\n*启用 DeepSeek 后可获得 AI 深度分析报告。*"

            # ── LLM Narrations (optional enhancement) ──
            narrations = {}
            if run_llm and DEEPSEEK_API_KEY:
                _set_step(8, "loading", "正在调用 DeepSeek 生成深度分析…")
                try:
                    from agent.narrative import (
                        narrative_master, narrative_opportunities)
                    from concurrent.futures import (
                        ThreadPoolExecutor, as_completed)

                    with ThreadPoolExecutor(max_workers=2) as pool:
                        fm = pool.submit(narrative_master, facts, hits)
                        fo = pool.submit(narrative_opportunities, facts, hits)

                        for name, fut in [("MASTER", fm), ("OPP", fo)]:
                            try:
                                result = fut.result(timeout=180)
                                narrations[name] = (
                                    result if isinstance(result, str) else "")
                            except Exception:
                                traceback.print_exc()
                                narrations[name] = ""

                    llm_md = narrations.get("MASTER", "")
                    if llm_md: master_md = llm_md

                    opp_md = narrations.get("OPP", "")
                    if opp_md:
                        opp_html2 = render_opportunity_html(
                            bu_name, facts.get("bu", {}).get("ym", ""),
                            opps, campaigns, opp_md)
                        (DEFAULT_OUT_DIR / "opportunities.html").write_text(
                            opp_html2, encoding="utf-8")

                    _set_step(8, "done",
                              f"DeepSeek 深度分析完成。{len(campaigns)}场战役")
                except Exception:
                    traceback.print_exc()
                    _set_step(8, "done",
                              f"战役已保存（{len(campaigns)}场），LLM叙事未生成")

            # ── Write master report (always, with or without LLM) ──
            (DEFAULT_OUT_DIR / "master_report.md").write_text(master_md, encoding="utf-8")
            master_html = f"<!DOCTYPE html><html><head><meta charset=utf-8><title>经营分析总报告</title><style>body{{font-family:Microsoft YaHei,sans-serif;max-width:900px;margin:0 auto;padding:20px;line-height:1.8;color:#1d1d1f}}h2{{font-size:18px;border-left:4px solid #0071e3;padding-left:10px}}h3{{font-size:15px}}p{{margin:8px 0}}</style></head><body>{master_md.replace(chr(10),'<br>')}</body></html>"
            (DEFAULT_OUT_DIR / "master_report.html").write_text(master_html, encoding="utf-8")

            # ── Rebuild web app ──
            try:
                from agent.webapp import build_webapp_standalone
                build_webapp_standalone(WEB, facts, narrations, DEFAULT_OUT_DIR)
            except Exception:
                traceback.print_exc()

        except Exception as e:
            traceback.print_exc()
            # Mark the currently-loading step as errored with diagnostic info
            for s in range(5, 9):
                if _step_state.get(s, {}).get("status") == "loading":
                    _set_step(s, "error",
                              msg=f"步骤失败: {e}",
                              error=f"步骤{s}执行异常: {e}")
                    break

    threading.Thread(target=_run_steps_5_8, daemon=True).start()

    return jsonify({"ok": True, "message": "报告生成已启动（步骤5-8）"})


# ═══════════════════════════════════════
#  API: Pipeline Status
# ═══════════════════════════════════════
@app.route("/api/pipeline/status")
def api_pipeline_status():
    with _step_lock:
        steps_out = {}
        for k, v in _step_state.items():
            steps_out[str(k)] = {
                "status": v.get("status", "locked"),
                "label": v.get("label", ""),
                "msg": v.get("msg", ""),
                "error": v.get("error", ""),
            }

    return jsonify({
        "steps": steps_out,
        "running": _pipeline_running(),
        "has_uploads": _has_uploads(),
    })


# ═══════════════════════════════════════
#  API: Reset
# ═══════════════════════════════════════
@app.route("/api/pipeline/reset", methods=["POST"])
def api_pipeline_reset():
    if _pipeline_running():
        return jsonify({"error": "流水线正在运行，无法重置"}), 409

    shutil.rmtree(str(DEFAULT_UPLOAD_DIR), ignore_errors=True)
    shutil.rmtree(str(DEFAULT_OUT_DIR), ignore_errors=True)
    DEFAULT_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUT_DIR.mkdir(parents=True, exist_ok=True)
    (DEFAULT_OUT_DIR / "web").mkdir(parents=True, exist_ok=True)

    _ensure_web_dir()
    _init_steps()

    global _consultation_data
    _consultation_data = {
        "questions": [], "answers": {}, "notes": {},
        "generated": False, "analyzed": False, "analysis_result": {},
    }

    return jsonify({"ok": True, "message": "已重置所有数据"})


# ═══════════════════════════════════════
#  API: Facts & Narrations
# ═══════════════════════════════════════
@app.route("/api/facts")
def api_facts():
    facts_path = DEFAULT_OUT_DIR / "facts.json"
    if facts_path.exists():
        return jsonify(json.loads(facts_path.read_text(encoding="utf-8")))
    return jsonify({"error": "No facts data."}), 404


@app.route("/api/narrations")
def api_narrations():
    path = WEB / "narrations.json"
    if path.exists():
        return jsonify(json.loads(path.read_text(encoding="utf-8")))
    return jsonify({}), 200


# ═══════════════════════════════════════
#  API: Chat
# ═══════════════════════════════════════
@app.route("/api/chat", methods=["POST"])
def api_chat():
    if not DEEPSEEK_API_KEY:
        return jsonify({"reply": "未配置 DeepSeek API Key。"})

    data = request.json or {}
    question = data.get("question", "")
    facts_summary = data.get("facts_summary", data.get("context", {}))

    ctx_parts = []
    if isinstance(facts_summary, dict):
        bu = facts_summary.get("bu", {})
        wt = facts_summary.get("water_tower", {})
        cats = facts_summary.get("cats", [])[:8]
        hits = facts_summary.get("hits", [])
        opps = facts_summary.get("opps", [])

        ctx_parts.append(f"事业部: {facts_summary.get('bu_name', '未知')}")
        ctx_parts.append(f"最新月份: {bu.get('ym', '-')} | 品类数: {len(cats)}")
        ctx_parts.append(
            f"月收入: {bu.get('rev', 0):.0f}万 | "
            f"月净利: {bu.get('npf', 0):.0f}万 | "
            f"净利率: {bu.get('rate', 0):.1f}%")
        if wt and wt.get("n"):
            ctx_parts.append(
                f"供水塔: {wt['n']}"
                f"（近5月累计净利{wt.get('cum_np5', 0):.0f}万）")
        reds = [h for h in hits if h.get("level") == "red"][:5]
        if reds:
            ctx_parts.append("严重信号: " + "; ".join(
                f"{h.get('title','')}"
                f"({str(h.get('evidence',''))[:40]})"
                for h in reds))
        if cats:
            ctx_parts.append("Top品类: " + "; ".join(
                f"{c.get('n','')}"
                f"(营收{c.get('rev',0):.0f}万/净利{c.get('np',0):.0f}万)"
                for c in cats[:5]))
        if opps:
            ctx_parts.append("机会池: " + "; ".join(
                f"{o.get('priority','')} {o.get('title','')}"
                for o in opps[:3]))
    elif isinstance(facts_summary, str):
        ctx_parts.append(facts_summary[:3000])

    context_text = "\n".join(ctx_parts)

    system_prompt = (
        "你是高维学堂风格的经营透视分析助手。"
        "你的价值在于把数据翻译成经营判断。\n\n"
        "写作铁律：\n"
        "1. 结论先行——每段以判断句开头，数据随后作为论据\n"
        "2. 因果链句式——用「不是X是Y」「核心矛盾在于」「如果X则Y否则Z」\n"
        "3. 量化可执行——每个建议必须有量化方向或时间节点\n"
        "4. 严禁编造——只用提供的经营数据，缺失处标注「盲区」\n"
        "5. 短段落——每段不超过4行，不要空话套话\n"
        "6. 用中文回答"
    )

    payload = {
        "model": DEEPSEEK_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user",
             "content": f"经营数据背景:\n{context_text}\n\n用户问题: {question}"},
        ],
        "temperature": 0.3,
        "max_tokens": 800,
    }
    try:
        r = req_lib.post(
            f"{DEEPSEEK_BASE_URL}/chat/completions",
            json=payload,
            headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
            timeout=60,
        )
        if r.ok:
            reply = r.json()["choices"][0]["message"]["content"]
            return jsonify({"reply": reply})
        return jsonify({"reply": f"API error: {r.status_code}"})
    except Exception as e:
        return jsonify({"reply": f"Chat unavailable: {e}"})


# ═══════════════════════════════════════
#  API: Export
# ═══════════════════════════════════════
@app.route("/api/export/html/<int:step>")
def api_export_html(step):
    try:
        fp = DEFAULT_OUT_DIR / "facts.json"
        facts = json.loads(fp.read_text(encoding="utf-8")) if fp.exists() else {}
    except Exception:
        facts = {}

    bu_name = facts.get("bu_name", "待导入")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    label = _STEP_LABELS.get(step, f"Step{step}")

    if step == 1:
        fp = DEFAULT_OUT_DIR / "S0_overview.html"
        if not fp.exists():
            return jsonify({"error": "报告文件不存在"}), 404
        return send_file(str(fp), mimetype="text/html; charset=utf-8",
                         as_attachment=True,
                         download_name=f"{bu_name}_{label}_{timestamp}.html")

    if step == 2:
        html = _build_step2_html(facts, bu_name, label, timestamp)
        buf = io.BytesIO(html.encode("utf-8"))
        return send_file(buf, mimetype="text/html; charset=utf-8",
                         as_attachment=True,
                         download_name=f"{bu_name}_{label}_{timestamp}.html")

    return jsonify({"error": "此页面不支持 HTML 导出"}), 400


@app.route("/api/export/report/<report_id>")
def api_export_report(report_id):
    allowed = ({f"S{i}" for i in range(0, 11)}
               | {"master_report", "improve_plan", "opportunities"})
    if report_id not in allowed:
        return jsonify({"error": f"无效报告ID: {report_id}"}), 400
    fname = f"{report_id}.html"
    fp = DEFAULT_OUT_DIR / fname
    if not fp.exists():
        return jsonify({"error": f"报告文件不存在: {fname}"}), 404
    bu_name = "待导入"
    try:
        facts = json.loads(
            (DEFAULT_OUT_DIR / "facts.json").read_text(encoding="utf-8"))
        bu_name = facts.get("bu_name", bu_name)
    except Exception:
        traceback.print_exc()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    return send_file(str(fp), mimetype="text/html; charset=utf-8",
                     as_attachment=True,
                     download_name=f"{bu_name}_{report_id}_{timestamp}.html")


@app.route("/api/export/docx/<int:step>")
def api_export_docx(step):
    if step == 4:
        return jsonify({"error": "深度会诊不可导出"}), 403

    try:
        facts = json.loads(
            (DEFAULT_OUT_DIR / "facts.json").read_text(encoding="utf-8"))
    except Exception:
        facts = {}
    try:
        np = WEB / "narrations.json"
        narrations = json.loads(np.read_text(encoding="utf-8")) if np.exists() else {}
    except Exception:
        narrations = {}

    buf = io.BytesIO()
    _build_docx(step, facts, narrations, buf)
    buf.seek(0)
    bu_name = facts.get("bu_name", "待导入")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    label = _STEP_LABELS.get(step, f"Step{step}")
    return send_file(
        buf,
        mimetype="application/vnd.openxmlformats-officedocument"
                 ".wordprocessingml.document",
        as_attachment=True,
        download_name=f"{bu_name}_{label}_{timestamp}.docx")


# ═══════════════════════════════════════
#  DOCX Builder (from v3)
# ═══════════════════════════════════════
def _build_docx(step, facts, narrations, buf):
    try:
        from docx import Document
        from docx.shared import Pt
    except ImportError:
        buf.write(f"需要安装 python-docx\n\nStep: {step}".encode("utf-8"))
        return

    doc = Document()
    style = doc.styles['Normal']
    font = style.font
    font.name = 'Microsoft YaHei'
    font.size = Pt(11)

    bu_name = facts.get("bu_name", "待导入")
    bu = facts.get("bu", {})
    hits = facts.get("hits", [])
    opps = facts.get("opps", [])
    campaigns = facts.get("campaigns", [])
    label = _STEP_LABELS.get(step, f"Step{step}")

    doc.add_heading(f"{bu_name}  {label}", level=0)
    doc.add_paragraph(
        f"生成时间：{facts.get('generated_at', '-')}"
        f"  数据截至：{bu.get('ym', '-')}")
    doc.add_paragraph("")

    if step == 3:
        mods = {}
        for h in hits:
            mods.setdefault(h.get("module", "其他"), []).append(h)
        for mod_name in sorted(mods.keys()):
            doc.add_heading(mod_name, level=2)
            for h in mods[mod_name]:
                level = h.get("level", "gray")
                level_map = {
                    "red": "red 红色预警", "orange": "orange 橙色关注",
                    "yellow": "yellow 黄色提示", "green": "green 健康",
                    "gray": "一般",
                }
                level_cn = level_map.get(level, level)
                p = doc.add_paragraph()
                p.add_run(f"{level_cn}  {h.get('id', '')}  ").bold = True
                p.add_run(h.get("title", ""))
                if h.get("evidence"):
                    doc.add_paragraph(
                        f"证据：{h['evidence']}", style='List Bullet')
                if h.get("action"):
                    doc.add_paragraph(
                        f"行动建议：{h['action']}", style='List Bullet')

    elif step == 5:
        master_md = narrations.get("MASTER", "")
        doc.add_heading("关键指标", level=2)
        doc.add_paragraph(
            f"月收入：{bu.get('rev', 0):,.0f} 万  "
            f"月净利：{bu.get('npf', 0):,.0f} 万  "
            f"净利率：{bu.get('rate', 0):.1f}%")
        doc.add_paragraph(
            f"毛利率：{bu.get('gp_r', 0):.1f}%  "
            f"外获客率：{bu.get('ext_r', 0):.1f}%  "
            f"获客边际：{bu.get('acq_margin', 0):.1f}pp")
        if master_md:
            doc.add_heading("经营分析总报告（DeepSeek 深度分析）", level=2)
            for line in master_md.splitlines():
                line = line.strip()
                if not line:
                    continue
                if line.startswith("### "):
                    doc.add_heading(line[4:], level=3)
                elif line.startswith("## "):
                    doc.add_heading(line[3:], level=2)
                elif line.startswith("# "):
                    doc.add_heading(line[2:], level=1)
                elif line.startswith("- "):
                    doc.add_paragraph(line[2:], style='List Bullet')
                elif line.startswith("**") and line.endswith("**"):
                    p = doc.add_paragraph()
                    p.add_run(line.strip("*")).bold = True
                elif line == "---":
                    doc.add_paragraph("-" * 40)
                else:
                    doc.add_paragraph(line)

    elif step == 6:
        cats = facts.get("cats", [])
        bad_cats = [c for c in cats
                    if (c.get("acq_margin") or 0) < -5
                    and (c.get("ext") or 0) > 50][:3]
        bad_inc = [i for i in facts.get("incubate", [])
                   if (i.get("cum") or 0) < -200]
        good_cats = [c for c in cats
                     if (c.get("np") or 0) > 50
                     and (c.get("rate") or 0) > 15][:2]
        wt = facts.get("water_tower") or {}

        doc.add_heading("经营改善计划  加减乘除框架", level=2)
        doc.add_paragraph(
            f"数据截至：{bu.get('ym', '-')}  "
            f"品类数：{len(cats)}  目标净利率：25%")

        doc.add_heading("+ 加大投入（做加法）", level=3)
        doc.add_paragraph(
            "内部高ROI流量加码：把内部流量/横复作为下月增量主战场",
            style='List Bullet')
        doc.add_paragraph(
            "后端复购修复：一阶-二阶-三阶-四阶断点单拆",
            style='List Bullet')

        doc.add_heading("- 收缩停止（做减法）", level=3)
        if bad_cats:
            for c in bad_cats:
                doc.add_paragraph(
                    f"外投收缩 {c.get('n', '')}："
                    f"获客边际{c.get('acq_margin', 0):.1f}pp < 0",
                    style='List Bullet')
        if bad_inc:
            for i in bad_inc:
                doc.add_paragraph(
                    f"孵化止血 {i.get('n', '')}："
                    f"累计亏损{i.get('cum', 0):.0f}万",
                    style='List Bullet')

        doc.add_heading("x 复制放大（做乘法）", level=3)
        if good_cats:
            doc.add_paragraph(
                f"盈利品类打法复制："
                f"{'、'.join(c.get('n', '') for c in good_cats)}",
                style='List Bullet')
        if wt.get("n"):
            doc.add_paragraph(
                f"供水塔能力外溢 {wt['n']}", style='List Bullet')

        doc.add_heading("÷ 去除结构障碍（做除法）", level=3)
        for item in [
            "拆除协同障碍：内部计价+横复共享KPI",
            "预算错配矫正：按获客边际利润排序投放预算",
            "去老师单点依赖：方法论文档化+副老师培养",
        ]:
            doc.add_paragraph(item, style='List Bullet')

    elif step == 7:
        doc.add_heading(f"机会池（共 {len(opps)} 条机会）", level=2)
        for o in opps:
            priority = o.get("priority", "P2")
            doc.add_heading(
                f"[{priority}] {o.get('title', '未命名机会')}", level=3)
            for k, lbl in [
                ("future", "未来价值"),
                ("why_now", "为什么是现在"),
                ("why_us", "凭什么是我们"),
                ("next", "下一步行动"),
            ]:
                if o.get(k):
                    doc.add_paragraph(f"{lbl}：{o[k]}", style='List Bullet')

    elif step == 8:
        doc.add_heading(f"关键战役（共 {len(campaigns)} 场）", level=2)
        for c in campaigns:
            doc.add_heading(f"  {c.get('name', '未命名战役')}", level=3)
            if c.get("opp_ref"):
                doc.add_paragraph(f"关联机会：{c['opp_ref']}")
            for k, lbl in [
                ("dao", "道（方向）"),
                ("fa", "法（策略）"),
                ("shu", "术（方法）"),
                ("qi", "器（工具）"),
            ]:
                if c.get(k):
                    doc.add_paragraph(f"{lbl}：{c[k]}", style='List Bullet')

    doc.save(buf)


# ═══════════════════════════════════════
#  Step 2 dynamic HTML export
# ═══════════════════════════════════════
def _build_step2_html(facts, bu_name, label, timestamp):
    import json as _json
    bu = facts.get("bu", {})
    trend = facts.get("trend", [])
    cats = facts.get("cats", [])

    trend_json = _json.dumps(
        [{"ym": t.get("ym", ""), "rev": t.get("rev", 0),
          "npf": t.get("npf", 0)} for t in trend[-12:]],
        ensure_ascii=False)
    cats_json = _json.dumps(
        [{"n": c.get("n", ""), "rev": c.get("rev", 0),
          "np": c.get("np", 0), "rate": c.get("rate", 0)}
         for c in cats],
        ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{bu_name}  {label}</title>
<script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:'Inter',-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;background:#0b1121;color:#e2e8f0;padding:24px 32px;line-height:1.55}}
h1{{font-size:20px;margin-bottom:4px;color:#f1f5f9}}
.meta{{color:#64748b;font-size:12px;margin-bottom:20px}}
.kpi-grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:20px}}
.kpi{{background:linear-gradient(135deg,#111827,#1a2332);border:1px solid #1e293b;border-radius:12px;padding:14px 16px}}
.kpi-label{{font-size:11px;color:#64748b;text-transform:uppercase;letter-spacing:0.03em}}
.kpi-value{{font-size:24px;font-weight:700;color:#f8fafc;margin-top:4px}}
.kpi-sub{{font-size:11px;color:#64748b;margin-top:4px}}
.chart-box{{width:100%;height:460px;margin:16px 0;background:#111827;border:1px solid #1e293b;border-radius:12px;padding:8px}}
.card{{background:#111827;border:1px solid #1e293b;border-radius:12px;padding:16px 20px;margin-bottom:16px}}
.card h3{{font-size:16px;font-weight:600;color:#f1f5f9;margin-bottom:8px}}
.foot{{color:#475569;font-size:11px;margin-top:24px;text-align:center}}
</style></head><body>
<h1>{bu_name}  {label}</h1>
<div class="meta">数据截至：{bu.get('ym', '-')}  |  品类数：{len(cats)}  |  导出时间：{timestamp}</div>
<div class="kpi-grid">
<div class="kpi"><div class="kpi-label">收入 (万)</div><div class="kpi-value">{bu.get('rev', 0):,.0f}</div><div class="kpi-sub">事业部总收入</div></div>
<div class="kpi"><div class="kpi-label">净利 (万)</div><div class="kpi-value">{bu.get('npf', 0):,.0f}</div><div class="kpi-sub">事业部总净利</div></div>
<div class="kpi"><div class="kpi-label">净利率</div><div class="kpi-value">{bu.get('rate', 0):.1f}%</div><div class="kpi-sub">整体利润率</div></div>
<div class="kpi"><div class="kpi-label">外获客率</div><div class="kpi-value">{bu.get('ext_r', 0):.1f}%</div><div class="kpi-sub">外部流量占比</div></div>
</div>
<div class="card"><h3>营收与利润趋势</h3><div id="c1" class="chart-box"></div></div>
<div class="card"><h3>品类利润 Top10</h3><div id="c2" class="chart-box"></div></div>
<div class="card"><h3>品类利润矩阵 <span style="font-weight:400;color:#64748b;font-size:12px">X=营收(万) Y=净利率(%) 气泡=净利规模</span></h3><div id="c3" class="chart-box"></div></div>
<div class="foot">经营透视智能体  {bu_name}  数据扫描报告</div>
<script>
var TREND={trend_json};var CATS={cats_json};
(function(){{
if(!window.echarts)return;
var mo=TREND.map(function(x){{return x.ym;}}),rv=TREND.map(function(x){{return x.rev;}}),np=TREND.map(function(x){{return x.npf;}});
echarts.init(document.getElementById('c1')).setOption({{
tooltip:{{trigger:'axis',backgroundColor:'#111827',borderColor:'#1e293b',textStyle:{{color:'#e2e8f0',fontSize:12}}}},
legend:{{data:['营收','净利'],bottom:5,textStyle:{{color:'#94a3b8',fontSize:11}}}},
grid:{{left:70,right:70,top:35,bottom:60}},
xAxis:{{type:'category',data:mo,axisLabel:{{rotate:45,fontSize:10,color:'#64748b'}},axisLine:{{lineStyle:{{color:'#334155'}}}}}},
yAxis:[{{type:'value',name:'营收(万)',nameTextStyle:{{color:'#64748b',fontSize:10}},splitLine:{{lineStyle:{{color:'#1e293b',type:'dashed'}}}},axisLabel:{{color:'#64748b',fontSize:10}}}},{{type:'value',name:'净利(万)',nameTextStyle:{{color:'#64748b',fontSize:10}},splitLine:{{show:false}},axisLabel:{{color:'#64748b',fontSize:10}}}}],
series:[{{name:'营收',type:'bar',data:rv,itemStyle:{{color:'#3b82f6',borderRadius:[4,4,0,0]}},barWidth:'50%'}},{{name:'净利',type:'line',yAxisIndex:1,data:np,itemStyle:{{color:'#22c55e'}},symbol:'circle',symbolSize:7,lineStyle:{{width:2}}}}]}});
var tc=CATS.slice(0,10);
echarts.init(document.getElementById('c2')).setOption({{
tooltip:{{trigger:'axis',axisPointer:{{type:'shadow'}},backgroundColor:'#111827',borderColor:'#1e293b',textStyle:{{color:'#e2e8f0',fontSize:12}}}},
grid:{{left:140,right:80,top:25,bottom:30}},
xAxis:{{type:'value',splitLine:{{lineStyle:{{color:'#1e293b',type:'dashed'}}}},axisLabel:{{color:'#64748b',fontSize:10}}}},
yAxis:{{type:'category',data:tc.map(function(c){{return c.n;}}).reverse(),axisLabel:{{fontSize:11,color:'#94a3b8'}}}},
series:[{{type:'bar',data:tc.map(function(c){{return c.np;}}).reverse(),itemStyle:{{color:function(p){{return p.value>=0?'#22c55e':'#ef4444';}},borderRadius:[0,4,4,0]}},label:{{show:true,position:'right',fontSize:10,color:'#94a3b8',formatter:function(p){{return p.value.toFixed(0)+'万';}}}}}}]}});
var sc=CATS.slice(0,20).filter(function(c){{return c.rev>10;}}),d=sc.map(function(c){{return{{name:c.n,value:[c.rev,c.rate,c.np]}};}});
echarts.init(document.getElementById('c3')).setOption({{
tooltip:{{formatter:function(p){{return p.data.name+'<br>营收:'+p.data.value[0].toFixed(0)+'万<br>净利率:'+p.data.value[1].toFixed(1)+'%<br>净利:'+p.data.value[2].toFixed(0)+'万';}},backgroundColor:'#111827',borderColor:'#1e293b',textStyle:{{color:'#e2e8f0',fontSize:12}}}},
grid:{{left:85,right:60,top:50,bottom:65}},
xAxis:{{name:'营收(万)',nameLocation:'center',nameGap:35,nameTextStyle:{{color:'#64748b',fontSize:11}},type:'value',splitLine:{{lineStyle:{{color:'#1e293b',type:'dashed'}}}},axisLabel:{{color:'#64748b',fontSize:10}}}},
yAxis:{{name:'净利率(%)',nameLocation:'center',nameGap:45,nameTextStyle:{{color:'#64748b',fontSize:11}},type:'value',splitLine:{{lineStyle:{{color:'#1e293b',type:'dashed'}}}},axisLabel:{{color:'#64748b',fontSize:10}}}},
series:[{{type:'scatter',data:d,symbolSize:function(d){{return Math.max(10,Math.min(55,Math.abs(d[2]/25)));}},itemStyle:{{color:function(p){{return p.data.value[2]>=0?'#22c55e':'#ef4444';}},opacity:0.85}},label:{{show:true,formatter:function(p){{return p.data.name;}},fontSize:9,color:'#94a3b8',position:'top'}},markLine:{{silent:true,data:[{{yAxis:0,lineStyle:{{color:'#475569',type:'dashed'}}}}]}}}}]}});
}})();
</script></body></html>"""


# ═══════════════════════════════════════
#  Consultation Helpers
# ═══════════════════════════════════════
def _hardcoded_consultation_questions(facts):
    bu = facts.get("bu", {})
    cats = facts.get("cats", [])
    rate = bu.get("rate", 0)
    ext_r = bu.get("ext_r", 0)

    questions = [
        {
            "id": "q1", "layer": 1, "layer_name": "止血层",
            "question": (
                f"当前净利率约{rate:.1f}%，离25%的基准线还有差距。"
                "这是主营业务盈利能力偏薄，还是被前端投放和新品孵化吃掉了？"),
            "options": [
                "主营业务盈利能力偏薄",
                "被前端投放和新品孵化吃掉",
                "两者都有",
                "需要进一步分析",
            ],
            "affects": ["S5", "S6", "S10"],
        },
        {
            "id": "q2", "layer": 1, "layer_name": "止血层",
            "question": "你更倾向先收缩止血，还是维持投入做厚LTV？",
            "options": [
                "先收缩止血",
                "维持投入，做厚LTV",
                "两者兼顾，分品类区别对待",
            ],
            "affects": ["S5", "S10"],
        },
        {
            "id": "q3", "layer": 2, "layer_name": "诊断层",
            "question": "复购断崖是真实的，还是第四阶用户基数小数字失真？",
            "options": [
                "断崖真实，是结构性问题",
                "第四阶用户基数小，数字失真",
                "部分品类是真实的，部分不是",
            ],
            "affects": ["S2"],
        },
        {
            "id": "q4", "layer": 2, "layer_name": "诊断层",
            "question": "外部投放首单ROI偏低，是引流设计还是该砍的亏损项？",
            "options": [
                "首单让利、后端回收的引流设计",
                "真正该砍的亏损项",
                "部分渠道是引流设计，部分确实亏损",
            ],
            "affects": ["S3", "S5", "S6"],
        },
        {
            "id": "q5", "layer": 3, "layer_name": "决策层",
            "question": (
                f"外部获客占比约{ext_r:.0f}%，"
                "你更倾向于预算从外部收回投向内部，还是保住外部优化素材？"),
            "options": [
                "预算从外部收回投向内部",
                "保住外部量，优化素材提升ROI",
                "两者并行，逐步过渡",
            ],
            "affects": ["S3", "S5"],
        },
        {
            "id": "q6", "layer": 3, "layer_name": "决策层",
            "question": "交付命脉集中在少数老师身上，是个人影响力还是课程体系？",
            "options": [
                "完全是非他不可的个人影响力",
                "部分是个人IP，部分是课程体系",
                "课程和体系才是核心竞争力",
            ],
            "affects": ["S7", "S1"],
        },
        {
            "id": "q7", "layer": 4, "layer_name": "战略层",
            "question": "对头部老师，你倾向深度绑定IP还是去个人化？",
            "options": [
                "深度绑定打造IP",
                "推进去个人化（方法论文档化）",
                "双轨并行：头部绑定IP+腰部去个人化",
            ],
            "affects": ["S7", "S1"],
        },
        {
            "id": "q8", "layer": 5, "layer_name": "验证层",
            "question": "回顾以上问题，你认为最核心的3个问题是什么？",
            "options": [
                "已明确3个核心问题",
                "需要更多讨论才能确定",
                "问题太多，难以聚焦",
            ],
            "affects": ["S5", "S10"],
        },
    ]

    water = facts.get("water_tower") or {}
    if water and water.get("n") and len(cats) >= 5:
        questions.insert(2, {
            "id": "q2b", "layer": 1, "layer_name": "止血层",
            "question": (
                f"供水塔品类'{water.get('n', '')}'承载了核心利润。"
                "它的健康度如何？是否需要专项防守？"),
            "options": [
                "健康稳定，不需要额外动作",
                "需要专项防守计划",
                "存在隐忧，需进一步诊断",
            ],
            "affects": ["S1", "S5"],
        })

    return questions


def _generate_consultation_questions_via_llm(facts):
    bu = facts.get("bu", {})
    cats = facts.get("cats", [])
    hits = facts.get("hits", [])

    cats_summary = json.dumps(
        [{"n": c.get("n", ""), "rev": c.get("rev", 0),
          "np": c.get("np", 0), "rate": c.get("rate", 0),
          "acq_margin": c.get("acq_margin", 0),
          "tk": c.get("tk", "")} for c in cats[:10]],
        ensure_ascii=False)

    red_hits = [h for h in hits if h.get("level") == "red"][:5]
    hits_summary = json.dumps(
        [{"title": h.get("title", ""),
          "evidence": h.get("evidence", ""),
          "action": h.get("action", "")} for h in red_hits],
        ensure_ascii=False)

    prompt = (
        "你是高维学堂的经营诊断专家。根据以下数据生成5-8个深度会诊问题。\n\n"
        f"事业部概览：\n"
        f"- 最新月份：{bu.get('ym', '')}\n"
        f"- 月收入：{bu.get('rev', 0):.0f}万\n"
        f"- 月净利：{bu.get('npf', 0):.0f}万\n"
        f"- 净利率：{bu.get('rate', 0):.1f}%\n"
        f"- 外获客率：{bu.get('ext_r', 0):.1f}%\n"
        f"- 品类数：{len(cats)}\n\n"
        f"TOP品类：{cats_summary}\n\n"
        f"严重信号：{hits_summary}\n\n"
        "要求：\n"
        "1. 按5层递进（止血-诊断-决策-战略-验证）生成问题\n"
        "2. 每个问题2-4个选项\n"
        "3. 用JSON数组返回，元素：id(q1-q8), layer(1-5), "
        "layer_name, question, options, affects\n"
        "4. 只返回JSON数组，不要其他内容"
    )

    r = req_lib.post(
        f"{DEEPSEEK_BASE_URL}/chat/completions",
        json={
            "model": DEEPSEEK_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.5,
            "max_tokens": 2000,
        },
        headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
        timeout=60,
    )

    if not r.ok:
        raise RuntimeError(f"DeepSeek API error: {r.status_code}")

    content = r.json()["choices"][0]["message"]["content"]

    import re
    json_match = re.search(r'\[[\s\S]*\]', content)
    if json_match:
        questions = json.loads(json_match.group())
        if isinstance(questions, list) and len(questions) >= 3:
            return questions

    raise RuntimeError("Failed to parse LLM questions")


def _analyze_consultation_via_llm(facts, answers, notes, questions):
    bu = facts.get("bu", {})

    qa_text = ""
    for q in questions:
        qid = q.get("id", "")
        ans = answers.get(qid, "未作答")
        note = notes.get(qid, "")
        qa_text += f"Q: {q.get('question', '')}\nA: {ans}\n"
        if note:
            qa_text += f"备注: {note}\n"
        qa_text += "\n"

    prompt = (
        "你是经营诊断专家。分析会诊答案，给出结构化诊断。\n\n"
        f"背景：净利率{bu.get('rate', 0):.1f}%, 月收入{bu.get('rev', 0):.0f}万\n\n"
        f"会诊问答：\n{qa_text}\n"
        "返回JSON：strategy_preference, channel_stance, risk_tolerance, "
        "core_contradictions(列表), top_3_problems(列表), "
        "recommendations(3条), summary(150字内)。只返回JSON。"
    )

    r = req_lib.post(
        f"{DEEPSEEK_BASE_URL}/chat/completions",
        json={
            "model": DEEPSEEK_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "max_tokens": 1000,
            "response_format": {"type": "json_object"},
        },
        headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
        timeout=60,
    )

    if r.ok:
        content = r.json()["choices"][0]["message"]["content"]
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            import re
            m = re.search(r'\{[\s\S]*\}', content)
            if m:
                return json.loads(m.group())

    return _basic_consultation_analysis(answers, questions)


def _basic_consultation_analysis(answers, questions):
    answered_count = len(answers)
    strategy = "未明确"
    for q in questions:
        if q.get("id", "") in answers:
            ans = str(answers[q["id"]])
            if "收缩" in ans:
                strategy = "偏保守——倾向于收缩与止损"
                break

    return {
        "strategy_preference": strategy,
        "channel_stance": "待LLM分析",
        "risk_tolerance": "中性",
        "core_contradictions": ["待LLM深度分析"],
        "top_3_problems": ["待进一步明确"],
        "recommendations": ["完成会诊后由DeepSeek生成具体建议"],
        "summary": f"已回答{answered_count}道会诊问题。建议启用DeepSeek获取深度分析。",
    }


# ═══════════════════════════════════════
#  Entry point
# ═══════════════════════════════════════
def serve_webapp(host="127.0.0.1", port=8765):
    print(f"\n{'=' * 50}")
    print(f"  经营透视智能体 v4 -- 8步锁定仪表板")
    print(f"  http://{host}:{port}")
    print(f"{'=' * 50}\n")
    app.run(host=host, port=port, debug=False)
