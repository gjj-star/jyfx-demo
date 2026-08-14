"""E2E test for 经营透视智能体 v4 — step-locked pipeline"""
import subprocess, time, os, sys, json, requests

BASE = "http://127.0.0.1:8765"
DATA_SRC = r"D:\CC\经营透视智能体反向工程\3\第四事业部2024年6月-2026年06月\第四事业部2024年6月-2026年06月"
PROJ = r"D:\CC\经营透视智能体反向工程\4"
results = []

def check(name, ok, detail=""):
    status = "PASS" if ok else "FAIL"
    results.append((name, status, detail))
    print(f"  [{status}] {name} {detail}")

# 1. Start server
print("1. Starting server...")
proc = subprocess.Popen([sys.executable, "launcher.py"], cwd=PROJ,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(3)

# Wait for health
for i in range(20):
    try:
        r = requests.get(f"{BASE}/api/health", timeout=3)
        if r.ok: break
    except: time.sleep(1)
else:
    print("FAIL: Server did not start")
    proc.kill(); sys.exit(1)
check("Server start", True)

# 2. Reset
print("2. Reset...")
r = requests.post(f"{BASE}/api/pipeline/reset")
check("Reset", r.json().get("ok") == True)

# 3. Upload
print("3. Upload files...")
files = {}
for f in os.listdir(DATA_SRC):
    if not f.endswith(".xlsx"): continue
    p = os.path.join(DATA_SRC, f)
    if "经营数据" in f: files["pnl"] = (f, open(p, "rb"))
    elif "复购" in f: files["repurchase"] = (f, open(p, "rb"))
    elif "孵化" in f: files["incubate"] = (f, open(p, "rb"))
    elif "横向" in f: files["cross"] = (f, open(p, "rb"))
r = requests.post(f"{BASE}/api/upload", files=files)
check("Upload", len(files) == 4, f"{len(files)} files")

# 4. Start pipeline
print("4. Start pipeline (steps 2-3)...")
r = requests.post(f"{BASE}/api/pipeline/start", json={"run_llm": False})
check("Pipeline start", r.json().get("ok") == True)

# 5. Poll
print("5. Polling...")
for i in range(60):
    s = requests.get(f"{BASE}/api/pipeline/status").json()
    steps = s.get("steps", {})
    s2 = steps.get("2", {}).get("status", "?")
    s3 = steps.get("3", {}).get("status", "?")
    s4 = steps.get("4", {}).get("status", "?")
    print(f"   Step2:{s2} Step3:{s3} Step4:{s4}")
    if s4 == "active" and not s.get("running"):
        break
    time.sleep(2)
check("Step 2 done", steps.get("2",{}).get("status") == "done")
check("Step 3 done", steps.get("3",{}).get("status") == "done")
check("Step 4 active", steps.get("4",{}).get("status") == "active")

# 6. Consultation generate
print("6. Generate consultation...")
r = requests.post(f"{BASE}/api/consultation/generate")
qs = r.json().get("questions", [])
check("Consultation questions", len(qs) > 0, f"{len(qs)} questions")

# 7. Consultation analyze
print("7. Analyze answers...")
answers = {}
for q in qs:
    opts = q.get("options", [])
    answers[q["id"]] = opts[0] if opts else "A"
r = requests.post(f"{BASE}/api/consultation/analyze", json={"answers": answers})
check("Consultation complete", r.json().get("ok") == True)

# 8. Generate reports
print("8. Generate reports (steps 5-8)...")
r = requests.post(f"{BASE}/api/pipeline/generate_reports", json={"run_llm": False})
check("Report gen start", r.json().get("ok") == True)

for i in range(60):
    s = requests.get(f"{BASE}/api/pipeline/status").json()
    steps = s.get("steps", {})
    done = sum(1 for v in steps.values() if v.get("status") == "done")
    if not s.get("running") and done >= 8:
        break
    time.sleep(2)
    if i % 5 == 0:
        statuses = ",".join(f"{k}:{v.get('status','?')}" for k, v in sorted(steps.items(), key=lambda x: int(x[0])))
        print(f"   {statuses}")

all_done = all(v.get("status") == "done" for v in steps.values())
check("All steps done", all_done, f"{sum(1 for v in steps.values() if v.get('status')=='done')}/8 done")

# 9. Verify data
print("9. Verify data...")
r = requests.get(f"{BASE}/api/facts")
if r.ok:
    f = r.json()
    check("Categories > 30", len(f.get("cats", [])) > 30, f"{len(f.get('cats',[]))} cats")
    check("Hits > 80", len(f.get("hits", [])) > 80, f"{len(f.get('hits',[]))} hits")
    check("Revenue > 6000", f.get("bu", {}).get("rev", 0) > 6000, f"{f.get('bu',{}).get('rev',0):.0f}w")
else:
    check("Facts API", False, str(r.status_code))

# 10. Verify web pages
print("10. Verify web...")
r = requests.get(f"{BASE}/")
check("Index page", r.ok, f"{len(r.text)} bytes")
r = requests.get(f"{BASE}/api/export/html/2")
check("Export HTML step 2", r.ok)

# 11. Kill server
print("11. Cleanup...")
proc.kill()
proc.wait()

# Summary
print("\n" + "=" * 50)
passed = sum(1 for _, s, _ in results if s == "PASS")
failed = sum(1 for _, s, _ in results if s == "FAIL")
print(f"Results: {passed} PASS, {failed} FAIL ({len(results)} total)")
for name, status, detail in results:
    print(f"  [{status}] {name} {detail}")
print("=" * 50)
sys.exit(0 if failed == 0 else 1)
