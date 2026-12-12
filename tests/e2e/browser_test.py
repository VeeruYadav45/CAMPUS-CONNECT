"""Browser test of the real frontend + the Vercel Python API + local PostgreSQL.

Sign-in is simulated: the dev server accepts "test-<email>" tokens instead of
Microsoft ones (the real verification is covered by auth_e2e.py).
"""
import sys, os, json, time, threading, importlib.util, mimetypes
from http.server import ThreadingHTTPServer
import psycopg
from psycopg import RawCursor
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

REPO, OUT = sys.argv[1], sys.argv[2]
FRONTEND = os.path.join(REPO, "frontend")
conn = psycopg.connect(f"host=127.0.0.1 port={int(os.environ.get('CC_PG_PORT', '55432'))} dbname=neondb user=postgres password=localtest",
                       autocommit=True, cursor_factory=RawCursor)
class UnknownStr(psycopg.adapt.Dumper):
    oid = 0
    def dump(self, obj): return obj.encode()
conn.adapters.register_dumper(str, UnknownStr)
lock = threading.Lock()
for s in [
    "CREATE TABLE students (id SERIAL PRIMARY KEY, name VARCHAR(100) NOT NULL, email VARCHAR(150) UNIQUE NOT NULL, department VARCHAR(50) NOT NULL, year INT NOT NULL, skills TEXT[] DEFAULT '{}', interests TEXT[] DEFAULT '{}')",
    "CREATE TABLE connections (student_a INTEGER REFERENCES students(id) ON DELETE CASCADE, student_b INTEGER REFERENCES students(id) ON DELETE CASCADE, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (student_a, student_b), CHECK (student_a < student_b))",
    "CREATE TABLE groups (id SERIAL PRIMARY KEY, name VARCHAR(150) NOT NULL, description TEXT, admin_id INTEGER REFERENCES students(id) ON DELETE CASCADE, is_project_group BOOLEAN DEFAULT FALSE, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE group_members (group_id INTEGER REFERENCES groups(id) ON DELETE CASCADE, student_id INTEGER REFERENCES students(id) ON DELETE CASCADE, joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (group_id, student_id))",
    "CREATE TABLE posts (id SERIAL PRIMARY KEY, author_id INTEGER REFERENCES students(id), author_name VARCHAR(100), content TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE messages (id SERIAL PRIMARY KEY, sender_id INTEGER REFERENCES students(id), receiver_id INTEGER REFERENCES students(id), content TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)",
]:
    conn.execute(s)
XSS = '<img src=x onerror=document.body.dataset.pwned=1>'
conn.execute("INSERT INTO students (name,email,department,year,skills,interests) VALUES ('Aditya Bagri','aditya@geu.ac.in','CSE',2,'{C++}','{AI}'), ('Mallory','mallory@geu.ac.in',$1,2,'{C++}','{AI}'), ('Ravi','ravi@geu.ac.in','ECE',3,'{C++}','{AI}')", [XSS])
conn.execute("INSERT INTO posts (author_id,author_name,content) VALUES (2,'Mallory','post by someone else'), (1,'Aditya Bagri','hello from python api')")
conn.execute("INSERT INTO connections VALUES (1,2)")
FOUNDER_SEED = True
conn.execute("INSERT INTO project_posts (author_id,author_name,project_title,required_skills,team_size_needed,content) VALUES (1,'Aditya Bagri','Old Title','{C++}',3,'Old Title'), (2,'Mallory','Mallory Project','{AI}',2,'x')") if False else None

spec = importlib.util.spec_from_file_location("api", os.path.join(REPO, "api/index.py"))
api = importlib.util.module_from_spec(spec); spec.loader.exec_module(api)
def real_query(sql, params=None):
    with lock:
        cur = conn.execute(sql, [None if v is None else str(v) for v in (params or [])])
        if cur.description is None: return {"rows": []}
        cols = [d.name for d in cur.description]
        return {"rows": json.loads(json.dumps([dict(zip(cols, r)) for r in cur.fetchall()], default=str))}
api.query_neon = real_query
for s in api.SCHEMA_STATEMENTS: real_query(s)
if os.environ.get("FOUNDER"): conn.execute("INSERT INTO site_roles VALUES (1, 'founder')")
post_requests = []
get_requests = []
# Stands in for Microsoft sign-in: once the test sets the session email, the page
# sends "test-<email>" tokens (injected before the app starts, like a real session).
TEST_JS = b"""<script>
window.getIdToken = async () => { const e = sessionStorage.getItem('geu_student_email'); return e ? 'test-' + e : null; };
</script>"""
def fake_verify(tok):
    if not tok.startswith("test-"): raise api.AuthError("invalid sign-in token")
    return tok[5:], "Aditya Bagri"
api.verify_ms_id_token = fake_verify

class Dev(api.handler):
    def do_GET(self):
        if self.path.startswith("/api/"):
            get_requests.append(self.path.split("?")[0])
            return super().do_GET()
        rel = self.path.split("?")[0].lstrip("/") or "index.html"
        fp = os.path.join(FRONTEND, rel)
        if not os.path.isfile(fp):
            self.send_response(404); self.end_headers(); return
        data = open(fp, "rb").read()
        if rel == "index.html":
            data = data.replace(b"</body>", TEST_JS + b"</body>", 1)
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(fp)[0] or "application/octet-stream")
        self.end_headers(); self.wfile.write(data)
    def do_POST(self):
        post_requests.append(self.path)
        time.sleep(0.8)            # make requests slow like a cold Vercel start
        return super().do_POST()
    def log_message(self, *a): pass

srv = ThreadingHTTPServer(("127.0.0.1", 8090), Dev)
threading.Thread(target=srv.serve_forever, daemon=True).start()

results = []
def check(name, cond, detail=""):
    results.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))

o = webdriver.FirefoxOptions(); o.add_argument("-headless")
d = webdriver.Firefox(options=o); d.set_window_size(1440, 1000)
inject = lambda js: d.execute_script("const s=document.createElement('script'); s.textContent=arguments[0]; document.body.appendChild(s);", js)
try:
    # Signed out: only the public starting page; nothing members-only is requested
    d.get("http://127.0.0.1:8090/")
    WebDriverWait(d, 20).until(lambda x: "landing-active" in x.find_element(By.TAG_NAME, "body").get_attribute("class"))
    time.sleep(2.5)                                   # let the counters finish counting up
    check("signed out: starting page shown", d.find_element(By.ID, "landing").is_displayed())
    check("signed out: no app data loaded", len(d.find_elements(By.CSS_SELECTOR, ".student-card")) == 0)
    check("signed out: only /api/stats requested", set(get_requests) == {"/api/stats"}, get_requests)
    check("signed out: no error toasts", not d.find_elements(By.CSS_SELECTOR, ".toast.error, .toast-error"))
    shown = {e.get_attribute("data-count"): e.text for e in d.find_elements(By.CSS_SELECTOR, "#ld-stats [data-count]")}
    check("starting page shows the real counts", shown.get("students") == "3" and shown.get("posts") == "2" and shown.get("connections") == "1", shown)
    check("members-only: no 'Open local demo' button", not d.find_element(By.ID, "ld-demo-btn").is_displayed())

    # Returning signed-in visitor (Aditya): goes straight into the app
    d.execute_script("sessionStorage.setItem('geu_student_email','aditya@geu.ac.in'); sessionStorage.setItem('geu_student_id','1');")
    d.get("http://127.0.0.1:8090/")
    WebDriverWait(d, 20).until(lambda x: len(x.find_elements(By.CSS_SELECTOR, ".student-card")) == 3)
    check("signed in: starting page skipped", not d.find_element(By.ID, "landing").is_displayed())
    time.sleep(1)
    cards = " ".join(c.text for c in d.find_elements(By.CSS_SELECTOR, ".student-card"))
    check("malicious department shown as plain text", "<img src=x" in cards, cards[:200])
    check("malicious department did NOT run", d.find_element(By.TAG_NAME, "body").get_attribute("data-pwned") is None)

    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="feed"]')); time.sleep(1)
    authors = [e.text for e in d.find_elements(By.CSS_SELECTOR, "#feed-timeline .post-author")]
    check("feed shows author names (not 'Student #undefined')", authors == ["Aditya Bagri", "Mallory"], authors)

    # Simulate a signed-in user, then double-click Publish
    inject("""sessionStorage.setItem('geu_student_email','aditya@geu.ac.in');
              sessionStorage.setItem('geu_student_id','1');
              window.getIdToken = async () => 'test-aditya@geu.ac.in';
              setActiveStudent(1);""")
    time.sleep(0.5)
    before = conn.execute("select count(*) from posts").fetchone()[0]
    d.find_element(By.ID, "feed-post-content").send_keys("double click test")
    inject("const b=document.getElementById('btn-submit-feed-post'); b.click(); b.click(); setTimeout(()=>b.click(),300);")
    time.sleep(4)
    after = conn.execute("select count(*) from posts").fetchone()[0]
    check("double/triple click creates exactly one post", after == before + 1, (before, after, post_requests))
    authors = [e.text for e in d.find_elements(By.CSS_SELECTOR, "#feed-timeline .post-author")]
    check("new post shows signer's name", authors and authors[0] == "Aditya Bagri", authors)
    cards = d.find_elements(By.CSS_SELECTOR, "#feed-timeline .feed-post-card")
    btns = [len(c.find_elements(By.CSS_SELECTOR, ".post-action-btn")) for c in cards]
    names = [c.find_element(By.CSS_SELECTOR, ".post-author").text for c in cards]
    check("Edit+Delete only on my own posts", all((n == 2) == (nm == "Aditya Bagri") for n, nm in zip(btns, names)), list(zip(names, btns)))
    d.save_screenshot(OUT + "/feed_fixed.png")
    if os.environ.get("FOUNDER"):
        check("founder name styled in feed", len(d.find_elements(By.CSS_SELECTOR, "#feed-timeline .founder-name")) >= 1)
        check("founder sees Remove on someone else's post", "Remove" in d.find_elements(By.CSS_SELECTOR, "#feed-timeline .feed-post-card")[-1].text)
        d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="students"]')); time.sleep(1.5)
        d.save_screenshot(OUT + "/founder_students.png")
        raise SystemExit(0 if all(results) else 1)
    before = conn.execute("select count(*) from posts").fetchone()[0]
    inject("window.confirm = () => true;")
    cards[0].find_element(By.CSS_SELECTOR, ".post-action-btn.danger").click()
    time.sleep(3)
    after = conn.execute("select count(*) from posts").fetchone()[0]
    check("Delete button removes my post", after == before - 1, (before, after))
    check("someone else's post untouched", conn.execute("select count(*) from posts where author_id=2").fetchone()[0] == 1)

    # Projects: edit via the modal, delete with confirm (only on my project)
    conn.execute("INSERT INTO project_posts (author_id,author_name,project_title,required_skills,team_size_needed,content) VALUES (1,'Aditya Bagri','Old Title','{C++}',3,'Old Title'), (2,'Mallory','Mallory Project','{AI}',2,'x')")
    inject("refreshAllData()"); time.sleep(2)
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="projects"]')); time.sleep(1)
    mine_id, other_id = [r[0] for r in conn.execute("select id from project_posts order by id").fetchall()]
    inject(f"selectProjectPost({other_id})"); time.sleep(2)
    check("no Edit/Delete on someone else's project", len(d.find_elements(By.CSS_SELECTOR, "#project-active-details .post-action-btn")) == 0)
    inject(f"selectProjectPost({mine_id})"); time.sleep(2)
    d.find_element(By.CSS_SELECTOR, "#project-active-details .post-action-btn:not(.danger)").click(); time.sleep(0.5)
    check("edit modal opens prefilled", d.find_element(By.ID, "proj-title").get_attribute("value") == "Old Title"
          and "Edit Project" in d.find_element(By.CSS_SELECTOR, "#modal-create-project h2").text)
    t = d.find_element(By.ID, "proj-title"); t.clear(); t.send_keys("New Title")
    sk = d.find_element(By.ID, "proj-skills"); sk.clear(); sk.send_keys("C++, Python")
    d.find_element(By.CSS_SELECTOR, '#form-create-project button[type="submit"]').click(); time.sleep(3)
    row = conn.execute("select project_title, required_skills from project_posts where id=$1", [mine_id]).fetchone()
    check("Save Changes updates my project", row[0] == "New Title" and row[1] == ["C++", "Python"], row)
    check("no duplicate project created", conn.execute("select count(*) from project_posts").fetchone()[0] == 2)
    d.find_element(By.ID, "btn-open-create-project").click(); time.sleep(0.5)
    check("'Post New Project' is back in create mode", "Post New Project" in d.find_element(By.CSS_SELECTOR, "#modal-create-project h2").text
          and d.find_element(By.ID, "proj-title").get_attribute("value") == "")
    inject("document.querySelector('#modal-create-project').classList.add('hidden'); window.confirm = () => true;")
    inject(f"selectProjectPost({mine_id})"); time.sleep(2)
    d.find_element(By.CSS_SELECTOR, "#project-active-details .post-action-btn.danger").click(); time.sleep(3)
    check("Delete removes my project only", [r[0] for r in conn.execute("select id from project_posts").fetchall()] == [other_id])

    # Network tab friends list with malicious department
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="network"]')); time.sleep(2)
    fl = d.find_element(By.ID, "active-user-friends-list").text
    check("friends list shows department as text", "<img src=x" in fl, fl)
    check("still nothing executed", d.find_element(By.TAG_NAME, "body").get_attribute("data-pwned") is None)
    # Project team: assemble twice -> one team; picked students are invited, not added
    pid = conn.execute("INSERT INTO project_posts (author_id,author_name,project_title,required_skills,team_size_needed,content) VALUES (1,'Aditya Bagri','Robot','{C++}',3,'Robot') RETURNING id").fetchone()[0]
    inject("refreshAllData()"); time.sleep(2)
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="projects"]')); time.sleep(1)
    inject(f"selectProjectPost({pid})"); time.sleep(3)
    boxes = d.find_elements(By.CSS_SELECTOR, ".candidate-checkbox")
    check("checkboxes start unticked", boxes and not any(b.is_selected() for b in boxes), [b.is_selected() for b in boxes])
    ravi_box = d.find_element(By.CSS_SELECTOR, '.candidate-checkbox[value="3"]'); ravi_box.click()
    d.find_element(By.ID, "btn-create-project-group").click(); time.sleep(4)
    check("first Assemble: one team, Ravi invited (not a member)",
          conn.execute("select count(*) from groups where is_project_group").fetchone()[0] == 1
          and conn.execute("select count(*) from team_invites where status='pending' and student_id=3").fetchone()[0] == 1
          and conn.execute("select count(*) from group_members gm join groups g on g.id=gm.group_id where g.is_project_group").fetchone()[0] == 1)
    card = d.find_element(By.ID, "candidate-card-3").text
    check("Ravi's card now says 'Invited'", "Invited" in card, card)
    btn = d.find_element(By.ID, "btn-create-project-group").text
    check("button changed to 'Invite selected'", "Invite selected" in btn, btn)
    d.find_element(By.ID, "btn-create-project-group").click(); time.sleep(3)
    check("second click creates NO new group", conn.execute("select count(*) from groups where is_project_group").fetchone()[0] == 1)

    # Keyword search (Trie)
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="feed"]')); time.sleep(1)
    box = d.find_element(By.ID, "input-keyword-search"); box.send_keys("pyth"); time.sleep(2.5)
    res = d.find_element(By.ID, "search-results").text
    chips = [c.text for c in d.find_elements(By.CSS_SELECTOR, "#search-suggestions .suggestion-chip")]
    check("typing 'pyth' finds the python post", "hello from python api" in res, res)
    check("autocomplete suggests 'python'", "python" in chips, chips)
    d.find_elements(By.CSS_SELECTOR, "#search-suggestions .suggestion-chip")[0].click(); time.sleep(1.5)
    check("clicking a suggestion completes the word", d.find_element(By.ID, "input-keyword-search").get_attribute("value").startswith("python"))
    box.clear(); box.send_keys("<img src=x onerror=document.body.dataset.pwned=1>"); time.sleep(2.5)
    check("search echo is escaped", d.find_element(By.TAG_NAME, "body").get_attribute("data-pwned") is None)

    # Connection requests UI (signed in as Aditya, connected to Mallory, not to Ravi)
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="students"]')); time.sleep(2)
    def card_text(name):
        for c in d.find_elements(By.CSS_SELECTOR, ".student-card"):
            if name in c.find_element(By.CSS_SELECTOR, ".student-name").text: return c.text
        return ""
    check("connected student shows '✓ Connected'", "Connected" in card_text("Mallory"), card_text("Mallory"))
    check("other student shows '+ Connect'", "+ Connect" in card_text("Ravi"), card_text("Ravi"))
    for c in d.find_elements(By.CSS_SELECTOR, ".student-card"):
        if "Ravi" in c.find_element(By.CSS_SELECTOR, ".student-name").text:
            c.find_element(By.XPATH, ".//button[contains(., 'Connect')]").click()
    time.sleep(3)
    check("clicking Connect sends a request (no instant connection)",
          conn.execute("select count(*) from connection_requests where status='pending'").fetchone()[0] == 1
          and conn.execute("select count(*) from connections").fetchone()[0] == 1)
    check("button turns into 'Requested'", "Requested" in card_text("Ravi"), card_text("Ravi"))
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="network"]')); time.sleep(2)
    check("Requests panel shows the outgoing request", "Ravi" in d.find_element(By.ID, "requests-list").text)
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="messages"]')); time.sleep(2)
    contacts = d.find_element(By.ID, "chat-partners-list").text
    check("chat lists only connections", "Mallory" in contacts and "Ravi" not in contacts, contacts)

    # Unread badge: Mallory writes while Aditya is on another tab
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="feed"]')); time.sleep(1)
    badge = lambda: d.find_element(By.ID, "messages-badge")
    check("no unread badge before any message", "hidden" in badge().get_attribute("class"))
    mid = conn.execute("INSERT INTO messages (sender_id, receiver_id, content) VALUES (2, 1, 'are you free?') RETURNING id").fetchone()[0]
    d.execute_script("document.dispatchEvent(new Event('visibilitychange'))"); time.sleep(2)   # same as coming back to the tab
    check("badge shows 1 unread on Direct Messages", "hidden" not in badge().get_attribute("class") and badge().text == "1", (badge().get_attribute("class"), badge().text))
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="messages"]')); time.sleep(3)
    check("opening the chat shows the message", "are you free?" in d.find_element(By.ID, "chat-messages-thread").text)
    check("opening the chat clears the badge", "hidden" in badge().get_attribute("class"), badge().text)
    row = conn.execute("SELECT last_read_id FROM message_reads WHERE reader_id = 1 AND partner_id = 2").fetchone()
    check("read pointer saved up to that message", row and row[0] == mid, row)

    # About -> starting page with "Back to the app"; sign out -> starting page
    d.execute_script("arguments[0].click()", d.find_element(By.ID, "btn-about")); time.sleep(1.5)
    labels = [b.text for b in d.find_elements(By.CSS_SELECTOR, '[data-landing-action="primary"]') if b.is_displayed()]
    check("About shows the starting page with 'Back to the app'", d.find_element(By.ID, "landing").is_displayed() and any("Back to the app" in t for t in labels), labels)
    d.execute_script("document.querySelector('[data-landing-action=\"primary\"]').click()"); time.sleep(1.5)
    check("'Back to the app' returns to the app", not d.find_element(By.ID, "landing").is_displayed())
    d.execute_script("window.__beforeSignOut = 1; sessionStorage.setItem('msal.fake-account-key', 'x'); handleMicrosoftLogout()")
    WebDriverWait(d, 20).until(lambda x: x.execute_script("return window.__beforeSignOut === undefined && document.readyState === 'complete'")
                               and "landing-active" in x.find_element(By.TAG_NAME, "body").get_attribute("class"))
    time.sleep(1.5)
    check("sign out returns to the starting page", d.find_element(By.ID, "landing").is_displayed()
          and d.execute_script("return sessionStorage.getItem('geu_student_email')") is None)
    check("sign out reloads the page and wipes the whole tab session", d.execute_script("return sessionStorage.length") == 0)
    check("after sign out no student cards or chat contacts remain in the DOM",
          len(d.find_elements(By.CSS_SELECTOR, ".student-card")) == 0
          and len(d.find_elements(By.CSS_SELECTOR, "#chat-partners-list .chat-contact, #chat-partners-list [data-partner-id]")) == 0
          and "Mallory" not in d.find_element(By.ID, "chat-partners-list").get_attribute("innerHTML")
          and "hello from python api" not in d.find_element(By.ID, "feed-timeline").get_attribute("innerHTML"))
    check("starting page: pixel cat hidden", not any(e.is_displayed() for e in d.find_elements(By.CSS_SELECTOR, ".cat-companion-wrapper")))

    # First sign-in of a brand-new student: profile created empty, then "Complete your profile"
    inject("""window.getIdToken = async () => { const e = sessionStorage.getItem('geu_student_email'); return e ? 'test-' + e : null; };
              window.handleMicrosoftLogin = () => onMicrosoftAuthSuccess('New Student', 'newbie@geu.ac.in');""")
    d.execute_script("document.querySelector('[data-landing-action=\"primary\"]').click()"); time.sleep(4)
    row = conn.execute("SELECT skills, interests FROM students WHERE email = 'newbie@geu.ac.in'").fetchone()
    check("new profile starts with no fake skills/interests", row is not None and list(row[0]) == [] and list(row[1]) == [], row)
    check("'Complete your profile' opens for a new student", d.find_element(By.ID, "modal-onboarding").is_displayed())
    d.find_element(By.ID, "onb-department").send_keys("ECE")
    d.execute_script("const s=document.getElementById('onb-year'); s.value='3'; s.dispatchEvent(new Event('change'));")
    d.find_element(By.ID, "onb-skills-input").send_keys("Rust\n")
    d.find_element(By.ID, "onb-interests-input").send_keys("Robotics\n")
    d.find_element(By.ID, "onb-save").click(); time.sleep(4)
    row = conn.execute("SELECT department, year, skills, interests FROM students WHERE email = 'newbie@geu.ac.in'").fetchone()
    check("saving the profile stores department, year, skills, interests", row and row[0] == "ECE" and row[1] == 3 and list(row[2]) == ["Rust"] and list(row[3]) == ["Robotics"], row)
    check("profile step closes after saving", not d.find_element(By.ID, "modal-onboarding").is_displayed())
    check("fresh sign-in ends inside the app", not d.find_element(By.ID, "landing").is_displayed()
          and len(d.find_elements(By.CSS_SELECTOR, ".student-card")) >= 3)

    # Signed-in student with no skills and no interests: step is offered although isNew is false
    sid = conn.execute("INSERT INTO students (name,email,department,year,skills,interests) VALUES ('Empty','empty@geu.ac.in','CSE',2,'{}','{}') RETURNING id").fetchone()[0]
    d.execute_script("sessionStorage.clear(); sessionStorage.setItem('geu_student_email','empty@geu.ac.in'); sessionStorage.setItem('geu_student_id', arguments[0]);", str(sid))
    d.get("http://127.0.0.1:8090/")
    WebDriverWait(d, 20).until(lambda x: x.find_element(By.ID, "modal-onboarding").is_displayed())
    check("empty profile gets the profile step even when not new", d.find_element(By.ID, "modal-onboarding").is_displayed())
    check("app behind the profile step is inert", d.execute_script("return document.getElementById('navbar').inert && document.querySelector('.app-layout').inert"))
    d.execute_script("document.getElementById('onb-error').textContent='stale'; document.getElementById('onb-error').hidden=false;")
    d.execute_script("document.getElementById('modal-onboarding').dispatchEvent(new MouseEvent('click',{bubbles:true})); document.activeElement && document.activeElement.blur();")
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.keys import Keys
    ActionChains(d).send_keys(Keys.TAB).perform(); time.sleep(0.3)
    check("Tab with focus outside the modal is pulled back into it", d.execute_script("return document.getElementById('modal-onboarding').contains(document.activeElement)"))
    d.find_element(By.ID, "onb-skip").click(); time.sleep(0.8)
    check("Skip closes the profile step", not d.find_element(By.ID, "modal-onboarding").is_displayed())
    act = d.execute_script("const a=document.activeElement; return {tag:a.tagName, vis: !!(a.offsetParent||a.getClientRects().length)}")
    check("after Skip, focus is on a visible element", act["tag"] != "BODY" and act["vis"], act)
    check("app is no longer inert after Skip", not d.execute_script("return document.getElementById('navbar').inert || document.querySelector('.app-layout').inert"))
    d.get("http://127.0.0.1:8090/"); time.sleep(4)
    check("after Skip the step is not offered again in this tab session", not d.find_element(By.ID, "modal-onboarding").is_displayed())
finally:
    d.quit(); srv.shutdown()
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
