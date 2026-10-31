"""The Angular build plus a mock of the FastAPI routes, for screenshots.

It serves dist/frontend/browser and answers /api/... with example data
shaped like backend/app/schemas.py (and core/api/models.ts), so every page
and every state can be captured without PostgreSQL, Ollama or the models.
The offers, companies and profile below are examples, not collected data.

  npx ng build --configuration development
  python tools/screens/mock_api.py            # then http://127.0.0.1:4300

The scenario comes from the X-Mock header (set by the Playwright context):
  guest      no session
  nocv       signed-in candidate without a CV
  cand       signed-in candidate, CV 169 ready
  admin      admin account with CV 169
  empty      candidate whose deck / saved lists are empty
  error      candidate; recommendations / saved answer 500
  slow       candidate; data routes wait 30 s (loading states)
  processing candidate whose CV is still being parsed
"""
import json, os, re, sys, time
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DIST = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "..", "dist", "frontend", "browser")
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 4300

USER = {"id": 7, "email": "arij.k@example.com", "role": "candidate", "language": None,
        "created_at": "2026-10-25T21:10:00Z"}

CAND = {
    "id": 169, "cv_key": "up_9c1f0a77b2d4", "source": "upload", "status": "ready", "stage": None,
    "error": None, "title": "Full Stack Developer (Angular / Spring Boot)", "language": "fr",
    "location": "Tunis", "years_of_experience": 3.9,
    "skills": ["Angular", "TypeScript", "Java", "Spring Boot", "REST API", "PostgreSQL", "Python",
               "pandas", "scikit-learn", "Docker", "Git", "Jira", "SQL", "RxJS", "JUnit",
               "Machine learning", "FastAPI", "Scrum"],
    "experiences": [
        {"title": "Full Stack Developer", "company": "IID Tunis", "start": "2023-08", "end": None},
        {"title": "Développeuse Java (stage PFE)", "company": "Vermeg", "start": "2023-02", "end": "2023-07"},
        {"title": "Stagiaire développement web", "company": "Sofrecom", "start": "2022-07", "end": "2022-08"},
    ],
    "experience_periods": [{"start": "2023-08", "end": None}, {"start": "2023-02", "end": "2023-07"}],
    "education": ["Diplôme d'ingénieur en Data Science et IA — TekUP (2027)",
                  "Licence en informatique de gestion — ISG Tunis (2022)"],
    "languages": ["Arabe", "Français", "Anglais"], "language_codes": ["ar", "fr", "en"],
    "readable_languages": ["ar", "fr", "en"],
    "summary": "Développeuse full stack, trois ans sur des projets clients, en reconversion vers la data science.",
    "experience_text": None,
}

def S(skill, via="list", cv=None):
    return {"skill": skill, "via": via, "cv_skill": cv}

def rec(i, title, company, city, contract, score, matched, missing, nice_m=(), nice_x=(), details=None,
        lang="fr", exp=None, edu=None):
    sim = [0.71, 0.64, 0.58]
    w = [0.3, 0.5, 0.2]
    br = [{"field": f, "similarity": round(min(0.95, score + d), 3), "weight": ww,
           "contribution": round(min(0.95, score + d) * ww, 3)}
          for f, d, ww in zip(["skills", "description", "title"], [0.06, -0.02, 0.09], w)]
    base = sum(b["contribution"] for b in br)
    pen = 0
    req = {"experience": None, "education": None}
    if exp:
        req["experience"] = {"candidate_years": 3.2, "min_years": exp[0], "max_years": exp[1],
                             "fit": exp[2], "penalty": exp[3]}
        pen += exp[3]
    if edu:
        req["education"] = {"candidate_level": "bac+5", "required_level": edu[0], "fit": edu[1], "penalty": edu[2]}
        pen += edu[2]
    return {
        "offer_id": i, "title": title, "company": company, "city": city, "contract_type": contract,
        "language": lang, "url": f"https://www.keejob.com/offres-emploi/{i}/", "score": score,
        "base_score": round(base, 3), "breakdown": br,
        "skills": {"coverage": round(len(matched) / max(1, len(matched) + len(missing)), 2),
                   "matched": [S(*m) if isinstance(m, tuple) else S(m) for m in matched],
                   "missing": [S(m, None) for m in missing],
                   "matched_nice": [S(m) for m in nice_m], "missing_nice": [S(m, None) for m in nice_x]},
        "requirements": req,
        "details": details,
    }

def det(sector, mode, salary, pub, close, langs, desc):
    return {"sector": sector, "work_mode": mode, "salary": salary, "published_at": pub, "closes_at": close,
            "languages": [{"code": c, "candidate_reads": c in ("ar", "fr", "en"), "blocking": c not in ("ar", "fr", "en")}
                          for c in langs], "description": desc}

DESC1 = ("Au sein de notre équipe produit, vous participerez à la conception et au développement de nos applications web "
         "destinées au secteur bancaire.\n\nMissions :\n- Développer des interfaces Angular performantes et accessibles\n"
         "- Concevoir des API REST avec Spring Boot\n- Participer aux revues de code et aux cérémonies Scrum\n"
         "- Rédiger des tests unitaires et d'intégration\n\nProfil recherché :\n- Bac+5 en informatique\n"
         "- 2 à 5 ans d'expérience en développement full stack\n- Maîtrise de Java 17, Spring Boot, Angular 16+\n"
         "- Connaissance de Kubernetes et de CI/CD appréciée\n\nNous offrons : télétravail partiel, assurance groupe, "
         "formations certifiantes.")

RECS = [
    rec(9011, "Développeur Full Stack Java / Angular (H/F)", "Vermeg", "Tunis", "CDI", 0.78,
        ["Angular", "Java", "Spring Boot", ("REST API", "list"), "Git", ("Scrum", "text")],
        ["Kubernetes", "Jenkins"], ["PostgreSQL"], ["Kafka"],
        det("Informatique / Télécoms", "Hybride", "2500 - 3500 TND / Mois", "2026-10-24", "2026-10-29",
            ["fr", "en"], DESC1), exp=(2, 5, 1.0, 0.0), edu=("bac+5", 1.0, 0.0)),
    rec(9012, "Data Analyst Junior", "Talan Tunisie", "Les Berges du Lac", "CDI", 0.71,
        ["Python", "SQL", "pandas", ("Power BI", "vector", "Machine learning")], ["Tableau", "DAX"], [], ["Azure"],
        det("Informatique / Télécoms", "Sur site", None, "2026-10-26", None, ["fr", "en"],
            "Vous rejoindrez la cellule data de Talan pour accompagner nos clients dans leurs projets décisionnels."),
        exp=(0, 2, 0.8, 0.03)),
    rec(9013, "Ingénieur(e) Machine Learning — NLP", "InstaDeep", "Tunis", "CDI", 0.66,
        ["Python", "scikit-learn", "Machine learning", "Docker"], ["PyTorch", "Transformers", "MLOps"], [], [],
        det("Informatique / Télécoms", "À distance", "1 TND / Mois", "2026-10-20", "2026-11-15", ["en"],
            "We are looking for a Machine Learning Engineer to build NLP pipelines for our enterprise products."),
        lang="en", exp=(3, None, 0.9, 0.02)),
    rec(9014, "Développeur Angular Senior", "Sofrecom Tunisie", "Ariana", "CDD", 0.63,
        ["Angular", "TypeScript", "RxJS"], ["NgRx", "Cypress"], [], [],
        det("Informatique / Télécoms", None, None, "2026-10-12", None, [],
            "Renforcement d'une équipe front-end pour un grand opérateur télécom européen."),
        exp=(5, None, 0.5, 0.08)),
    rec(9015, "Consultant(e) Data / BI", "Deloitte Tunisie", "Tunis", "CDI", 0.59,
        ["SQL", "Python"], ["SSIS", "Power BI", "Snowflake"], [], [],
        det("Conseil", "Hybride", "1800 - 2400 TND / Mois", "2026-10-22", "2026-11-05", ["fr", "en", "de"],
            "Accompagner nos clients dans la mise en place de leurs entrepôts de données."), lang="fr"),
    rec(9016, "Stage PFE — Recommandation par IA", "Sopra HR Software", "Tunis", "Stage", 0.55,
        ["Python", "Machine learning"], ["Elasticsearch"], [], [], None),
]

FACETS = {"cities": [{"value": "Tunis", "count": 412}, {"value": "Ariana", "count": 96},
                     {"value": "Sousse", "count": 81}, {"value": "Sfax", "count": 74},
                     {"value": "Les Berges du Lac", "count": 33}, {"value": "Nabeul", "count": 21}],
          "contract_types": [{"value": "CDI", "count": 512}, {"value": "CDD", "count": 183},
                             {"value": "Stage", "count": 77}, {"value": "SIVP", "count": 52},
                             {"value": "Freelance", "count": 9}]}

SAVED = [{"offer_id": 9011, "title": RECS[0]["title"], "company": "Vermeg", "city": "Tunis", "contract_type": "CDI",
          "url": RECS[0]["url"], "is_active": True, "saved_at": "2026-10-26T09:12:00Z"},
         {"offer_id": 8755, "title": "Ingénieur DevOps", "company": "Expensya", "city": "Tunis", "contract_type": "CDI",
          "url": "https://www.keejob.com/offres-emploi/8755/", "is_active": False, "saved_at": "2026-10-19T17:40:00Z"}]
LIKED = [{"offer_id": 9013, "title": RECS[2]["title"], "company": "InstaDeep", "city": "Tunis", "contract_type": "CDI",
          "url": RECS[2]["url"], "is_active": True, "liked_at": "2026-10-26T09:15:00Z"},
         {"offer_id": 9012, "title": RECS[1]["title"], "company": "Talan Tunisie", "city": "Les Berges du Lac",
          "contract_type": "CDI", "url": RECS[1]["url"], "is_active": True, "liked_at": "2026-10-25T22:01:00Z"}]

CFG = {"model": "main", "fusion": "late", "skills": "cosine", "rules": True}
ADMIN_CFG = {"candidate_config": CFG,
             "models": {"main": "paraphrase-multilingual-MiniLM-L12-v2", "baseline": "all-MiniLM-L6-v2",
                        "mpnet": "paraphrase-multilingual-mpnet-base-v2", "e5": "intfloat/multilingual-e5-base"},
             "embedded_models": ["main", "baseline", "mpnet", "e5"],
             "ground_truth": {"frozen_at": "2026-10-19T01:20:00Z", "cvs": [f"cv_{i:08x}" for i in range(34)],
                              "catalog_max_id": 9010}}

def rate(v, n):
    return {"value": v, "low": max(0, v - 0.12), "high": min(1, v + 0.12)} if n else None

def stats(cfg, cands, swiped, likes, dis, saves, opens, pos):
    return {"config": cfg, "candidates": cands, "swiped": swiped, "likes": likes, "dismisses": dis, "saves": saves,
            "opens": opens, "like_rate": rate(likes / swiped, swiped) if swiped else None,
            "dismiss_rate": rate(dis / swiped, swiped) if swiped else None,
            "save_rate": rate(saves / swiped, swiped) if swiped else None, "mean_like_position": pos}

REACTIONS = {"total": stats(None, 6, 74, 31, 37, 6, 12, 4.1),
             "configs": [stats(CFG, 4, 58, 26, 27, 5, 10, 3.6),
                         stats({"model": "e5", "fusion": "late", "skills": "cosine", "rules": False}, 2, 16, 5, 10, 1, 2, 5.8)]}

def run(i, trig, status, start, secs, fetched, errs, new, exp, steps, err=None):
    return {"id": i, "trigger": trig, "status": status, "started_at": start, "finished_at": start if secs else None,
            "seconds": secs, "fetched": fetched, "fetch_errors": errs, "left_for_next_run": 0, "new_offers": new,
            "expired": exp, "reactivated": 1, "open_offers": 931, "open_embedded": 931 if status == "ok" else 905,
            "steps": [{"name": n, "status": s, "seconds": t} for n, s, t in steps], "error": err}
STEPS_OK = [("scrape", "ok", 212.4), ("expire", "ok", 1.2), ("clean", "ok", 3.1), ("load", "ok", 0.9),
            ("skills", "ok", 498.0), ("load_skills", "ok", 0.4), ("embed:main", "ok", 14.2),
            ("embed:baseline", "ok", 9.8), ("embed:mpnet", "ok", 41.0), ("embed:e5", "ok", 118.5)]
REFRESH = {"schedule": {"hour": 3, "minute": 30, "timezone": "Africa/Tunis", "models": ["main", "baseline", "mpnet", "e5"]},
           "totals": {"runs": 4, "ok": 3, "partial": 1, "failed": 0, "running": 0, "fetched": 138, "fetch_errors": 2,
                      "page_success_rate": {"value": 0.986, "low": 0.949, "high": 0.996},
                      "last_success_at": "2026-10-26T02:47:00Z", "median_seconds": 902},
           "runs": [run(4, "schedule", "ok", "2026-10-26T02:30:00Z", 899.5, 41, 0, 27, 6, STEPS_OK),
                    run(3, "schedule", "partial", "2026-10-25T02:30:00Z", 1041.0, 39, 2, 22, 3,
                        STEPS_OK[:-1] + [("embed:e5", "failed", 3.0)], "embed:e5: CUDA not available, out of memory on CPU"),
                    run(2, "schedule", "ok", "2026-10-24T02:30:00Z", 905.0, 31, 0, 18, 9, STEPS_OK),
                    run(1, "manual", "ok", "2026-10-23T16:02:00Z", 640.0, 27, 0, 14, 0, STEPS_OK)]}

ADMIN_CANDS = [dict(CAND, id=169, title=CAND["title"])] + [
    {"id": 100 + i, "cv_key": f"cv_{i:08x}", "source": "test_set", "status": "ready", "stage": None, "error": None,
     "title": t, "language": l, "location": "Tunis", "years_of_experience": y}
    for i, (t, l, y) in enumerate([("Comptable", "fr", 6.5), ("Customer Service Representative", "en", 2.1),
                                   ("Aide-soignante", "fr", 4.0), ("Développeur .NET", "fr", 3.3),
                                   ("Chargée RH", "fr", 5.0), ("Sales Engineer", "en", 7.2)])]

def lab_recs(qs):
    items = [dict(r) for r in RECS]
    out = {"candidate_id": 169, "model": "main", "fusion": "late", "skills_mode": "cosine",
           "weights": {"skills": 0.3, "description": 0.5, "title": 0.2},
           "penalties": {"experience": 0.1, "education": 0.05}, "k": 20,
           "filters": {"languages": ["ar", "fr", "en"], "cities": [], "contract_types": [], "min_score": None},
           "items": items,
           "labels": {"9011": 3, "9012": 2, "9013": 1, "9014": 3, "9015": 0},
           "evaluation": {"cv_key": "cv_00000003", "frozen_at": "2026-10-19T01:20:00Z", "catalog": "frozen",
                          "comparable": True, "relevant_from": 2, "judged_offers": 64, "relevant_offers": 11,
                          "metrics": {"P@10": 0.6, "R@10": 0.545, "NDCG@10": 0.712, "judged@10": 1.0, "MRR@10": 1.0}}}
    if "model=e5" in qs:
        out["model"] = "e5"; out["items"] = list(reversed(items))
    return out

def recs_payload(scn):
    return {"candidate_id": 169, "model": "main", "fusion": "late", "skills_mode": "cosine",
            "weights": {"skills": 0.3, "description": 0.5, "title": 0.2},
            "penalties": {"experience": 0.1, "education": 0.05}, "k": 20,
            "filters": {"languages": ["ar", "fr", "en"], "cities": [], "contract_types": [], "min_score": None},
            "items": [] if scn == "empty" else RECS}

class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=DIST, **kw)

    def log_message(self, *a):
        pass

    def send_json(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def api(self, method):
        scn = self.headers.get("X-Mock", "cand")
        path = urlparse(self.path).path[len("/api"):]
        qs = urlparse(self.path).query
        if path == "/health":
            return self.send_json(200, {"status": "ok", "postgres": "16.4 (Debian)", "pgvector": "0.8.0",
                                        "models": list(ADMIN_CFG["models"].values())})
        if path == "/auth/me":
            if scn == "guest":
                return self.send_json(401, {"detail": "Not signed in"})
            # The account's language comes from the X-Lang header (shoot.py --lang),
            # as a real account that picked it; PATCH answers with the new one.
            lang = self.body.get("language") if method == "PATCH" else self.headers.get("X-Lang")
            return self.send_json(200, dict(USER, role="admin" if scn == "admin" else "candidate", language=lang))
        if path in ("/auth/login", "/auth/register"):
            return self.send_json(401, {"detail": "Wrong email or password"})
        if path == "/candidates":
            if scn == "nocv":
                return self.send_json(200, [])
            c = dict(CAND)
            if scn == "processing":
                c.update(status="processing", stage="understanding")
            return self.send_json(200, [c])
        if path == "/offers/facets":
            return self.send_json(200, FACETS)
        if scn == "slow" and path.startswith("/candidates/169"):
            time.sleep(30)
        if path == "/candidates/169":
            c = dict(CAND)
            if scn == "processing":
                c.update(status="processing", stage="understanding")
            return self.send_json(200, c)
        if path == "/candidates/169/recommendations":
            if scn == "error":
                return self.send_json(500, {"detail": "Internal Server Error"})
            return self.send_json(200, recs_payload(scn))
        if path == "/candidates/169/saved":
            if scn == "error":
                return self.send_json(500, {"detail": "boom"})
            return self.send_json(200, [] if scn == "empty" else SAVED)
        if path == "/candidates/169/liked":
            if scn == "error":
                return self.send_json(500, {"detail": "boom"})
            return self.send_json(200, [] if scn == "empty" else LIKED)
        if path.startswith("/candidates/169/feedback"):
            return self.send_json(200, {"id": 1, "candidate_id": 169, "offer_id": 9011, "action": "like",
                                        "undoes": None, "created_at": "2026-10-26T12:00:00Z"})
        if path == "/admin/config":
            return self.send_json(200, ADMIN_CFG)
        if path == "/admin/candidates":
            src = re.search(r"source=(\w+)", qs)
            lst = [c for c in ADMIN_CANDS if not src or c["source"] == src.group(1)]
            return self.send_json(200, lst)
        if re.fullmatch(r"/admin/candidates/\d+", path):
            return self.send_json(200, dict(CAND, id=int(path.rsplit("/", 1)[1])))
        if re.fullmatch(r"/admin/candidates/\d+/recommendations", path):
            return self.send_json(200, lab_recs(qs))
        if path == "/admin/reactions":
            return self.send_json(200, REACTIONS)
        if path == "/admin/refresh-runs":
            return self.send_json(200, REFRESH)
        return self.send_json(404, {"detail": "Not found"})

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self.api("GET")
        p = urlparse(self.path).path
        if not os.path.exists(os.path.join(DIST, p.lstrip("/"))) or p == "/":
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self, method="POST"):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            self.body = json.loads(raw or b"{}")
        except ValueError:
            self.body = {}
        return self.api(method)

    def do_PUT(self):
        return self.do_POST("PUT")

    def do_PATCH(self):
        return self.do_POST("PATCH")

ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
