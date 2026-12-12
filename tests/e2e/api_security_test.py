"""Sign-in security test for api/index.py on a throwaway local PostgreSQL.

We play Microsoft: generate an RSA key, publish it as the JWKS, and sign ID tokens
with it. The API's own pure-Python RS256 verification is what gets tested.
"""
import sys, io, json, time, base64, os, importlib.util
import psycopg
from psycopg import RawCursor
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives import hashes

PG_PORT = int(os.environ.get("CC_PG_PORT", "55432"))
conn = psycopg.connect(f"host=127.0.0.1 port={PG_PORT} dbname=neondb user=postgres password=localtest",
                       autocommit=True, cursor_factory=RawCursor)
class UnknownStr(psycopg.adapt.Dumper):
    oid = 0
    def dump(self, obj): return obj.encode()
conn.adapters.register_dumper(str, UnknownStr)
for s in [
    "CREATE TABLE students (id SERIAL PRIMARY KEY, name VARCHAR(100) NOT NULL, email VARCHAR(150) UNIQUE NOT NULL, department VARCHAR(50) NOT NULL, year INT NOT NULL, skills TEXT[] DEFAULT '{}', interests TEXT[] DEFAULT '{}')",
    "CREATE TABLE connections (student_a INTEGER REFERENCES students(id) ON DELETE CASCADE, student_b INTEGER REFERENCES students(id) ON DELETE CASCADE, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (student_a, student_b), CHECK (student_a < student_b))",
    "CREATE TABLE groups (id SERIAL PRIMARY KEY, name VARCHAR(150) NOT NULL, description TEXT, admin_id INTEGER REFERENCES students(id) ON DELETE CASCADE, is_project_group BOOLEAN DEFAULT FALSE, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE group_members (group_id INTEGER REFERENCES groups(id) ON DELETE CASCADE, student_id INTEGER REFERENCES students(id) ON DELETE CASCADE, joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (group_id, student_id))",
    "CREATE TABLE posts (id SERIAL PRIMARY KEY, author_id INTEGER REFERENCES students(id), author_name VARCHAR(100), content TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE messages (id SERIAL PRIMARY KEY, sender_id INTEGER REFERENCES students(id), receiver_id INTEGER REFERENCES students(id), content TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)",
]:
    conn.execute(s)

spec = importlib.util.spec_from_file_location("api", sys.argv[1])
api = importlib.util.module_from_spec(spec); spec.loader.exec_module(api)

def real_query(sql, params=None):
    p = [None if v is None else str(v) for v in (params or [])]
    cur = conn.execute(sql, p)
    if cur.description is None: return {"rows": []}
    cols = [d.name for d in cur.description]
    return {"rows": json.loads(json.dumps([dict(zip(cols, r)) for r in cur.fetchall()], default=str))}
api.query_neon = real_query
for s in api.SCHEMA_STATEMENTS: real_query(s)

# ---- play Microsoft --------------------------------------------------------
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
pub = KEY.public_key().public_numbers()
jwks_fetches = []
def fake_fetch_jwks():
    jwks_fetches.append(1)
    return {"kid-1": (pub.n, pub.e)}
api.fetch_jwks = fake_fetch_jwks          # the only network call we replace

b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def token(email, name="Test User", key=KEY, kid="kid-1", alg="RS256", **over):
    now = int(time.time())
    claims = {"iss": api.MS_ISSUER, "aud": api.MS_CLIENT_ID, "tid": api.MS_TENANT_ID,
              "iat": now, "nbf": now, "exp": now + 3600, "preferred_username": email, "name": name}
    claims.update(over)
    h = b64(json.dumps({"alg": alg, "typ": "JWT", "kid": kid}).encode())
    p = b64(json.dumps(claims).encode())
    sig = key.sign(f"{h}.{p}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{h}.{p}.{b64(sig)}"

class H(api.handler):
    def __init__(self, method, path, body=None, tok=None):
        self.path = path
        raw = json.dumps(body).encode() if body is not None else b""
        self.headers = {"Content-Length": str(len(raw))}
        if tok: self.headers["Authorization"] = "Bearer " + tok
        self.rfile = io.BytesIO(raw); self.wfile = io.BytesIO(); self.status = None; self.hdrs = {}
    def send_response(self, s): self.status = s
    def send_header(self, *a):
        if len(a) == 2: self.hdrs[a[0]] = a[1]
    def end_headers(self): pass
def call(m, p, b=None, tok=None):
    h = H(m, p, b, tok); getattr(h, "do_" + m)()
    return h.status, json.loads(h.wfile.getvalue())["data"]

def call_raw(m, p, b=None, tok=None):
    """Like call(), but returns (status, headers, raw body bytes): for image downloads."""
    h = H(m, p, b, tok); getattr(h, "do_" + m)()
    return h.status, h.hdrs, h.wfile.getvalue()

results = []
def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> " + str(detail)[:200]))

ALICE, BOB, CAROL = token("alice@geu.ac.in", "Alice"), token("Bob@GEU.ac.in", "Bob"), token("carol@graphicera.ac.in", "Carol")

print("== token verification")
st, d = call("POST", "/api/students", {}); check("no token -> 401", st == 401, (st, d))
st, first = call("POST", "/api/students", {}, ALICE)
check("valid token accepted", st == 200)
check("first sign-in: isNew true, no fake default skills/interests",
      first.get("isNew") is True and first["skills"] == [] and first["interests"] == [], first)
bad = ALICE[:-6] + ("AAAAAA" if not ALICE.endswith("AAAAAA") else "BBBBBB")
check("tampered signature -> 401", call("POST", "/api/students", {}, bad)[0] == 401)
h, p, s = ALICE.split(".")
forged_payload = b64(json.dumps({**json.loads(base64.urlsafe_b64decode(p + "==")), "preferred_username": "bob@geu.ac.in"}).encode())
check("payload changed (pretend to be Bob) -> 401", call("POST", "/api/students", {}, f"{h}.{forged_payload}.{s}")[0] == 401)
check("signed by another key -> 401", call("POST", "/api/students", {}, token("alice@geu.ac.in", key=OTHER_KEY))[0] == 401)
check("unknown key id -> 401", call("POST", "/api/students", {}, token("alice@geu.ac.in", kid="nope"))[0] == 401)
check("alg=none -> 401", call("POST", "/api/students", {}, f"{b64(json.dumps({'alg':'none','kid':'kid-1'}).encode())}.{p}.")[0] == 401)
check("wrong app (aud) -> 401", call("POST", "/api/students", {}, token("alice@geu.ac.in", aud="some-other-app"))[0] == 401)
check("wrong tenant -> 401", call("POST", "/api/students", {}, token("alice@geu.ac.in", tid="00000000-0000-0000-0000-000000000000"))[0] == 401)
check("wrong issuer -> 401", call("POST", "/api/students", {}, token("alice@geu.ac.in", iss="https://evil.example/v2.0"))[0] == 401)
check("expired -> 401", call("POST", "/api/students", {}, token("alice@geu.ac.in", exp=int(time.time()) - 3600))[0] == 401)
check("not valid yet -> 401", call("POST", "/api/students", {}, token("alice@geu.ac.in", nbf=int(time.time()) + 3600))[0] == 401)
check("garbage token -> 401", call("POST", "/api/students", {}, "abc.def")[0] == 401)
st, d = call("POST", "/api/students", {}, token("someone@gmail.com"))
check("non-GEU account -> 403", st == 403, (st, d))
check("JWKS fetched once and cached (+1 refetch allowed for unknown kid)", len(jwks_fetches) <= 2, len(jwks_fetches))

print("== sign in / profile")
st, a = call("POST", "/api/students", {"name": "Hacker", "email": "bob@geu.ac.in", "department": "ECE", "year": 3}, ALICE)
check("sign-in returns own profile; name/email from token, not body", st == 200 and a["name"] == "Alice" and a["email"] == "alice@geu.ac.in", a)
st, a2 = call("POST", "/api/students", {"department": "XYZ"}, ALICE)
check("second sign-in returns same profile (no duplicate)", st == 200 and a2["id"] == a["id"] and a2["department"] == a["department"], a2)
_, b = call("POST", "/api/students", {}, BOB)
check("later sign-ins: isNew false", a.get("isNew") is False and a2.get("isNew") is False, (a, a2))
check("email case-insensitive (Bob@GEU -> bob@geu)", b["email"] == "bob@geu.ac.in", b)
_, c = call("POST", "/api/students", {}, CAROL)
st, lst = call("GET", "/api/students", tok=ALICE)
check("public student list has no emails", st == 200 and len(lst) == 3 and all("email" not in s for s in lst), lst)
check("update own profile", call("POST", f"/api/students/{a['id']}/update", {"skills": ["C++"], "interests": [], "year": 2}, ALICE)[0] == 200)
check("update someone else's profile -> 403", call("POST", f"/api/students/{b['id']}/update", {"skills": ["x"]}, ALICE)[0] == 403)
check("update without sign-in -> 401", call("POST", f"/api/students/{a['id']}/update", {"skills": ["x"]})[0] == 401)
st, d = call("POST", "/api/posts", {"content": "hi"}, token("dave@geu.ac.in"))
check("signed in but no profile yet -> 403", st == 403, (st, d))

print("== connections")
st, d = call("POST", "/api/connections", {"a": a["id"], "b": b["id"]}, ALICE)
check("old connect route now only SENDS a request", st == 200 and d["status"] == "pending", d)
check("no connection yet (needs consent)", conn.execute("select count(*) from connections").fetchone()[0] == 0)
check("connect two OTHER students -> 403", call("POST", "/api/connections", {"a": b["id"], "b": c["id"]}, ALICE)[0] == 403)
check("connect with self -> 400", call("POST", "/api/connections", {"a": a["id"], "b": a["id"]}, ALICE)[0] == 400)
check("connect with unknown student -> 404", call("POST", "/api/connections", {"a": a["id"], "b": 9999}, ALICE)[0] == 404)
check("connect anonymously -> 401", call("POST", "/api/connections", {"a": a["id"], "b": c["id"]})[0] == 401)

print("== connection requests")
st, d = call("POST", "/api/connection-requests", {"toId": b["id"]}, ALICE)
check("re-sending a pending request is idempotent", st == 200 and d["status"] == "pending", d)
st, reqs_b = call("GET", "/api/connection-requests", tok=BOB)
check("receiver sees incoming request", st == 200 and [r["student"]["id"] for r in reqs_b["incoming"]] == [a["id"]], reqs_b)
_, reqs_a = call("GET", "/api/connection-requests", tok=ALICE)
check("sender sees outgoing request", [r["student"]["id"] for r in reqs_a["outgoing"]] == [b["id"]], reqs_a)
check("anonymous cannot list requests -> 401", call("GET", "/api/connection-requests")[0] == 401)
rid = reqs_b["incoming"][0]["id"]
check("sender cannot accept own request -> 403", call("POST", f"/api/connection-requests/{rid}/accept", {}, ALICE)[0] == 403)
check("outsider cannot accept -> 403", call("POST", f"/api/connection-requests/{rid}/accept", {}, CAROL)[0] == 403)
st, d = call("POST", f"/api/connection-requests/{rid}/accept", {}, BOB)
check("receiver accepts -> connected", st == 200 and d["status"] == "connected" and conn.execute("select count(*) from connections").fetchone()[0] == 1, d)
check("answered request is gone -> 404", call("POST", f"/api/connection-requests/{rid}/accept", {}, BOB)[0] == 404)
_, d = call("POST", "/api/connection-requests", {"toId": b["id"]}, ALICE)
check("request to existing connection -> already connected", d["status"] == "connected", d)
# Carol -> Alice, Alice declines; Carol can't retry for 7 days
_, d = call("POST", "/api/connection-requests", {"toId": a["id"]}, CAROL)
check("decline", call("POST", f"/api/connection-requests/{d['requestId']}/decline", {}, ALICE)[0] == 200)
check("re-request right after decline -> 429", call("POST", "/api/connection-requests", {"toId": a["id"]}, CAROL)[0] == 429)
conn.execute("update connection_requests set responded_at = now() - interval '8 days' where status='declined'")
st, d = call("POST", "/api/connection-requests", {"toId": a["id"]}, CAROL)
check("allowed again after 7 days", st == 200 and d["status"] == "pending", d)
check("sender cancels", call("POST", f"/api/connection-requests/{d['requestId']}/cancel", {}, CAROL)[0] == 200)
# mutual: Carol asks Alice, then Alice 'requests' Carol -> auto-accept
call("POST", "/api/connection-requests", {"toId": a["id"]}, CAROL)
_, d = call("POST", "/api/connection-requests", {"toId": c["id"]}, ALICE)
check("asking someone who already asked you connects you", d["status"] == "connected", d)
check("request to self -> 400", call("POST", "/api/connection-requests", {"toId": a["id"]}, ALICE)[0] == 400)
check("request to unknown student -> 404", call("POST", "/api/connection-requests", {"toId": 9999}, ALICE)[0] == 404)

print("== posts / projects / groups")
st, p1 = call("POST", "/api/posts", {"authorId": b["id"], "content": "posted as?"}, ALICE)
check("feed post always authored by signer (authorId ignored)", st == 200 and p1["authorId"] == a["id"] and p1["authorName"] == "Alice", p1)
check("feed post anonymously -> 401", call("POST", "/api/posts", {"content": "x"})[0] == 401)
st, pp = call("POST", "/api/project-posts", {"authorId": b["id"], "projectTitle": "AI app", "requiredSkills": ["C++"]}, ALICE)
check("project post authored by signer", st == 200 and pp["authorId"] == a["id"], pp)
check("someone else turns my project into a team -> 403", call("POST", f"/api/project-posts/{pp['id']}/create-group", {"memberIds": [c["id"]]}, BOB)[0] == 403)
st, g = call("POST", f"/api/project-posts/{pp['id']}/create-group", {"leaderId": b["id"], "memberIds": [b["id"]]}, ALICE)
check("author creates team; admin = signer; picked student INVITED not added", st == 200 and g["created"] and g["leaderId"] == a["id"]
      and g["memberIds"] == [a["id"]] and g["invited"] == [b["id"]], g)
st, g_again = call("POST", f"/api/project-posts/{pp['id']}/create-group", {"memberIds": [b["id"], c["id"]]}, ALICE)
check("second Assemble reuses the SAME team (no duplicate)", st == 200 and g_again["id"] == g["id"] and not g_again["created"], g_again)
check("re-invite skipped; only new student invited", g_again["invited"] == [c["id"]], g_again)
check("still exactly one project team group", conn.execute("select count(*) from groups where is_project_group").fetchone()[0] == 1)
st, t = call("GET", f"/api/project-posts/{pp['id']}/team", tok=ALICE)
check("author sees team + pending invites", st == 200 and t["groupId"] == g["id"] and sorted(t["invitedIds"]) == sorted([b["id"], c["id"]]), t)
STRANGER = token("kept@geu.ac.in", "Kept")
st, kept = call("POST", "/api/students", {"skills": ["Go"], "interests": ["Art"], "department": "ECE", "year": 3}, STRANGER)
check("skills/interests sent in the body are still honoured on creation", st == 200 and kept["isNew"] is True and kept["skills"] == ["Go"] and kept["interests"] == ["Art"] and kept["department"] == "ECE", kept)
st, t = call("GET", f"/api/project-posts/{pp['id']}/team", tok=STRANGER)
check("others see members but not who was invited", st == 200 and t["memberIds"] == [a["id"]] and t["invitedIds"] == [], t)
st, inv_b = call("GET", "/api/team-invites", tok=BOB)
check("invited student sees the invitation", st == 200 and len(inv_b) == 1 and inv_b[0]["group"]["id"] == g["id"] and inv_b[0]["invitedBy"]["name"] == "Alice", inv_b)
check("someone else can't accept it -> 403", call("POST", f"/api/team-invites/{inv_b[0]['id']}/accept", {}, CAROL)[0] == 403)
st, d = call("POST", f"/api/team-invites/{inv_b[0]['id']}/accept", {}, BOB)
check("accepting joins the team", st == 200 and b["id"] in call("GET", f"/api/project-posts/{pp['id']}/team", tok=ALICE)[1]["memberIds"], d)
check("answered invitation is gone -> 404", call("POST", f"/api/team-invites/{inv_b[0]['id']}/accept", {}, BOB)[0] == 404)
_, inv_c = call("GET", "/api/team-invites", tok=CAROL)
check("decline: not added to team", call("POST", f"/api/team-invites/{inv_c[0]['id']}/decline", {}, CAROL)[0] == 200
      and c["id"] not in call("GET", f"/api/project-posts/{pp['id']}/team", tok=ALICE)[1]["memberIds"])
_, g3 = call("POST", f"/api/project-posts/{pp['id']}/create-group", {"memberIds": [c["id"]]}, ALICE)
_, inv_c = call("GET", "/api/team-invites", tok=CAROL)
check("admin cancels a pending invitation", call("POST", f"/api/team-invites/{inv_c[0]['id']}/cancel", {}, ALICE)[0] == 200
      and call("GET", "/api/team-invites", tok=CAROL)[1] == [])
check("create-group for missing project -> 404", call("POST", "/api/project-posts/9999/create-group", {}, ALICE)[0] == 404)
st, g2 = call("POST", "/api/groups", {"adminId": c["id"], "name": "Study"}, BOB)
check("normal group admin = signer", st == 200 and g2["leaderId"] == b["id"], g2)
st, g4 = call("POST", "/api/groups", {"name": "Club", "memberIds": [a["id"]]}, CAROL)
check("club creation with memberIds invites instead of adding", st == 200 and g4["memberIds"] == [c["id"]] and g4["invited"] == [a["id"]], g4)
check("non-admin can't delete a group -> 403", call("POST", f"/api/groups/{g4['id']}/delete", {}, ALICE)[0] == 403)
check("admin deletes own group (invites go too)", call("POST", f"/api/groups/{g4['id']}/delete", {}, CAROL)[0] == 200
      and conn.execute("select count(*) from team_invites where group_id=%d" % g4["id"]).fetchone()[0] == 0)
check("delete unknown group -> 404", call("POST", "/api/groups/9999/delete", {}, CAROL)[0] == 404)
st, d = call("POST", f"/api/groups/{g2['id']}/join", {"studentId": a["id"]}, CAROL)
check("join adds the signer, not body studentId", st == 200 and d["studentId"] == c["id"], d)
st, d = call("POST", f"/api/groups/{g2['id']}/leave", {"studentId": b["id"]}, CAROL)
check("leave removes the signer only", st == 200 and d["studentId"] == c["id"], d)
check("non-member posts in group -> 403", call("POST", f"/api/groups/{g2['id']}/posts", {"content": "x"}, CAROL)[0] == 403)
st, d = call("POST", f"/api/groups/{g2['id']}/posts", {"studentId": c["id"], "content": "hello team"}, BOB)
check("member posts in group as self", st == 200 and d["studentId"] == b["id"], d)
check("nobody can self-join a project team -> 403", call("POST", f"/api/groups/{g['id']}/join", {}, CAROL)[0] == 403)
check("join unknown group -> 404", call("POST", "/api/groups/9999/join", {}, CAROL)[0] == 404)

print("== private messages")
check("message a non-connection -> 403", call("POST", "/api/messages", {"receiverId": b["id"], "content": "hi"}, CAROL)[0] == 403)
st, m = call("POST", "/api/messages", {"senderId": b["id"], "receiverId": c["id"], "content": "secret"}, ALICE)
check("sender is always the signer (senderId ignored)", st == 200 and m["senderId"] == a["id"] and m["receiverId"] == c["id"], m)
check("message yourself -> 400", call("POST", "/api/messages", {"receiverId": a["id"], "content": "x"}, ALICE)[0] == 400)
check("message anonymously -> 401", call("POST", "/api/messages", {"receiverId": c["id"], "content": "x"})[0] == 401)
conv = f"/api/messages/conversation?user1={a['id']}&user2={c['id']}"
st, d = call("GET", conv, tok=ALICE); check("participant A reads conversation", st == 200 and len(d) == 1, d)
st, d = call("GET", conv, tok=CAROL); check("participant B reads conversation", st == 200 and len(d) == 1, d)
check("outsider reads conversation -> 403", call("GET", conv, tok=BOB)[0] == 403)
check("anonymous reads conversation -> 401", call("GET", conv)[0] == 401)
check("own chat list", call("GET", f"/api/messages/partners/{a['id']}", tok=ALICE)[0] == 200)
check("someone else's chat list -> 403", call("GET", f"/api/messages/partners/{a['id']}", tok=BOB)[0] == 403)

print("== unread messages")
U = "/api/messages/unread"
check("anonymous unread -> 401", call("GET", U)[0] == 401)
check("sender has nothing unread", call("GET", U, tok=ALICE)[1] == {"total": 0, "byPartner": {}})
st, d = call("GET", U, tok=CAROL)
check("receiver: 1 unread from the sender", st == 200 and d == {"total": 1, "byPartner": {str(a["id"]): 1}}, d)
_, m2 = call("POST", "/api/messages", {"receiverId": c["id"], "content": "second"}, ALICE)
st, d = call("POST", "/api/messages/read", {"partnerId": a["id"], "upToId": m["id"]}, CAROL)
check("mark read up to the message on screen", st == 200 and d["lastReadId"] == m["id"], d)
check("a message that arrived meanwhile stays unread", call("GET", U, tok=CAROL)[1]["total"] == 1)
st, d = call("POST", "/api/messages/read", {"partnerId": a["id"], "upToId": 10**12}, CAROL)
check("huge upToId is capped at the newest real message", st == 200 and d["lastReadId"] == m2["id"], d)
check("all read -> no badge", call("GET", U, tok=CAROL)[1] == {"total": 0, "byPartner": {}})
st, d = call("POST", "/api/messages/read", {"partnerId": a["id"], "upToId": m["id"]}, CAROL)
check("pointer never moves back", d["lastReadId"] == m2["id"], d)
_, m3 = call("POST", "/api/messages", {"receiverId": c["id"], "content": "third"}, ALICE)
call("POST", "/api/messages/read", {"studentId": c["id"], "partnerId": c["id"], "upToId": m3["id"]}, ALICE)
check("can't mark someone else's chat read (studentId ignored)", call("GET", U, tok=CAROL)[1]["total"] == 1)
check("mark read anonymously -> 401", call("POST", "/api/messages/read", {"partnerId": a["id"], "upToId": 1})[0] == 401)
check("mark read with yourself -> 400", call("POST", "/api/messages/read", {"partnerId": c["id"], "upToId": 1}, CAROL)[0] == 400)
check("mark read unknown student -> 404", call("POST", "/api/messages/read", {"partnerId": 9999, "upToId": 1}, CAROL)[0] == 404)
check("mark read bad upToId -> 400", call("POST", "/api/messages/read", {"partnerId": a["id"], "upToId": "x"}, CAROL)[0] == 400)
call("POST", "/api/messages", {"receiverId": a["id"], "content": "hey alice"}, BOB)
check("counts are per chat", call("GET", U, tok=ALICE)[1] == {"total": 1, "byPartner": {str(b["id"]): 1}})

st, d = call("POST", "/api/connections/remove", {"studentId": b["id"]}, ALICE)
check("remove connection", st == 200 and conn.execute("select count(*) from connections where student_a=%s and student_b=%s" % (min(a['id'],b['id']), max(a['id'],b['id']))).fetchone()[0] == 0, d)
check("can't message after removal -> 403", call("POST", "/api/messages", {"receiverId": b["id"], "content": "x"}, ALICE)[0] == 403)
check("unread from a removed connection no longer counts", call("GET", "/api/messages/unread", tok=ALICE)[1]["total"] == 0)

print("== members-only reads, public stats")
for pth in ["/api/students", "/api/connections", "/api/groups", "/api/posts", "/api/project-posts",
            f"/api/students/{a['id']}/friends", f"/api/students/{a['id']}/similar", f"/api/students/{a['id']}/suggestions",
            f"/api/connections/mutual?a={a['id']}&b={b['id']}", f"/api/project-posts/{pp['id']}/top-k?k=3", f"/api/groups/{g2['id']}/posts",
            "/api/search?q=py", "/api/nonexistent-future-route"]:
    check(f"GET {pth} anonymous -> 401", call("GET", pth)[0] == 401)
    if "nonexistent" not in pth:
        check(f"GET {pth} signed in -> 200", call("GET", pth, tok=ALICE)[0] == 200)
check("bad token on a read -> 401", call("GET", "/api/students", tok=bad)[0] == 401)
NOPROFILE = token("newbie@geu.ac.in", "Newbie")
st, d = call("GET", "/api/students", tok=NOPROFILE)
check("GEU account with no profile yet reads -> 403", st == 403, (st, d))
check("non-GEU token reads -> 403", call("GET", "/api/students", tok=token("someone@gmail.com"))[0] == 403)
st, d = call("GET", "/api/stats")
check("/api/stats works anonymously", st == 200, (st, d))
check("/api/stats has exactly the documented keys",
      set(d) == {"students", "projects", "groups", "connections", "posts", "membersOnly"}, d)
check("/api/stats counts are plain ints", all(type(d[k]) is int for k in ["students", "projects", "groups", "connections", "posts"]), d)
check("/api/stats membersOnly is true", d["membersOnly"] is True, d)
check("/api/stats counts are right", d["students"] >= 3 and d["projects"] >= 1 and d["groups"] >= 1, d)
blob = json.dumps(d).lower()
check("/api/stats leaks no names or emails", not any(x in blob for x in ["alice", "bob", "carol", "@", "geu.ac.in"]), d)
check("/api/stats also fine with a token", call("GET", "/api/stats", tok=ALICE)[0] == 200)

print("== demo data")
check("demo/load disabled by default -> 403", call("POST", "/api/demo/load", {})[0] == 403)
os.environ["ALLOW_DEMO_LOAD"] = "1"
check("demo/load works only with ALLOW_DEMO_LOAD=1", call("POST", "/api/demo/load", {})[0] == 200)
del os.environ["ALLOW_DEMO_LOAD"]


print("== limits / case-insensitive matching")
check("empty post -> 400", call("POST", "/api/posts", {"content": "   "}, ALICE)[0] == 400)
check("5000-char post -> 400", call("POST", "/api/posts", {"content": "x"*5000}, ALICE)[0] == 400)
check("60-char department -> 400 (not DB error)", call("POST", f"/api/students/{a['id']}/update", {"department": "d"*60, "skills": []}, ALICE)[0] == 400)
check("too many skills -> 400", call("POST", f"/api/students/{a['id']}/update", {"department": "CSE", "skills": [str(i) for i in range(30)]}, ALICE)[0] == 400)
check("bad k -> 400", call("GET", f"/api/project-posts/{pp['id']}/top-k?k=-1", tok=ALICE)[0] == 400)
call("POST", f"/api/students/{b['id']}/update", {"department": "CSE", "skills": ["c++", "Python"], "interests": []}, BOB)
st, d = call("GET", f"/api/project-posts/{pp['id']}/top-k?k=5", tok=ALICE)
bob_row = [x for x in d["results"] if x["studentId"] == b["id"]][0]
check("top-k matches 'c++' with required 'C++' (case-insensitive), shows student's spelling", bob_row["score"] > 0 and bob_row["matchedSkills"] == ["c++"], bob_row)

print("== edit / delete posts")
_, fp = call("POST", "/api/posts", {"content": "alice original"}, ALICE)
st, d = call("POST", f"/api/posts/{fp['id']}/edit", {"content": "alice edited"}, ALICE)
check("author edits own feed post", st == 200 and d["content"] == "alice edited", (st, d))
check("someone else edits it -> 403", call("POST", f"/api/posts/{fp['id']}/edit", {"content": "hacked"}, BOB)[0] == 403)
check("someone else deletes it -> 403", call("POST", f"/api/posts/{fp['id']}/delete", {}, BOB)[0] == 403)
check("anonymous delete -> 401", call("POST", f"/api/posts/{fp['id']}/delete", {})[0] == 401)
check("edit to empty -> 400", call("POST", f"/api/posts/{fp['id']}/edit", {"content": " "}, ALICE)[0] == 400)
check("author deletes own feed post", call("POST", f"/api/posts/{fp['id']}/delete", {}, ALICE)[0] == 200)
check("deleted post is gone -> 404", call("POST", f"/api/posts/{fp['id']}/delete", {}, ALICE)[0] == 404)
# group g2: admin Bob; Carol joins and posts
call("POST", f"/api/groups/{g2['id']}/join", {}, CAROL)
_, gp = call("POST", f"/api/groups/{g2['id']}/posts", {"content": "carol in group"}, CAROL)
check("group post author edits", call("POST", f"/api/groups/{g2['id']}/posts/{gp['id']}/edit", {"content": "carol edited"}, CAROL)[0] == 200)
check("group admin cannot EDIT others' post -> 403", call("POST", f"/api/groups/{g2['id']}/posts/{gp['id']}/edit", {"content": "x"}, BOB)[0] == 403)
check("non-admin non-author delete -> 403", call("POST", f"/api/groups/{g2['id']}/posts/{gp['id']}/delete", {}, ALICE)[0] == 403)
check("wrong group id in URL -> 404", call("POST", f"/api/groups/{g['id']}/posts/{gp['id']}/delete", {}, CAROL)[0] == 404)
check("group admin deletes a member's post", call("POST", f"/api/groups/{g2['id']}/posts/{gp['id']}/delete", {}, BOB)[0] == 200)
st, d = call("POST", f"/api/project-posts/{pp['id']}/edit", {"projectTitle": "AI app v2", "requiredSkills": ["C++", "ML"], "teamSizeNeeded": 4}, ALICE)
check("author edits own project", st == 200 and d["projectTitle"] == "AI app v2" and d["requiredSkills"] == ["C++", "ML"] and d["teamSizeNeeded"] == 4, (st, d))
check("someone else edits project -> 403", call("POST", f"/api/project-posts/{pp['id']}/edit", {"projectTitle": "x"}, BOB)[0] == 403)
check("someone else deletes project -> 403", call("POST", f"/api/project-posts/{pp['id']}/delete", {}, BOB)[0] == 403)
check("edit project with empty title -> 400", call("POST", f"/api/project-posts/{pp['id']}/edit", {"projectTitle": ""}, ALICE)[0] == 400)
check("anonymous project delete -> 401", call("POST", f"/api/project-posts/{pp['id']}/delete", {})[0] == 401)
check("author deletes own project", call("POST", f"/api/project-posts/{pp['id']}/delete", {}, ALICE)[0] == 200)
check("deleting the project keeps its team", conn.execute("select count(*) from groups where id=%d" % g["id"]).fetchone()[0] == 1)
check("deleted project -> 404", call("POST", f"/api/project-posts/{pp['id']}/edit", {"projectTitle": "x"}, ALICE)[0] == 404)

print("== group posts on the live table layout / admin leave")
st, d = call("GET", f"/api/groups/{g2['id']}/posts", tok=ALICE)
check("group posts list returns authorName", st == 200 and all("authorName" in x and "studentId" in x for x in d), d)
check("admin cannot leave own group -> 400", call("POST", f"/api/groups/{g2['id']}/leave", {}, BOB)[0] == 400)

print("== founders")
conn.execute("INSERT INTO site_roles (student_id, role) VALUES (%d, 'founder')" % c["id"])
st, lst = call("GET", "/api/students", tok=ALICE)
check("directory shows founder role", [s["role"] for s in lst if s["id"] == c["id"]] == ["founder"] and all(s["role"] is None for s in lst if s["id"] != c["id"]), lst)
_, fp2 = call("POST", "/api/posts", {"content": "unfit post"}, BOB)
check("non-founder can't remove others' post -> 403", call("POST", f"/api/posts/{fp2['id']}/delete", {}, ALICE)[0] == 403)
check("founder can NOT edit others' post -> 403", call("POST", f"/api/posts/{fp2['id']}/edit", {"content": "x"}, CAROL)[0] == 403)
check("founder removes any feed post", call("POST", f"/api/posts/{fp2['id']}/delete", {}, CAROL)[0] == 200)
_, pp2 = call("POST", "/api/project-posts", {"projectTitle": "spam"}, BOB)
check("founder removes any project post", call("POST", f"/api/project-posts/{pp2['id']}/delete", {}, CAROL)[0] == 200)
_, g5 = call("POST", "/api/groups", {"name": "spam club"}, BOB)
_, gp5 = call("POST", f"/api/groups/{g5['id']}/posts", {"content": "spam"}, BOB)
check("founder removes any group post", call("POST", f"/api/groups/{g5['id']}/posts/{gp5['id']}/delete", {}, CAROL)[0] == 200)
check("founder deletes any group", call("POST", f"/api/groups/{g5['id']}/delete", {}, CAROL)[0] == 200)
check("founder still can't read others' DMs -> 403", call("GET", f"/api/messages/conversation?user1={a['id']}&user2={b['id']}", tok=CAROL)[0] == 403)

print("== keyword search (Trie)")
call("POST", "/api/posts", {"content": "Looking for a PyTorch and Python mentor"}, ALICE)
call("POST", "/api/project-posts", {"projectTitle": "Robot Arm", "requiredSkills": ["C++", "ROS"]}, BOB)
st, d = call("GET", "/api/search?q=py", tok=ALICE)
check("prefix finds post; suggestions alphabetical", st == 200 and len(d["posts"]) == 1 and d["suggestions"][:2] == ["python", "pytorch"], d)
st, d = call("GET", "/api/search?q=robot%20c%2B%2B", tok=ALICE)
check("AND across words, project via title + skill (c++)", st == 200 and [p["projectTitle"] for p in d["projects"]] == ["Robot Arm"] and d["posts"] == [], d)
check("no match -> empty", call("GET", "/api/search?q=zzzz", tok=ALICE)[1] == {"suggestions": [], "posts": [], "projects": []})
check("empty query -> empty", call("GET", "/api/search?q=", tok=ALICE)[1]["posts"] == [])
check("too-long query -> 400", call("GET", "/api/search?q=" + "a"*300, tok=ALICE)[0] == 400)

print("== profiles")
import re, struct, zlib
def png_bytes():
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b""))
PNG = png_bytes()
JPG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"\x00" * 40 + b"\xff\xd9"
WEBP = b"RIFF" + struct.pack("<I", 26) + b"WEBPVP8 " + b"\x00" * 30
def durl(data, mime="image/png"): return f"data:{mime};base64," + base64.b64encode(data).decode()
HANDLE_OK = re.compile(r"^[a-z0-9._]{3,20}$")
def handle_valid(h): return bool(h) and bool(HANDLE_OK.match(h)) and not h.startswith(".") and not h.endswith(".") and ".." not in h
def own(tok): return call("GET", "/api/students", tok=tok)[1]
def me_row(tok, sid): return [s for s in own(tok) if s["id"] == sid][0]

# handles from names
check("registration assigned valid handles derived from the names",
      handle_valid(a_h := me_row(ALICE, a["id"])["handle"]) and a_h == "alice" and me_row(ALICE, b["id"])["handle"] == "bob"
      and me_row(ALICE, c["id"])["handle"] == "carol", (a_h,))
check("new student response carries handle/bio/links/avatarUrl", first.get("handle") == "alice" and first.get("bio") == ""
      and first.get("links") == [] and first.get("avatarUrl") is None, first)
check("directory rows carry handle, bio, links, avatarUrl (no photo yet -> None)",
      all(k in s for s in own(ALICE) for k in ("handle", "bio", "links", "avatarUrl")) and all(s["avatarUrl"] is None for s in own(ALICE)), own(ALICE)[0])
check("directory still has no emails", all("email" not in s for s in own(ALICE)))
check("suggest_handle: dots for spaces, lowercase", api.suggest_handle("Zed Zebra") == "zed.zebra", api.suggest_handle("Zed Zebra"))
check("suggest_handle: taken handle gets a numeric suffix", api.suggest_handle("Alice") != "alice" and handle_valid(api.suggest_handle("Alice")), api.suggest_handle("Alice"))
check("suggest_handle: reserved word avoided", api.suggest_handle("Admin") != "admin" and handle_valid(api.suggest_handle("Admin")), api.suggest_handle("Admin"))
check("suggest_handle: very long, short and non-latin names all fit the rules",
      all(handle_valid(api.suggest_handle(n)) for n in ["Bartholomew Maximilian Featherstonehaugh", "A", "", "अदिति शर्मा", "  O'Neil -- Jr.  ", "!!!"]),
      [api.suggest_handle(n) for n in ["Bartholomew Maximilian Featherstonehaugh", "A", "", "अदिति शर्मा", "  O'Neil -- Jr.  ", "!!!"]])
check("RESERVED_HANDLES has the required words", {"admin", "administrator", "api", "about", "me", "support", "help", "campusconnect", "campus", "connect",
      "founder", "founders", "moderator", "mod", "staff", "root", "system", "null", "undefined", "settings", "login", "logout", "u"} <= set(api.RESERVED_HANDLES))
conn.execute("UPDATE students SET handle = NULL WHERE id = %d" % c["id"])
api.backfill_handles()
check("backfill gives students without a handle one", me_row(ALICE, c["id"])["handle"] == "carol", me_row(ALICE, c["id"]))
check("unique index on handle exists", conn.execute("select count(*) from pg_indexes where indexname='students_handle_unique'").fetchone()[0] == 1)

# handle changes
P = "/api/me/profile"
st, d = call("POST", P, {"handle": "@Alice.Dev"}, ALICE)
check("handle '@Alice.Dev' -> 200 normalized to 'alice.dev'", st == 200 and d["handle"] == "alice.dev", (st, d))
check("profile response is the full own profile", all(k in d for k in ("id", "name", "email", "department", "year", "skills", "interests", "handle", "bio", "links", "avatarUrl")) and d["name"] == "Alice", d)
st, d = call("POST", P, {"handle": "bob"}, ALICE)
check("handle taken by Bob -> 409 'that handle is taken'", st == 409 and "taken" in d["error"], (st, d))
check("taken check is case/@ insensitive -> 409", call("POST", P, {"handle": "@BOB"}, ALICE)[0] == 409)
check("re-saving your own handle is fine", call("POST", P, {"handle": "alice.dev"}, ALICE)[0] == 200)
for bad_h in ["ab", "a b c", ".alice", "alice.", "al..ice", "admin", "Admin", "x" * 21, "@@alice", "", "al!ce", "ali\nce", "аlice", None, 123, ["bob"]]:
    st, d = call("POST", P, {"handle": bad_h}, ALICE)
    check(f"handle {bad_h!r} -> 400", st == 400, (st, d))
st, d = call("POST", P, {"handle": "a b c"}, ALICE)
check("space in handle gives a clear message", "space" in d["error"].lower(), d)
check("failed attempts changed nothing", me_row(ALICE, a["id"])["handle"] == "alice.dev")
check("handle of exactly 3 and 20 chars OK", call("POST", P, {"handle": "a" * 20}, ALICE)[0] == 200 and call("POST", P, {"handle": "a.b"}, ALICE)[0] == 200)
call("POST", P, {"handle": "alice.dev"}, ALICE)
check("anonymous profile update -> 401", call("POST", P, {"bio": "x"})[0] == 401)
check("profile update without a profile -> 403", call("POST", P, {"bio": "x"}, NOPROFILE)[0] == 403)

# bio
st, d = call("POST", P, {"bio": "b" * 160}, ALICE)
check("bio of 160 chars -> 200; handle untouched (only given fields change)", st == 200 and len(d["bio"]) == 160 and d["handle"] == "alice.dev", (st, d))
check("bio of 161 chars -> 400", call("POST", P, {"bio": "b" * 161}, ALICE)[0] == 400)
check("bio too long changed nothing", me_row(ALICE, a["id"])["bio"] == "b" * 160)
st, d = call("POST", P, {"bio": "  CSE AI/ML, 2nd year <b>x</b>  "}, ALICE)
check("bio is trimmed and stored as text", st == 200 and d["bio"] == "CSE AI/ML, 2nd year <b>x</b>", d)
check("bio null clears it", call("POST", P, {"bio": None}, ALICE)[1]["bio"] == "")
check("empty body changes nothing", call("POST", P, {}, ALICE)[1]["handle"] == "alice.dev")
check("bio of non-string -> 400", call("POST", P, {"bio": ["x"]}, ALICE)[0] == 400)

# links
st, d = call("POST", P, {"links": ["https://github.com/alice"]}, ALICE)
check("https link saved", st == 200 and d["links"] == ["https://github.com/alice"] and d["handle"] == "alice.dev", (st, d))
for bad_l in [["javascript:alert(1)"], ["http://x.com"], ["data:text/html,x"], ["HTTP://x.com"], ["ftp://x.com"], ["//x.com"], ["https://"],
              ["https://a.com/x y"], ["https://a.com/x\ny"], ["https://a.com/\tx"], ["https://x.com/" + "a" * 190],
              ["https://a.com"] * 4, "https://a.com", [123], [["https://a.com"]], ["https://a.com", "javascript:1"]]:
    st, d = call("POST", P, {"links": bad_l}, ALICE)
    check(f"links {str(bad_l)[:40]!r} -> 400", st == 400, (st, d))
check("link of exactly 200 chars OK", call("POST", P, {"links": ["https://x.com/" + "a" * 186]}, ALICE)[0] == 200)
check("3 links OK and kept in order", call("POST", P, {"links": ["https://a.com", "https://b.com", "https://c.com"]}, ALICE)[1]["links"] == ["https://a.com", "https://b.com", "https://c.com"])
check("rejected links changed nothing", me_row(ALICE, a["id"])["links"] == ["https://a.com", "https://b.com", "https://c.com"])
check("links: blanks dropped, [] clears", call("POST", P, {"links": ["", "  "]}, ALICE)[1]["links"] == [] and call("POST", P, {"links": []}, ALICE)[0] == 200)
st, d = call("POST", P, {"links": ["https://it's.com/\"q\"\\x"]}, ALICE)
check("quotes/backslashes in a link survive intact (parameterized)", st == 200 and d["links"] == ["https://it's.com/\"q\"\\x"], (st, d))
call("POST", P, {"links": []}, ALICE)
st, d = call("POST", P, {"handle": "bob; DROP TABLE students;--"}, ALICE)
check("SQL in handle is just an invalid handle", st == 400 and conn.execute("select count(*) from students").fetchone()[0] >= 3)

# avatars
AV = "/api/me/avatar"
AVURL = re.compile(r"^/api/avatars/[0-9a-f]{32}$")
check("anonymous avatar upload -> 401", call("POST", AV, {"image": durl(PNG)})[0] == 401)
urls = {}
for nm, data, mime in [("PNG", PNG, "image/png"), ("JPEG", JPG, "image/jpeg"), ("WebP", WEBP, "image/webp")]:
    st, d = call("POST", AV, {"image": durl(data, mime)}, ALICE)
    ok = st == 200 and AVURL.match(d.get("avatarUrl") or "")
    check(f"{nm} upload -> 200 with a /api/avatars/<32 hex> url", ok, (st, d))
    if not ok: continue
    gst, hd, raw = call_raw("GET", d["avatarUrl"])
    check(f"{nm}: anonymous GET -> 200, Content-Type {mime}, nosniff, cache header, same bytes",
          gst == 200 and hd.get("Content-Type") == mime and hd.get("X-Content-Type-Options") == "nosniff"
          and hd.get("Cache-Control") == "public, max-age=86400, s-maxage=86400" and raw == data, (gst, hd, raw[:20]))
    if urls: check(f"{nm}: new upload -> new key, old key now 404", d["avatarUrl"] != urls["last"] and call_raw("GET", urls["last"])[0] == 404)
    urls["last"] = d["avatarUrl"]
check("directory shows the avatarUrl; other rows None", me_row(BOB, a["id"])["avatarUrl"] == urls["last"] and me_row(BOB, b["id"])["avatarUrl"] is None)
check("profile response shows the avatarUrl", call("POST", P, {}, ALICE)[1]["avatarUrl"] == urls["last"])
check("one avatar row per student", conn.execute("select count(*) from student_avatars where student_id=%d" % a["id"]).fetchone()[0] == 1)
check("claimed type is ignored: PNG bytes labelled jpeg are stored as png", call_raw("GET", call("POST", AV, {"image": durl(PNG, "image/jpeg")}, ALICE)[1]["avatarUrl"])[1].get("Content-Type") == "image/png")
before = urls["last"] = me_row(ALICE, a["id"])["avatarUrl"]
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
too_big = PNG + b"\x00" * (150 * 1024 - len(PNG) + 1)
exact = PNG + b"\x00" * (150 * 1024 - len(PNG))
for nm, img in [("SVG bytes (claimed png)", durl(SVG, "image/png")), ("SVG data URL", durl(SVG, "image/svg+xml")), ("HTML bytes", durl(b"<html><script>1</script></html>", "image/png")),
                ("random bytes", durl(os.urandom(500), "image/jpeg")), ("PDF renamed", durl(b"%PDF-1.4 hi", "image/jpeg")), ("HEIC-like", durl(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 30, "image/jpeg")),
                ("GIF", durl(b"GIF89a" + b"\x00" * 30, "image/png")), ("RIFF but not WEBP", durl(b"RIFF\x00\x00\x00\x00WAVEfmt " + b"\x00" * 20, "image/webp")),
                ("empty image", durl(b"", "image/png")), ("150KB + 1 byte", durl(too_big)), ("10 MB", durl(b"\xff\xd8\xff" + b"\x00" * (10 * 1024 * 1024), "image/jpeg")),
                ("not a data URL", "https://x.com/a.png"), ("bad base64", "data:image/png;base64,!!!notbase64!!!"), ("number", 5), ("missing", None), ("list", [PNG.hex()])]:
    st, d = call("POST", AV, {"image": img}, ALICE)
    check(f"avatar upload refused (400): {nm}", st == 400, (st, str(d)[:100]))
check("no body image -> 400", call("POST", AV, {}, ALICE)[0] == 400)
check("refused uploads left the old photo alone", me_row(ALICE, a["id"])["avatarUrl"] == before and call_raw("GET", before)[0] == 200)
check("exactly 150 KB is accepted", call("POST", AV, {"image": durl(exact)}, ALICE)[0] == 200)
for k in ["../x", "ZZ" * 16, "abc", "a" * 31, "a" * 33, "A" * 32, "0" * 32, "..%2f..%2fetc", "a" * 31 + "/"]:
    check(f"avatar key {k!r} -> 404", call_raw("GET", "/api/avatars/" + k)[0] == 404, call_raw("GET", "/api/avatars/" + k)[0])
check("avatar GET works with a trailing slash/query string", call_raw("GET", me_row(ALICE, a["id"])["avatarUrl"] + "/")[0] == 200)
check("avatar 404 is JSON, not an image", call_raw("GET", "/api/avatars/" + "0" * 32)[2].startswith(b"{"))
check("other GETs still 401 anonymously (directory)", call("GET", "/api/students")[0] == 401)

# deleting photos
call("POST", AV, {"image": durl(PNG)}, BOB)
bob_url = me_row(BOB, b["id"])["avatarUrl"]
check("anonymous delete own photo -> 401", call("POST", AV + "/delete", {})[0] == 401)
check("anonymous delete of someone's photo -> 401", call("POST", f"/api/students/{b['id']}/avatar/delete", {})[0] == 401)
check("non-founder deleting someone else's photo -> 403", call("POST", f"/api/students/{b['id']}/avatar/delete", {}, ALICE)[0] == 403 and call_raw("GET", bob_url)[0] == 200)
st, d = call("POST", f"/api/students/{b['id']}/avatar/delete", {}, CAROL)
check("founder deleting someone else's photo -> 200 avatarUrl null, old url 404", st == 200 and d == {"avatarUrl": None} and call_raw("GET", bob_url)[0] == 404, (st, d))
check("founder: unknown student -> 404", call("POST", "/api/students/99999/avatar/delete", {}, CAROL)[0] == 404)
check("non-founder: unknown student -> 403", call("POST", "/api/students/99999/avatar/delete", {}, ALICE)[0] == 403)
check("bad student id -> 400", call("POST", "/api/students/abc/avatar/delete", {}, CAROL)[0] == 400)
old_url = me_row(ALICE, a["id"])["avatarUrl"]
st, d = call("POST", AV + "/delete", {}, ALICE)
check("delete own photo -> avatarUrl null; old url 404; directory None", st == 200 and d == {"avatarUrl": None} and call_raw("GET", old_url)[0] == 404 and me_row(ALICE, a["id"])["avatarUrl"] is None, (st, d))
check("deleting when there is no photo is fine", call("POST", AV + "/delete", {}, ALICE)[0] == 200)
call("POST", AV, {"image": durl(PNG)}, ALICE)
st, d = call("POST", f"/api/students/{a['id']}/avatar/delete", {}, ALICE)
check("self-delete through the student route -> 200", st == 200 and d == {"avatarUrl": None}, (st, d))
check("existing edit/delete routes unaffected by the new routes", call("POST", "/api/posts/999999/delete", {}, ALICE)[0] == 404)
GONE = token("gone@geu.ac.in", "Gone")
gone_id = call("POST", "/api/students", {}, GONE)[1]["id"]
call("POST", AV, {"image": durl(PNG)}, GONE)
check("setup: Gone has a photo row", conn.execute("select count(*) from student_avatars where student_id=%d" % gone_id).fetchone()[0] == 1)
conn.execute("DELETE FROM students WHERE id = %d" % gone_id)
check("deleting a student cascades to their avatar row", conn.execute("select count(*) from student_avatars where student_id not in (select id from students)").fetchone()[0] == 0)

# other routes return the new fields too / existing update keeps them
st, d = call("POST", f"/api/students/{a['id']}/update", {"department": "CSE", "skills": ["Go"], "interests": [], "year": 2}, ALICE)
check("existing /update still works and keeps handle", st == 200 and d.get("handle") == "alice.dev", (st, d))
st, d = call("POST", "/api/students", {}, ALICE)
check("sign-in response of an existing student has the profile fields", d.get("handle") == "alice.dev" and d.get("isNew") is False and "avatarUrl" in d and "links" in d, d)


print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
