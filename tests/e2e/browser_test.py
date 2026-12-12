"""Browser test of the real frontend + the Vercel Python API + local PostgreSQL.

Sign-in is simulated: the dev server accepts "test-<email>" tokens instead of
Microsoft ones (the real verification is covered by auth_e2e.py).
"""
import sys, os, json, time, threading, importlib.util, mimetypes, struct, zlib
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
# the seeded students predate profiles: give them handles (the server backfills real rows the same way)
conn.execute("UPDATE students SET handle = CASE id WHEN 1 THEN 'aditya.bagri' WHEN 2 THEN 'mallory' ELSE 'ravi' END WHERE handle IS NULL")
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

def make_png(path, w=300, h=200):
    raw = b"".join(b"\x00" + b"".join(bytes([x * 255 // w, y * 255 // h, 160]) for x in range(w)) for y in range(h))
    def chunk(t, data): return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xffffffff)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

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
    d.execute_script("location.hash = '#/u/aditya.bagri'"); time.sleep(1)
    check("signed out: a profile address just shows the starting page", d.find_element(By.ID, "landing").is_displayed()
          and not d.find_element(By.ID, "tab-profile").is_displayed())
    d.refresh(); time.sleep(2.5)
    check("signed out, fresh load on a profile address: still the starting page, nothing members-only requested",
          d.find_element(By.ID, "landing").is_displayed() and set(get_requests) == {"/api/stats"}, get_requests)
    d.execute_script("location.hash = ''; history.replaceState(null, '', location.pathname)")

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

    # ---------------------------------------------------------------- profiles
    def visible(sel): return [e for e in d.find_elements(By.CSS_SELECTOR, sel) if e.is_displayed()]
    def wait_for(fn, t=12):
        try: WebDriverWait(d, t).until(lambda x: fn()); return True
        except Exception: return False
    def pane_text(): return d.find_element(By.ID, "tab-profile").text
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="students"]')); time.sleep(1.5)
    link = [e for e in d.find_elements(By.CSS_SELECTOR, ".student-card .student-name a.profile-link") if "Mallory" in e.text][0]
    link.click()
    check("clicking a student's name opens their profile at #/u/<handle>", wait_for(lambda: d.current_url.endswith("#/u/mallory") and d.find_element(By.ID, "tab-profile").is_displayed()), d.current_url)
    check("someone else's profile: no Edit profile, shows Connected + Message", "Edit profile" not in pane_text() and "Connected" in pane_text() and "Message" in pane_text(), pane_text()[:200])
    check("profile shows @handle and plain-text department", "@mallory" in pane_text() and "<img src=x" in pane_text())
    check("profile name is a verified name, not editable here", not d.find_elements(By.CSS_SELECTOR, "#tab-profile input"))
    d.back()
    check("Back returns to the previous view", wait_for(lambda: d.find_element(By.ID, "tab-students").is_displayed() and not d.find_element(By.ID, "tab-profile").is_displayed()))
    d.execute_script("location.hash = '#/u/ravi'"); time.sleep(1)
    check("a stranger's profile shows the request state", "Requested" in pane_text() and "Message" not in pane_text(), pane_text()[:200])
    d.execute_script("location.hash = '#/u/id/2'"); time.sleep(1)
    check("#/u/id/<id> opens a profile too", "Mallory" in pane_text())

    inject("updateMsAuthUI('Aditya Bagri', 'aditya@geu.ac.in')"); time.sleep(0.5)   # top bar as after a real sign-in
    d.find_element(By.ID, "btn-my-profile").click()
    check("My profile opens my own profile", wait_for(lambda: d.current_url.endswith("#/u/aditya.bagri") and "Edit profile" in pane_text()), d.current_url)
    check("own profile shows no Connect button", "Connect" not in pane_text().replace("connections", ""))
    d.find_element(By.ID, "btn-edit-profile").click(); time.sleep(0.5)
    check("Edit profile opens the editor with my handle", d.find_element(By.ID, "modal-edit-profile").is_displayed() and d.find_element(By.ID, "edit-handle").get_attribute("value") == "aditya.bagri")
    check("name is not an editable field", not d.find_elements(By.ID, "edit-name"))
    n0 = len(post_requests)
    h = d.find_element(By.ID, "edit-handle"); h.clear(); h.send_keys("@Aditya Bagri")
    check("handle with a space: clear inline message", "space" in d.find_element(By.ID, "ep-handle-msg").text.lower(), d.find_element(By.ID, "ep-handle-msg").text)
    d.find_element(By.ID, "ep-save").click(); time.sleep(1.5)
    check("handle with a space: nothing sent, editor stays open", len(post_requests) == n0 and d.find_element(By.ID, "modal-edit-profile").is_displayed(), post_requests[n0:])
    h.clear(); h.send_keys("mallory")
    check("handle used by someone else: inline 'taken', no request", "taken" in d.find_element(By.ID, "ep-handle-msg").text.lower())
    d.find_element(By.ID, "ep-save").click(); time.sleep(1.5)
    check("taken handle: nothing saved", len(post_requests) == n0 and conn.execute("select handle from students where id=1").fetchone()[0] == "aditya.bagri")
    # somebody else claims 'racer' after this page loaded: the server's 409 still reaches the form
    conn.execute("UPDATE students SET handle='racer' WHERE id=3")
    h.clear(); h.send_keys("racer")
    d.find_element(By.ID, "ep-save").click(); time.sleep(3)
    check("lost race (server 409): inline 'taken', nothing saved", "taken" in d.find_element(By.ID, "ep-handle-msg").text.lower()
          and conn.execute("select handle from students where id=1").fetchone()[0] == "aditya.bagri" and d.find_element(By.ID, "modal-edit-profile").is_displayed())
    conn.execute("UPDATE students SET handle='ravi' WHERE id=3")
    h.clear(); h.send_keys("Aditya.Dev")
    d.find_element(By.ID, "edit-bio").send_keys(XSS)
    for bad in ("javascript:alert(1)", "http://example.com", "data:text/html,x"):
        n1 = len(post_requests)
        l0 = d.find_element(By.ID, "edit-link-0"); l0.clear(); l0.send_keys(bad)
        d.find_element(By.ID, "ep-save").click(); time.sleep(1.2)
        check(f"link '{bad[:12]}' refused in the form", len(post_requests) == n1 and "https://" in d.find_element(By.ID, "ep-links-error").text, d.find_element(By.ID, "ep-links-error").text)
    l0.clear(); l0.send_keys("https://github.com/aditya")
    d.find_element(By.ID, "ep-save").click()
    check("valid save closes the editor", wait_for(lambda: not d.find_element(By.ID, "modal-edit-profile").is_displayed(), 20))
    time.sleep(1.5)
    row = conn.execute("select handle, bio, links from students where id=1").fetchone()
    check("handle is lower-cased and saved; bio and link stored", row[0] == "aditya.dev" and row[1] == XSS and list(row[2]) == ["https://github.com/aditya"], row)
    check("address and profile update after saving", d.current_url.endswith("#/u/aditya.dev") and "@aditya.dev" in pane_text(), (d.current_url, pane_text()[:120]))
    check("bio is shown as text and did not run", "<img src=x" in d.find_element(By.CSS_SELECTOR, "#tab-profile .pf-bio").text and d.find_element(By.TAG_NAME, "body").get_attribute("data-pwned") is None)
    a = d.find_elements(By.CSS_SELECTOR, "#tab-profile .pf-links a")
    check("link is shown only as a safe https link", len(a) == 1 and a[0].get_attribute("href") == "https://github.com/aditya"
          and "noopener" in a[0].get_attribute("rel") and "nofollow" in a[0].get_attribute("rel") and a[0].get_attribute("target") == "_blank")
    check("no javascript: / http: / data: anchors rendered anywhere", not d.find_elements(By.CSS_SELECTOR, 'a[href^="javascript:"], a[href^="data:"], a[href^="http:"]'))

    # photo: not-an-image files are refused in the browser; a real PNG is cropped and stored
    d.find_element(By.ID, "btn-edit-profile").click(); time.sleep(0.5)
    d.execute_script("const f=document.getElementById('edit-photo-file'); f.hidden=false; f.style.display='block';")
    fi = d.find_element(By.ID, "edit-photo-file")
    notes = OUT + "/notes.txt"; open(notes, "w").write("hello")
    fake = OUT + "/fake.jpg"; open(fake, "wb").write(b"%PDF-1.4 not really a jpeg" * 20)
    huge = OUT + "/huge.png"; open(huge, "wb").write(b"\x89PNG\r\n\x1a\n" + b"\0" * (16 * 1024 * 1024))
    n2 = len(post_requests)
    for label, path, want in (("a text file", notes, "isn't a photo"), ("a PDF renamed .jpg", fake, "read that image"), ("a 16 MB image", huge, "15 MB")):
        fi.send_keys(path); time.sleep(1)
        msg = d.find_element(By.ID, "ep-photo-error")
        check(f"photo: {label} is refused with a clear message", msg.is_displayed() and want in msg.text, msg.text)
    check("photo: refused files sent no upload and opened no crop", len(post_requests) == n2 and not d.find_element(By.ID, "ep-crop").is_displayed(), post_requests[n2:])
    png = OUT + "/photo.png"; make_png(png)
    fi.send_keys(png); time.sleep(1)
    check("photo: a PNG opens the crop area", d.find_element(By.ID, "ep-crop").is_displayed() and not d.find_element(By.ID, "ep-photo-error").is_displayed())
    from selenium.webdriver.common.action_chains import ActionChains as AC
    d.execute_script("const z=document.getElementById('edit-photo-zoom'); z.value='1.8'; z.dispatchEvent(new Event('input'))")
    cv = d.find_element(By.ID, "ep-crop-canvas")
    AC(d).move_to_element(cv).click_and_hold().move_by_offset(-30, -10).release().perform(); time.sleep(0.3)
    d.save_screenshot(OUT + "/editor_crop_1440.png")
    d.find_element(By.ID, "ep-save").click()
    check("photo: saving closes the editor", wait_for(lambda: not d.find_element(By.ID, "modal-edit-profile").is_displayed(), 25))
    time.sleep(1.5)
    av = conn.execute("select mime, length(data) from student_avatars where student_id=1").fetchone()
    check("photo: 256x256 image stored (small, webp or jpeg)", av and av[0] in ("image/webp", "image/jpeg") and av[1] < 150 * 1024, av)
    imgs = d.find_elements(By.CSS_SELECTOR, "#tab-profile .pf-ring img")
    check("photo: shown on my profile", len(imgs) == 1 and imgs[0].get_attribute("src").split("/api/avatars/")[-1].isalnum()
          and d.execute_script("return arguments[0].naturalWidth", imgs[0]) == 256)
    d.save_screenshot(OUT + "/own_profile_1440.png")
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="students"]')); time.sleep(1.5)
    card_img = [c.find_elements(By.CSS_SELECTOR, ".av img") for c in d.find_elements(By.CSS_SELECTOR, ".student-card") if "Aditya" in c.text]
    check("photo: directory card shows it as an <img>", card_img and len(card_img[0]) == 1 and card_img[0][0].get_attribute("src").find("/api/avatars/") > 0)
    d.execute_script("document.querySelector('.student-card .av img').src = '/api/avatars/' + '0'.repeat(32)"); time.sleep(1.5)
    check("photo: a missing photo falls back to the monogram", not [c for c in d.find_elements(By.CSS_SELECTOR, ".student-card") if "Aditya" in c.text and c.find_elements(By.CSS_SELECTOR, ".av img")]
          and [c for c in d.find_elements(By.CSS_SELECTOR, ".student-card") if "Aditya" in c.text and c.find_element(By.CSS_SELECTOR, ".av-mono").is_displayed()])
    check("avatar also shown in the top bar and feed", d.execute_script("return document.querySelectorAll('#ms-user-avatar .av, #feed-creator-avatar .av').length") >= 2)

    # Same frontend on the local C++ server: no handle/bio/links/avatarUrl
    inject("State.students = State.students.map(({handle, bio, links, avatarUrl, ...r}) => r); renderStudentsGrid(); openProfile(1);")
    time.sleep(1.5)
    check("without profile fields: links use #/u/id/<id>, monogram avatars, no errors",
          d.current_url.endswith("#/u/id/1") and "Edit profile" in pane_text() and not d.find_elements(By.CSS_SELECTOR, "#tab-profile img"))
    d.find_element(By.ID, "btn-edit-profile").click(); time.sleep(0.5)
    check("without profile fields: editor hides handle/bio/links/photo",
          d.find_element(By.ID, "edit-department").is_displayed() and not d.find_element(By.ID, "edit-handle").is_displayed()
          and not d.find_element(By.ID, "edit-bio").is_displayed() and not d.find_element(By.ID, "ep-photo-choose").is_displayed())
    d.find_element(By.ID, "btn-cancel-edit-profile").click()

    # reload on the address reopens the profile; unknown handle -> not found; Back
    d.execute_script("location.hash = '#/u/aditya.dev'"); time.sleep(0.5)
    d.refresh()
    check("reloading #/u/<handle> reopens that profile", wait_for(lambda: d.find_element(By.ID, "tab-profile").is_displayed() and "@aditya.dev" in pane_text(), 25), d.current_url)
    d.execute_script("location.hash = '#/u/nobody.here'"); time.sleep(1)
    check("unknown handle shows 'Profile not found'", "Profile not found" in pane_text())
    d.execute_script("location.hash = ''"); time.sleep(1)
    check("clearing the address leaves the profile view", not d.find_element(By.ID, "tab-profile").is_displayed())
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '.nav-item[data-tab="feed"]')); time.sleep(1)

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

    # ------------------------------------------------------------------ phone layout
    # Headless Firefox cannot go narrower than ~500px, which is still <= 860px, so the phone layout applies.
    from selenium.webdriver.common.keys import Keys as K
    d.set_window_size(500, 900)
    conn.execute("INSERT INTO messages (sender_id, receiver_id, content) VALUES (2, 1, 'phone: unread hello')")
    conn.execute("INSERT INTO connection_requests (from_id, to_id) VALUES (3, 1)")
    d.execute_script("sessionStorage.clear(); sessionStorage.setItem('geu_student_email','aditya@geu.ac.in'); sessionStorage.setItem('geu_student_id','1'); sessionStorage.setItem('cc_onb_skipped','1');")
    d.get("http://127.0.0.1:8090/")
    WebDriverWait(d, 30).until(lambda x: len(x.find_elements(By.CSS_SELECTOR, ".student-card")) >= 3)
    time.sleep(2.5)
    inject("updateMsAuthUI('Aditya Bagri', 'aditya@geu.ac.in')"); time.sleep(0.5)
    shown = lambda sel: d.find_element(By.CSS_SELECTOR, sel).is_displayed()
    no_hscroll = lambda: d.execute_script("return document.documentElement.scrollWidth <= window.innerWidth")
    classes = lambda sel: d.find_element(By.CSS_SELECTOR, sel).get_attribute("class")
    tabbar_box = lambda: d.execute_script("const r=document.getElementById('m-tabbar').getBoundingClientRect(); return [r.top, r.bottom, r.height]")
    check("phone: bottom bar visible, sidebar and its stats box hidden", shown("#m-tabbar") and not shown(".sidebar") and not shown("#sidebar-stats-box"))
    check("phone: bar has Feed, Students, Projects, Messages, More",
          [b.find_element(By.CSS_SELECTOR, ".m-tab-label").text for b in d.find_elements(By.CSS_SELECTOR, "#m-tabbar .m-tab")] == ["Feed", "Students", "Projects", "Messages", "More"])
    check("phone: every bar target is at least 44px", all(b.size["height"] >= 44 and b.size["width"] >= 44 for b in d.find_elements(By.CSS_SELECTOR, "#m-tabbar .m-tab")))
    check("phone: top bar is compact (no C++ ENGINE, status, email chip, Sign Out, About); avatar shown",
          not shown(".brand-badge") and not shown(".nav-status") and not shown(".ms-badge") and not shown("#btn-ms-logout") and not shown("#btn-about")
          and shown("#btn-my-profile") and d.find_element(By.CSS_SELECTOR, "#btn-my-profile .av") is not None)
    check("phone: Messages tab shows the unread badge", shown("#m-badge-messages") and d.find_element(By.ID, "m-badge-messages").text == "1",
          (classes("#m-badge-messages"), d.find_element(By.ID, "m-badge-messages").text))
    check("phone: More tab shows a dot while a connection request is waiting", shown("#m-dot-more"))
    check("phone: Social Network Graph row in the sheet carries the requests count",
          d.find_element(By.ID, "m-badge-requests").get_attribute("textContent") == "1" and "hidden" not in classes("#m-badge-requests"))

    for tab, pane in (("feed", "tab-feed"), ("students", "tab-students"), ("projects", "tab-projects"), ("messages", "tab-messages")):
        d.find_element(By.CSS_SELECTOR, f'#m-tabbar .m-tab[data-m-tab="{tab}"]').click(); time.sleep(1.5)
        check(f"phone: bottom '{tab}' tab shows its pane, highlights, and the sidebar item follows",
              d.find_element(By.ID, pane).is_displayed() and "active" in classes(f'#m-tabbar .m-tab[data-m-tab="{tab}"]')
              and "active" in classes(f'.sidebar .nav-item[data-tab="{tab}"]')
              and len(d.find_elements(By.CSS_SELECTOR, "#m-tabbar .m-tab.active")) == 1)
        check(f"phone: no horizontal scroll on {tab}", no_hscroll(), d.execute_script("return [document.documentElement.scrollWidth, window.innerWidth]"))
        d.save_screenshot(OUT + f"/phone_{tab}.png")
        if tab == "students":
            w = d.find_element(By.CSS_SELECTOR, ".student-card").size["width"]
            check("phone: directory cards use the full width (single column)", w >= 500 - 2 * 16 - 20, w)
        if tab == "messages":
            check("phone messages: the contact list fills the screen and no thread is open",
                  shown("#chat-partners-list") and not shown("#chat-main-area") and "are you free?" not in d.find_element(By.ID, "chat-messages-thread").text)
            check("phone messages: opening the tab did not mark the unread chat as read",
                  conn.execute("SELECT count(*) FROM messages WHERE content='phone: unread hello'").fetchone()[0] == 1
                  and (conn.execute("SELECT last_read_id FROM message_reads WHERE reader_id=1 AND partner_id=2").fetchone() or [0])[0]
                  < conn.execute("SELECT id FROM messages WHERE content='phone: unread hello'").fetchone()[0])
            d.find_element(By.CSS_SELECTOR, ".chat-partner-item").click(); time.sleep(2.5)
            check("phone messages: tapping a contact opens the thread full-screen with a back button",
                  shown("#chat-main-area") and not shown("#chat-partners-list") and shown("#chat-back"))
            comp = d.execute_script("const r=document.getElementById('chat-form').getBoundingClientRect(); return [r.top, r.bottom]")
            bt = tabbar_box()
            check("phone messages: the composer sits above the bottom bar, fully on screen", comp[1] <= bt[0] + 1 and comp[0] >= 0, (comp, bt))
            check("phone messages: no horizontal scroll in the thread", no_hscroll())
            d.save_screenshot(OUT + "/phone_thread.png")
            d.find_element(By.ID, "chat-back").click(); time.sleep(0.8)
            check("phone messages: back returns to the contact list", shown("#chat-partners-list") and not shown("#chat-main-area"))

    # More sheet
    d.find_element(By.ID, "m-tab-more").click(); time.sleep(0.8)
    check("phone: More opens the sheet with its five items",
          shown("#m-sheet") and d.find_element(By.ID, "m-tab-more").get_attribute("aria-expanded") == "true"
          and [i.text.split("\n")[0] for i in d.find_elements(By.CSS_SELECTOR, "#m-sheet .m-sheet-item")] == ["Social Network Graph", "Groups & Teams", "My profile", "About", "Sign out"])
    check("phone: focus moves into the sheet", d.execute_script("return document.getElementById('m-sheet').contains(document.activeElement)"))
    d.save_screenshot(OUT + "/phone_sheet.png")
    ActionChains(d).send_keys(K.ESCAPE).perform(); time.sleep(0.8)
    check("phone: Esc closes the sheet and returns focus to More", not shown("#m-sheet") and d.execute_script("return document.activeElement.id") == "m-tab-more")
    d.find_element(By.ID, "m-tab-more").click(); time.sleep(0.6)
    d.execute_script("document.getElementById('m-sheet-backdrop').dispatchEvent(new MouseEvent('click', {bubbles:true}))"); time.sleep(0.8)
    check("phone: tapping the backdrop closes the sheet", not shown("#m-sheet"))
    for label, pane in (("Social Network Graph", "tab-network"), ("Groups & Teams", "tab-groups")):
        d.find_element(By.ID, "m-tab-more").click(); time.sleep(0.6)
        [i for i in d.find_elements(By.CSS_SELECTOR, "#m-sheet .m-sheet-item") if i.text.startswith(label)][0].click(); time.sleep(2)
        check(f"phone: sheet item '{label}' opens its pane, closes the sheet, More is highlighted",
              d.find_element(By.ID, pane).is_displayed() and not shown("#m-sheet") and "active" in classes("#m-tab-more"))
        check(f"phone: no horizontal scroll on {label}", no_hscroll(), d.execute_script("return [document.documentElement.scrollWidth, window.innerWidth]"))
        d.save_screenshot(OUT + f"/phone_{pane}.png")
    d.execute_script("arguments[0].click()", d.find_element(By.CSS_SELECTOR, '#m-tabbar .m-tab[data-m-tab="feed"]')); time.sleep(0.5)
    d.find_element(By.ID, "m-tab-more").click(); time.sleep(0.6)
    [i for i in d.find_elements(By.CSS_SELECTOR, "#m-sheet .m-sheet-item") if i.text.startswith("Social")][0].click(); time.sleep(2)
    gw = d.execute_script("const r=document.getElementById('graph-container').getBoundingClientRect(); const p=document.querySelector('.network-inspector-panel').getBoundingClientRect(); return [r.width, window.innerWidth, r.bottom <= p.top + 1]")
    check("phone: network graph fits the screen width and the panels sit below it", 300 <= gw[0] <= gw[1] and gw[2], gw)
    # full-screen modal with a visible close button
    d.find_element(By.CSS_SELECTOR, '#m-tabbar .m-tab[data-m-tab="projects"]').click(); time.sleep(1)
    d.find_element(By.ID, "btn-open-create-project").click(); time.sleep(0.8)
    box = d.find_element(By.CSS_SELECTOR, "#modal-create-project .modal-box").rect
    check("phone: a modal is a full-screen sheet with a visible 44px close button",
          box["width"] >= d.execute_script("return document.documentElement.clientWidth") - 1 and box["height"] >= d.execute_script("return window.innerHeight") - 1
          and d.find_element(By.CSS_SELECTOR, "#modal-create-project .modal-header .btn-close-modal").is_displayed()
          and d.find_element(By.CSS_SELECTOR, "#modal-create-project .modal-header .btn-close-modal").size["height"] >= 44)
    check("phone: no horizontal scroll with a modal open", no_hscroll())
    d.save_screenshot(OUT + "/phone_modal.png")
    d.find_element(By.CSS_SELECTOR, "#modal-create-project .modal-header .btn-close-modal").click(); time.sleep(0.5)
    check("phone: the modal's close button closes it", not shown("#modal-create-project"))
    # My profile / About / Sign out from the sheet
    d.find_element(By.ID, "m-tab-more").click(); time.sleep(0.6)
    [i for i in d.find_elements(By.CSS_SELECTOR, "#m-sheet .m-sheet-item") if i.text.startswith("My profile")][0].click(); time.sleep(2)
    check("phone: sheet 'My profile' opens my profile", d.find_element(By.ID, "tab-profile").is_displayed() and "Edit profile" in pane_text())
    check("phone: no horizontal scroll on the profile", no_hscroll())
    d.save_screenshot(OUT + "/phone_profile.png")
    d.find_element(By.ID, "btn-my-profile").click(); time.sleep(1)
    check("phone: the top-bar avatar also opens my profile", d.find_element(By.ID, "tab-profile").is_displayed())
    d.find_element(By.ID, "m-tab-more").click(); time.sleep(0.6)
    [i for i in d.find_elements(By.CSS_SELECTOR, "#m-sheet .m-sheet-item") if i.text.startswith("About")][0].click(); time.sleep(1.5)
    check("phone: sheet 'About' shows the starting page and hides the bar", d.find_element(By.ID, "landing").is_displayed() and not shown("#m-tabbar"))
    d.execute_script("document.querySelector('[data-landing-action=\"primary\"]').click()"); time.sleep(1.5)
    check("phone: back from About, the bar is back", not d.find_element(By.ID, "landing").is_displayed() and shown("#m-tabbar"))
    d.find_element(By.ID, "m-tab-more").click(); time.sleep(0.6)
    [i for i in d.find_elements(By.CSS_SELECTOR, "#m-sheet .m-sheet-item") if i.text.startswith("Sign out")][0].click()
    WebDriverWait(d, 20).until(lambda x: "landing-active" in x.find_element(By.TAG_NAME, "body").get_attribute("class"))
    time.sleep(1)
    check("phone: sheet 'Sign out' signs out to the starting page without the bar", d.find_element(By.ID, "landing").is_displayed()
          and not shown("#m-tabbar") and d.execute_script("return sessionStorage.length") == 0)
    # Desktop is unchanged: wide window has the sidebar and no phone chrome
    d.set_window_size(1440, 1000)
    d.execute_script("sessionStorage.setItem('geu_student_email','aditya@geu.ac.in'); sessionStorage.setItem('geu_student_id','1'); sessionStorage.setItem('cc_onb_skipped','1');")
    d.get("http://127.0.0.1:8090/")
    WebDriverWait(d, 30).until(lambda x: len(x.find_elements(By.CSS_SELECTOR, ".student-card")) >= 3)
    check("desktop: sidebar and top-bar status shown, no bottom bar or sheet",
          shown(".sidebar") and shown(".nav-status") and shown(".brand-badge") and not shown("#m-tabbar") and not shown("#m-sheet"))
finally:
    d.quit(); srv.shutdown()
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
