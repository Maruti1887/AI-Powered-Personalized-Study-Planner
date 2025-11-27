# app.py — Premium UI Study Planner (single-file)
import streamlit as st
import sqlite3, json, time, urllib.parse
from typing import Optional
from passlib.hash import bcrypt
from duckduckgo_search import DDGS

# Optional CrewAI imports — app falls back to local generators if not available
try:
    from crewai import Agent, Task, Crew, Process, LLM
    from crewai.tools import tool
    CREW_AVAILABLE = True
except Exception:
    CREW_AVAILABLE = False

# --------------------------
# Cosmetic CSS (premium look)
# --------------------------
st.set_page_config(page_title="AI Study Planner — Premium", layout="wide", page_icon="🎓")

CSS = """
<style>
:root{
  --card-bg: #ffffff;
  --accent: #4f46e5;
  --muted: #6b7280;
}
body { font-family: "Inter", "Segoe UI", Roboto, sans-serif; }
header { display:none; }
.css-1d391kg {padding-top: 0rem;} /* remove extra */
.card {
  background: var(--card-bg);
  border-radius: 14px;
  box-shadow: 0 6px 18px rgba(15,23,42,0.06);
  padding: 18px;
  margin-bottom: 16px;
}
.big-button {
  background: linear-gradient(90deg, #6366f1, #8b5cf6);
  color: white !important;
  padding: 10px 18px;
  border-radius: 10px;
  font-weight: 600;
  border: none;
}
.small-muted { color: var(--muted); font-size: 0.9rem; }
.progress-pill { background: linear-gradient(90deg,#ecfeff,#e6fffa); padding:6px 10px; border-radius:999px; display:inline-block; font-weight:600; }
.header-row { display:flex; align-items:center; gap:12px; }
.header-title { font-size:1.25rem; font-weight:700;}
.center-col { display:flex; align-items:center; justify-content:center; flex-direction:column; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

# --------------------------
# DB helpers
# --------------------------
DB = "premium_studyplanner.db"

def conn():
    c = sqlite3.connect(DB, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    c = conn()
    cur = c.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        password_hash TEXT
    )""")
    cur.execute("""
    CREATE TABLE IF NOT EXISTS plans(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        topic TEXT,
        days INTEGER,
        hours INTEGER,
        skeleton_json TEXT,
        final_json TEXT,
        finalized INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")
    cur.execute("""
    CREATE TABLE IF NOT EXISTS progress(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        plan_id INTEGER,
        day_index INTEGER,
        item_index INTEGER,
        checked INTEGER DEFAULT 0
    )""")
    c.commit()
    c.close()

init_db()

# --------------------------
# Session/page state
# --------------------------
if "page" not in st.session_state:
    st.session_state.page = "login"
if "user_id" not in st.session_state:
    st.session_state.user_id = None
if "current_plan_id" not in st.session_state:
    st.session_state.current_plan_id = None

# --------------------------
# Utilities: user & plans
# --------------------------
def create_user(username: str, password: str) -> bool:
    ph = bcrypt.hash(password)
    c = conn()
    cur = c.cursor()
    try:
        cur.execute("INSERT INTO users(username,password_hash) VALUES (?,?)", (username, ph))
        c.commit()
        return True
    except Exception:
        return False
    finally:
        c.close()

def authenticate(username: str, password: str) -> Optional[int]:
    c = conn()
    cur = c.cursor()
    cur.execute("SELECT id, password_hash FROM users WHERE username=?", (username,))
    row = cur.fetchone()
    c.close()
    if not row:
        return None
    ok = bcrypt.verify(password, row["password_hash"])
    return row["id"] if ok else None

def save_skeleton(user_id:int, topic:str, days:int, hours:int, skeleton: list) -> int:
    c = conn()
    cur = c.cursor()
    cur.execute("INSERT INTO plans(user_id,topic,days,hours,skeleton_json,final_json,finalized) VALUES (?,?,?,?,NULL,NULL,0)",
                (user_id, topic, days, hours, json.dumps(skeleton)))
    c.commit()
    pid = cur.lastrowid
    c.close()
    return pid

def update_skeleton(plan_id:int, skeleton):
    c = conn()
    cur = c.cursor()
    cur.execute("UPDATE plans SET skeleton_json=? WHERE id=?", (json.dumps(skeleton), plan_id))
    c.commit(); c.close()

def finalize_plan(plan_id:int, final_json):
    c = conn()
    cur = c.cursor()
    cur.execute("UPDATE plans SET final_json=?, finalized=1 WHERE id=?", (json.dumps(final_json), plan_id))
    c.commit(); c.close()

def get_plan(pid:int):
    c = conn()
    cur = c.cursor()
    cur.execute("SELECT * FROM plans WHERE id=?", (pid,))
    row = cur.fetchone()
    c.close()
    return row

def list_user_plans(user_id:int):
    c = conn()
    cur = c.cursor()
    cur.execute("SELECT * FROM plans WHERE user_id=? ORDER BY created_at DESC", (user_id,))
    rows = cur.fetchall()
    c.close()
    return rows

def set_progress(plan_id:int, day_idx:int, item_idx:int, checked:int):
    c = conn()
    cur = c.cursor()
    cur.execute("SELECT id FROM progress WHERE plan_id=? AND day_index=? AND item_index=?",
                (plan_id, day_idx, item_idx))
    r = cur.fetchone()
    if r:
        cur.execute("UPDATE progress SET checked=? WHERE id=?", (checked, r["id"]))
    else:
        cur.execute("INSERT INTO progress(plan_id,day_index,item_index,checked) VALUES (?,?,?,?)",
                    (plan_id, day_idx, item_idx, checked))
    c.commit(); c.close()

def get_progress(plan_id:int):
    c = conn()
    cur = c.cursor()
    cur.execute("SELECT day_index, item_index, checked FROM progress WHERE plan_id=?", (plan_id,))
    rows = cur.fetchall(); c.close()
    out = {}
    for r in rows:
        out.setdefault(r["day_index"], {})[r["item_index"]] = bool(r["checked"])
    return out

# --------------------------
# Search helper (DuckDuckGo)
# --------------------------
def search_link(query:str):
    try:
        r = DDGS().text(query, max_results=1)
        if r:
            return r[0]["href"]
    except Exception:
        pass
    # fallback
    return "https://www.google.com/search?q=" + urllib.parse.quote(query)

# --------------------------
# Local (fast) generators
# --------------------------
def local_skeleton(topic:str, days:int, hours:int):
    words = topic.split()
    skeleton = []
    for d in range(1, days+1):
        sub = f"{topic} — Part {d}"
        notes = f"Day {d}: Focus on core ideas of {topic}. Learn definitions, examples, and small exercises (approx {hours} hours)."
        skeleton.append({"day":d, "topic":sub, "notes":notes})
    return skeleton

def local_expand(skeleton, hours:int):
    final = []
    for s in skeleton:
        t = s["topic"]
        notes = s["notes"] + " Dive deeper into examples and try small coding problems."
        video_title = f"{t} - Intro"
        video_url = search_link(f"{t} tutorial youtube")
        problem_title = f"{t} practice"
        problem_url = "https://leetcode.com"
        final.append({
            "day": s["day"],
            "topic": t,
            "notes": notes,
            "video_title": video_title,
            "video_url": video_url,
            "problem_title": problem_title,
            "problem_url": problem_url
        })
    return final

# --------------------------
# Optional CrewAI-based generators (use only if CREW_AVAILABLE)
# --------------------------
if CREW_AVAILABLE:
    @tool("web_search")
    def _crew_search(query: str):
        """Search web for a single top result link"""
        try:
            r = DDGS().text(query, max_results=1)
            if r:
                return r[0]["href"]
        except:
            pass
        return "https://www.google.com/search?q=" + urllib.parse.quote(query)

    def crew_skeleton(topic, days, hours):
        try:
            llm = LLM(model="gemini/gemini-2.5-flash")
            teacher = Agent(role="Teacher", goal="Return JSON skeleton", backstory="Return a raw JSON list of objects with day,topic,notes",
                            llm=llm, allow_delegation=False, max_iter=2)
            prompt = f"""Return a raw JSON list of {days} objects with fields: day:int, topic:str, notes:str (2 lines).
Topic: {topic}
Return ONLY raw JSON."""
            task = Task(description=prompt, agent=teacher)
            crew = Crew(agents=[teacher], tasks=[task], process=Process.sequential)
            raw = crew.kickoff()
            cleaned = str(raw).replace("```json","").replace("```","").strip()
            return json.loads(cleaned)
        except Exception:
            return local_skeleton(topic, days, hours)

    def crew_final(skeleton, hours):
        try:
            llm = LLM(model="gemini/gemini-2.5-flash")
            teacher = Agent(role="Teacher", goal="Expand skeleton to detailed plan", backstory="Return raw JSON with video/problem", llm=llm, tools=[_crew_search], allow_delegation=False, max_iter=3)
            prompt = f"""Given skeleton: {json.dumps(skeleton)}. For each day, return object with day,topic,notes,video_title,video_url,problem_title,problem_url. Return ONLY raw JSON."""
            task = Task(description=prompt, agent=teacher)
            crew = Crew(agents=[teacher], tasks=[task], process=Process.sequential)
            raw = crew.kickoff()
            cleaned = str(raw).replace("```json","").replace("```","").strip()
            return json.loads(cleaned)
        except Exception:
            return local_expand(skeleton, hours)

else:
    # fallbacks equal local functions
    crew_skeleton = local_skeleton
    crew_final = local_expand

# --------------------------
# UI: login card (centered)
# --------------------------
def login_view():
    st.markdown('<div style="height:28px"></div>', unsafe_allow_html=True)
    cols = st.columns([1, 1.4, 1])
    with cols[1]:
        st.markdown('<div class="card center-col">', unsafe_allow_html=True)
        st.markdown('<div class="header-row"><div class="header-title">🎓 Welcome to AI Study Planner</div></div>', unsafe_allow_html=True)
        st.write("A smart planner that generates and tracks learning plans.")
        st.markdown("---")
        uname = st.text_input("Username", key="login_user")
        pwd = st.text_input("Password", type="password", key="login_pass")
        c1, c2 = st.columns([1,1])
        with c1:
            if st.button("Sign in", key="signin"):
                uid = authenticate(uname, pwd)
                if uid:
                    st.session_state.user_id = uid
                    st.session_state.page = "home"
                    st.rerun()
                else:
                    st.error("Invalid credentials")
        with c2:
            if st.button("Register", key="goto_register"):
                st.session_state.page = "register"
                st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

# --------------------------
# Register view
# --------------------------
def register_view():
    cols = st.columns([1,1.2,1])
    with cols[1]:
        st.markdown('<div class="card center-col">', unsafe_allow_html=True)
        st.markdown("<h3>Create an account</h3>", unsafe_allow_html=True)
        r_user = st.text_input("Pick username", key="reg_user")
        r_pass = st.text_input("Pick password", type="password", key="reg_pass")
        c1, c2 = st.columns([1,1])
        with c1:
            if st.button("Create account"):
                ok = create_user(r_user, r_pass)
                if ok:
                    st.success("Account created. Please login.")
                    st.session_state.page = "login"
                    st.rerun()
                else:
                    st.error("Username taken or invalid.")
        with c2:
            if st.button("Back to login"):
                st.session_state.page = "login"
                st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

# --------------------------
# Home page (create plan)
# --------------------------
def home_view():
    st.sidebar.markdown("## Account")
    urow = None
    if st.session_state.user_id:
        c = conn()
        cur = c.cursor()
        cur.execute("SELECT username FROM users WHERE id=?", (st.session_state.user_id,))
        urow = cur.fetchone()
        c.close()
    st.sidebar.write(urow["username"] if urow else "Guest")
    if st.sidebar.button("Logout"):
        st.session_state.user_id = None
        st.session_state.page = "login"
        st.rerun()

    # Top header
    hcol1, hcol2 = st.columns([3,1])
    with hcol1:
        st.markdown('<div class="card">', unsafe_allow_html=True)
        st.markdown("<div style='display:flex; justify-content:space-between; align-items:center'>", unsafe_allow_html=True)
        st.markdown("<div><h2>🚀 Create a Study Plan</h2><div class='small-muted'>Generate a skeleton quickly and finalize it when ready.</div></div>", unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)

    # Input form
    with st.form("create_form", clear_on_submit=False):
        left, right = st.columns([2,1])
        topic = left.text_input("Topic (e.g., Data Structures)", value="Data Structures")
        days = left.number_input("Days to complete", 1, 30, 7)
        hours = left.slider("Hours per day", 1, 12, 2)
        # Model selection (premium) — simple dropdown; advanced multi-model could be added
        model_choice = right.selectbox("Generator mode", ["Fast (local)", "AI (if configured)"])
        submitted = st.form_submit_button("Generate Skeleton", help="Creates a light skeleton with topics and small notes")
    if submitted:
        # use crew if requested and available
        if model_choice.startswith("AI") and CREW_AVAILABLE:
            skel = crew_skeleton(topic, days, hours)
        else:
            skel = local_skeleton(topic, days, hours)
        pid = save_skeleton(st.session_state.user_id, topic, days, hours, skel)
        st.session_state.current_plan_id = pid
        st.session_state.page = "skeleton"
        st.rerun()

    # Show user's recent plans in cards
    st.markdown("<div style='height:14px'></div>", unsafe_allow_html=True)
    st.markdown("<div class='card'>", unsafe_allow_html=True)
    st.markdown("<h3>Your Plans</h3>", unsafe_allow_html=True)
    plans = list_user_plans(st.session_state.user_id) if st.session_state.user_id else []
    if not plans:
        st.info("No plans yet — create one to get started!")
    else:
        for p in plans:
            pjson = json.loads(p["skeleton_json"])
            left, mid, right = st.columns([4,1,1])
            with left:
                st.markdown(f"**{p['topic']}** — {p['days']} days")
                st.markdown(f"<div class='small-muted'>Created: {p['created_at']}</div>", unsafe_allow_html=True)
                # show small preview of days
                preview = " • ".join([f"Day{d['day']}:{d['topic'].split('—')[-1].strip()}" for d in pjson[:min(3,len(pjson))]])
                st.markdown(f"<div class='small-muted'>{preview}</div>", unsafe_allow_html=True)
            with mid:
                if st.button("Open", key=f"open_{p['id']}"):
                    st.session_state.current_plan_id = p["id"]
                    st.session_state.page = "skeleton" if not p["finalized"] else "final"
                    st.rerun()
            with right:
                if p["finalized"]:
                    st.markdown("<div class='progress-pill'>Final</div>", unsafe_allow_html=True)
                else:
                    st.markdown("<div class='progress-pill' style='background: linear-gradient(90deg,#eef2ff,#f0f9ff)'>Provisional</div>", unsafe_allow_html=True)
    st.markdown("</div>", unsafe_allow_html=True)

# --------------------------
# Skeleton page (preview + actions)
# --------------------------
def skeleton_view():
    plan = get_plan(st.session_state.current_plan_id)
    if not plan:
        st.error("Plan not found.")
        st.session_state.page = "home"
        st.rerun()

    skel = json.loads(plan["skeleton_json"])
    st.markdown('<div class="card">', unsafe_allow_html=True)
    st.markdown(f"<h2>📝 Skeleton for <strong>{plan['topic']}</strong></h2>", unsafe_allow_html=True)
    st.markdown(f"<div class='small-muted'>Days: {plan['days']} • Hours/day: {plan['hours']}</div>", unsafe_allow_html=True)
    st.markdown("</div>", unsafe_allow_html=True)

    # List skeleton
    for d in skel:
        st.markdown('<div class="card">', unsafe_allow_html=True)
        st.markdown(f"### Day {d['day']}: {d['topic']}")
        st.write(d.get("notes", f"Focus on {d['topic']}"))
        st.markdown("</div>", unsafe_allow_html=True)

    # Action buttons
    c1, c2, c3 = st.columns([1,1,1])
    with c1:
        if st.button("🔄 Regenerate skeleton", key="regen_main"):
            # regenerate via local or crew depending on availability
            p = get_plan(st.session_state.current_plan_id)
            if p:
                if CREW_AVAILABLE:
                    new = crew_skeleton(p["topic"], p["days"], p["hours"])
                else:
                    new = local_skeleton(p["topic"], p["days"], p["hours"])
                update_skeleton(p["id"], new)
                st.experimental_singleton.clear() if hasattr(st, "experimental_singleton") else None
                st.rerun()
    with c2:
        if st.button("⏸️ Back to Home"):
            st.session_state.page = "home"
            st.rerun()
    with c3:
        if st.button("✅ Finalize Plan", key="finalize_main"):
            st.session_state.page = "final"
            st.rerun()

# --------------------------
# Final plan page (detailed with progress)
# --------------------------
def final_view():
    plan = get_plan(st.session_state.current_plan_id)
    if not plan:
        st.error("Plan not found.")
        st.session_state.page = "home"
        st.rerun()

    if not plan["finalized"]:
        with st.spinner("Generating final detailed plan..."):
            skel = json.loads(plan["skeleton_json"])
            if CREW_AVAILABLE:
                final = crew_final(skel, plan["hours"])
            else:
                final = local_expand(skel, plan["hours"])
            finalize_plan(plan["id"], final)
            plan = get_plan(plan["id"])  # reload

    final = json.loads(plan["final_json"])
    prog = get_progress(plan["id"])
    total_items = len(final) * 3
    completed = 0

    st.markdown('<div class="card">', unsafe_allow_html=True)
    st.markdown(f"<h2>📚 Final Plan — {plan['topic']}</h2>", unsafe_allow_html=True)
    st.markdown(f"<div class='small-muted'>Days: {plan['days']} • Hours/day: {plan['hours']}</div>", unsafe_allow_html=True)
    st.markdown("</div>", unsafe_allow_html=True)

    # show metrics top-right
    for idx, day in enumerate(final):
        with st.expander(f"Day {day['day']}: {day['topic']}", expanded=False):
            st.markdown("<div style='display:flex; gap:12px; align-items:center;'>", unsafe_allow_html=True)
            st.markdown(f"<div style='flex:1'><strong>Notes</strong><div class='small-muted'>{day['notes']}</div></div>", unsafe_allow_html=True)
            st.markdown("</div>", unsafe_allow_html=True)

            # Progress checkboxes
            ck1 = prog.get(idx, {}).get(0, False)
            ck2 = prog.get(idx, {}).get(1, False)
            ck3 = prog.get(idx, {}).get(2, False)

            coln, colv, colp = st.columns([2,1,1])
            with coln:
                val = st.checkbox("Mark notes complete", value=ck1, key=f"{plan['id']}_{idx}_0")
                if val != ck1:
                    set_progress(plan["id"], idx, 0, 1 if val else 0)
                    prog = get_progress(plan["id"])
            with colv:
                st.write(f"🎬 [{day['video_title']}]({day['video_url']})")
                val = st.checkbox("Watched", value=ck2, key=f"{plan['id']}_{idx}_1")
                if val != ck2:
                    set_progress(plan["id"], idx, 1, 1 if val else 0)
                    prog = get_progress(plan["id"])
            with colp:
                st.write(f"🧩 [{day['problem_title']}]({day['problem_url']})")
                val = st.checkbox("Solved", value=ck3, key=f"{plan['id']}_{idx}_2")
                if val != ck3:
                    set_progress(plan["id"], idx, 2, 1 if val else 0)
                    prog = get_progress(plan["id"])

    # recalc progress
    prog = get_progress(plan["id"])
    completed = sum([1 for d in prog.values() for v in d.values() if v])
    pct = (completed / total_items) if total_items else 0.0
    st.progress(pct, text=f"{int(pct*100)}% complete")

    st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)
    if st.button("Back to Home"):
        st.session_state.page = "home"
        st.rerun()

# --------------------------
# Routing
# --------------------------
def router():
    if st.session_state.page == "login":
        login_view()
    elif st.session_state.page == "register":
        register_view()
    elif st.session_state.page == "home":
        home_view()
    elif st.session_state.page == "skeleton":
        skeleton_view()
    elif st.session_state.page == "final":
        final_view()
    else:
        st.session_state.page = "login"
        st.rerun()

router()
