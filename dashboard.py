"""
dashboard.py - Web Dashboard for Multi-Portal Job Bot
Run: python dashboard.py
Open: http://localhost:1112
"""

import os
import sys
import json
import csv
import threading
import time
import logging
from datetime import datetime
from flask import Flask, render_template, request, jsonify, Response
import queue

# ── Dependency check ──────────────────────────────────────────────────────────
def check_deps():
    missing = []
    for pkg, imp in [("flask", "flask"), ("yaml", "yaml"), ("selenium", "selenium")]:
        try:
            __import__(imp)
        except ImportError:
            missing.append(pkg if pkg != "yaml" else "pyyaml")
    if missing:
        print(f"❌ Missing: pip install {' '.join(missing)}")
        sys.exit(1)

check_deps()

import yaml

app = Flask(__name__)
app.secret_key = "jobbot-dashboard-1112"

# ── Global state ──────────────────────────────────────────────────────────────
job_results = []          # all jobs found this session
run_log = []              # live log lines
run_status = "idle"       # idle | running | done | error
run_stats = {}            # per-portal stats
event_queue = queue.Queue()  # SSE events
active_thread = None
profiles = {}             # loaded from profiles.yaml
posts_history    = []        # in-memory post history (also persisted to POSTS_JSON)
post_thread      = None
post_status      = "idle"    # idle | posting | done | error
scheduled_posts  = []        # time-based post queue

PROFILES_FILE      = "profiles.yaml"
JOBS_CSV           = "outputs/jobs_found.csv"
POSTS_JSON         = "outputs/posts.json"
SCHEDULED_JSON     = "outputs/scheduled_posts.json"
GEMINI_MODEL       = "gemini-2.5-pro"

# ── Chrome profile (set at runtime from UI) ───────────────────────────────────
_chrome_user_data  = ""     # populated when any browser-launching request arrives
_chrome_profile_dir = "Default"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
logger = logging.getLogger(__name__)


# ── Profile management ────────────────────────────────────────────────────────
def load_profiles() -> dict:
    if os.path.exists(PROFILES_FILE):
        with open(PROFILES_FILE, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    # Create default profiles file
    defaults = {
        "profiles": {
            "Azure Admin": {
                "keywords": ["Azure Administrator", "AZ-104", "Cloud Administrator"],
                "location": "Noida",
                "experience_min": 3,
                "experience_max": 8,
                "salary_min_lpa": 8,
                "salary_max_lpa": 15,
                "portals": ["linkedin", "naukri", "indeed", "foundit", "shine", "timesjobs"],
            },
            "IT Trainer": {
                "keywords": ["IT Trainer", "Microsoft Trainer", "Corporate Trainer Cloud"],
                "location": "Delhi NCR",
                "experience_min": 2,
                "experience_max": 10,
                "salary_min_lpa": 6,
                "salary_max_lpa": 14,
                "portals": ["linkedin", "naukri", "indeed"],
            },
        }
    }
    with open(PROFILES_FILE, "w", encoding="utf-8") as f:
        yaml.dump(defaults, f, default_flow_style=False)
    return defaults


def save_profiles(data: dict):
    with open(PROFILES_FILE, "w", encoding="utf-8") as f:
        yaml.dump(data, f, default_flow_style=False)


def load_existing_jobs() -> list:
    jobs = []
    if os.path.exists(JOBS_CSV):
        try:
            with open(JOBS_CSV, encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    jobs.append(dict(row))
        except Exception:
            pass
    return jobs


# ── Gemini helper ────────────────────────────────────────────────────────────
def gemini_generate(prompt: str, api_key: str) -> tuple:
    """Returns (text, error_or_None)."""
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
        )
        return response.text.strip(), None
    except ImportError:
        return "", "google-genai not installed — run: pip install google-genai"
    except Exception as e:
        return "", str(e)


# ── Chrome profile helper ─────────────────────────────────────────────────────
def _open_driver(user_data_dir: str = "", profile_dir: str = "Default"):
    from core.browser import get_driver
    return get_driver(headless=False,
                      user_data_dir=user_data_dir,
                      profile_dir=profile_dir or "Default")


def _chrome_args(data: dict) -> tuple:
    """Extract (user_data_dir, profile_dir) from a request payload."""
    if data.get("use_chrome_profile"):
        from core.browser import DEFAULT_CHROME_PROFILE
        udd = (data.get("chrome_profile_dir") or "").strip() or DEFAULT_CHROME_PROFILE
        pd  = (data.get("chrome_profile_name") or "Default").strip()
        return udd, pd
    return "", "Default"


# ── Post history persistence ──────────────────────────────────────────────────
def load_posts() -> list:
    if os.path.exists(POSTS_JSON):
        try:
            with open(POSTS_JSON, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []


def save_post(entry: dict):
    global posts_history
    posts_history.insert(0, entry)
    os.makedirs("outputs", exist_ok=True)
    with open(POSTS_JSON, "w", encoding="utf-8") as f:
        json.dump(posts_history, f, ensure_ascii=False, indent=2)


# ── Scheduled posts persistence ──────────────────────────────────────────────
def load_scheduled() -> list:
    if os.path.exists(SCHEDULED_JSON):
        try:
            with open(SCHEDULED_JSON, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []


def save_scheduled():
    os.makedirs("outputs", exist_ok=True)
    with open(SCHEDULED_JSON, "w", encoding="utf-8") as f:
        json.dump(scheduled_posts, f, ensure_ascii=False, indent=2)


# ── Scheduler background thread ───────────────────────────────────────────────
def _fire_scheduled_post(p: dict):
    """Run in its own thread to post a scheduled entry."""
    entry = {
        "text": p["text"],
        "status": "pending",
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "note": f"Scheduled for {p['scheduled_time']}",
    }
    try:
        from core.models import JobTracker
        from portals.linkedin import LinkedInPortal

        driver = _open_driver(p.get("user_data_dir", ""), p.get("profile_dir", "Default"))
        driver.implicitly_wait(5)
        merged_cfg = {
            "profile": {},
            "search": {},
            "portals": {"linkedin": {"email": p["li_email"], "password": p["li_password"], "enabled": True}},
            "browser": {"headless": False},
        }
        tracker = JobTracker("outputs/posts_tracker.csv")
        li = LinkedInPortal(driver, merged_cfg, tracker)

        if li.login():
            success = li.post(p["text"])
            entry["status"] = "posted" if success else "failed"
            if not success:
                entry["error"] = "Post action failed"
        else:
            entry["status"] = "failed"
            entry["error"] = "LinkedIn login failed"
        try:
            driver.quit()
        except Exception:
            pass
    except Exception as e:
        entry["status"] = "failed"
        entry["error"] = str(e)
        logger.error(f"Scheduled post error: {e}")

    save_post(entry)
    for sp in scheduled_posts:
        if sp.get("id") == p["id"]:
            sp["status"] = entry["status"]
            break
    save_scheduled()
    emit("scheduled_post_done", {"id": p["id"], "status": entry["status"]})


def run_scheduler():
    """Background thread: checks every 30 s for due scheduled posts."""
    while True:
        time.sleep(30)
        now_str = datetime.now().strftime("%Y-%m-%dT%H:%M")
        for p in list(scheduled_posts):
            if p.get("status") != "pending":
                continue
            sched = p.get("scheduled_time", "")[:16]
            if not sched:
                continue
            # Don't fire posts that are more than 2 hours late (app was likely offline)
            try:
                diff = (datetime.now() - datetime.strptime(sched, "%Y-%m-%dT%H:%M")).total_seconds()
                if diff > 7200:
                    p["status"] = "missed"
                    save_scheduled()
                    continue
            except Exception:
                pass
            if sched <= now_str:
                p["status"] = "posting"
                save_scheduled()
                emit("scheduled_post_firing", {"id": p["id"], "preview": p["text"][:80]})
                threading.Thread(target=_fire_scheduled_post, args=(dict(p),), daemon=True).start()


# ── SSE event emitter ─────────────────────────────────────────────────────────
def emit(event_type: str, data: dict):
    event_queue.put({"type": event_type, "data": data})


# ── Bot runner (runs in background thread) ────────────────────────────────────
def run_bot_thread(search_config: dict, portal_creds: dict, gemini_key: str = "",
                   user_data_dir: str = "", profile_dir: str = "Default"):
    global run_status, job_results, run_stats

    run_status = "running"
    emit("status", {"status": "running"})

    def log(msg: str, level: str = "info"):
        ts = datetime.now().strftime("%H:%M:%S")
        entry = {"ts": ts, "msg": msg, "level": level}
        run_log.append(entry)
        emit("log", entry)
        logger.info(msg)

    try:
        from core.browser import get_driver
        from core.models import JobTracker, Job

        os.makedirs("outputs", exist_ok=True)
        tracker = JobTracker(JOBS_CSV)

        keywords   = search_config.get("keywords", [])
        location   = search_config.get("location", "India")
        exp_min    = search_config.get("experience_min", 0)
        exp_max    = search_config.get("experience_max", 15)
        sal_min    = search_config.get("salary_min_lpa", 0)
        sal_max    = search_config.get("salary_max_lpa", 99)
        portals_en = search_config.get("portals", [])
        max_each   = search_config.get("max_per_portal", 10)
        blacklist_co  = [c.lower() for c in search_config.get("blacklisted_companies", []) if c]
        blacklist_kw  = [k.lower() for k in search_config.get("blacklisted_keywords", []) if k]

        log(f"Starting search — {len(keywords)} keywords across {len(portals_en)} portals")
        log(f"Location: {location}  |  Exp: {exp_min}-{exp_max} yrs  |  Salary: {sal_min}-{sal_max} LPA")
        if user_data_dir:
            log(f"Using Chrome profile: {profile_dir} from {user_data_dir}")

        driver = _open_driver(user_data_dir, profile_dir)
        driver.implicitly_wait(5)

        # Build a merged config for portal classes
        merged_cfg = {
            "profile": portal_creds.get("profile", {}),
            "search": {
                "keywords": keywords,
                "location": location,
                "experience_min": exp_min,
                "experience_max": exp_max,
                "date_posted": search_config.get("date_posted", "past_week"),
                "max_per_portal": max_each,
                "blacklisted_companies": blacklist_co,
                "blacklisted_keywords": blacklist_kw,
            },
            "portals": portal_creds.get("portals", {}),
            "browser": {"headless": False},
        }

        PORTAL_MAP = {
            "linkedin":  ("portals.linkedin",  "LinkedInPortal"),
            "naukri":    ("portals.naukri",    "NaukriPortal"),
            "indeed":    ("portals.indeed",    "IndeedPortal"),
            "foundit":   ("portals.foundit",   "FounditPortal"),
            "shine":     ("portals.shine",     "ShinePortal"),
            "timesjobs": ("portals.timesjobs", "TimesJobsPortal"),
        }

        import importlib

        for portal_key in portals_en:
            if portal_key not in PORTAL_MAP:
                continue

            # Mark portal enabled in config
            if portal_key in merged_cfg["portals"]:
                merged_cfg["portals"][portal_key]["enabled"] = True

            log(f"\n{'─'*40}")
            log(f"🌐 Portal: {portal_key.upper()}")

            try:
                mod_path, cls_name = PORTAL_MAP[portal_key]
                module = importlib.import_module(mod_path)
                cls = getattr(module, cls_name)
                portal_obj = cls(driver, merged_cfg, tracker)

                if gemini_key:
                    profile_ctx = json.dumps(merged_cfg.get("profile", {}))
                    def _make_ai_fn(key, ctx):
                        def _ai_fn(question):
                            prompt = (
                                f"You are filling a job application form.\n"
                                f"Candidate profile: {ctx}\n\n"
                                f"Question: {question}\n\n"
                                f"Answer in 1-3 sentences, professional tone. "
                                f"Output ONLY the answer text."
                            )
                            text, _ = gemini_generate(prompt, key)
                            return text
                        return _ai_fn
                    portal_obj.ai_fn = _make_ai_fn(gemini_key, profile_ctx)

                logged_in = portal_obj.login()
                if not logged_in:
                    log(f"❌ {portal_key}: Login failed", "error")
                    continue

                log(f"✅ {portal_key}: Logged in")
                portal_obj.search_and_apply()

                applied = portal_obj.applied_count
                log(f"✅ {portal_key}: Done — {applied} applications")

                # Push new jobs to dashboard
                for job in tracker.jobs:
                    if job.portal.lower() == portal_key:
                        emit("job", {
                            "portal": job.portal,
                            "title": job.title,
                            "company": job.company,
                            "location": job.location,
                            "salary": job.salary,
                            "apply_status": job.apply_status,
                            "job_url": job.job_url,
                            "scraped_at": job.scraped_at,
                        })

            except Exception as e:
                log(f"❌ {portal_key} crashed: {e}", "error")

            tracker.save()

        log("💾 All results saved to outputs/jobs_found.csv")

        # Final stats
        summary = tracker.summary()
        run_stats = summary
        emit("summary", summary)
        run_status = "done"
        emit("status", {"status": "done"})
        log("🏁 Run complete!")

        try:
            driver.quit()
        except Exception:
            pass

    except Exception as e:
        run_status = "error"
        emit("status", {"status": "error", "msg": str(e)})
        log(f"💥 Fatal error: {e}", "error")


# ── LinkedIn post runner (background thread) ──────────────────────────────────
def run_post_thread(text: str, li_email: str, li_password: str,
                    user_data_dir: str = "", profile_dir: str = "Default"):
    global post_status

    post_status = "posting"
    emit("post_status", {"status": "posting"})

    entry = {
        "text": text,
        "status": "pending",
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    try:
        from core.models import JobTracker

        driver = _open_driver(user_data_dir, profile_dir)
        driver.implicitly_wait(5)

        merged_cfg = {
            "profile": {},
            "search":  {},
            "portals": {"linkedin": {"email": li_email, "password": li_password, "enabled": True}},
            "browser": {"headless": False},
        }

        from portals.linkedin import LinkedInPortal
        tracker_path = "outputs/posts_tracker.csv"
        tracker = JobTracker(tracker_path)
        li = LinkedInPortal(driver, merged_cfg, tracker)

        logged_in = li.login()
        if not logged_in:
            entry["status"] = "failed"
            entry["error"] = "LinkedIn login failed"
            emit("post_status", {"status": "error", "msg": "LinkedIn login failed"})
            post_status = "error"
        else:
            success = li.post(text)
            entry["status"] = "posted" if success else "failed"
            if not success:
                entry["error"] = "Post action failed — check browser"
            post_status = "done" if success else "error"
            emit("post_status", {"status": post_status, "entry": entry})

        try:
            driver.quit()
        except Exception:
            pass

    except Exception as e:
        entry["status"] = "failed"
        entry["error"] = str(e)
        post_status = "error"
        emit("post_status", {"status": "error", "msg": str(e)})
        logger.error(f"Post thread error: {e}")

    save_post(entry)


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    global profiles
    profiles = load_profiles()
    existing_jobs = load_existing_jobs()
    return render_template("dashboard.html",
                           profiles=profiles.get("profiles", {}),
                           existing_jobs=existing_jobs,
                           run_status=run_status)


@app.route("/api/start", methods=["POST"])
def start_run():
    global active_thread, run_status, job_results, run_log, run_stats

    if run_status == "running":
        return jsonify({"error": "A run is already in progress"}), 400

    data = request.json or {}
    search_config  = data.get("search_config", {})
    portal_creds   = data.get("portal_creds", {})
    gemini_key     = data.get("gemini_key", "").strip() if data.get("use_ai_forms") else ""
    udd, pd        = _chrome_args(data)

    job_results = []
    run_log = []
    run_stats = {}
    run_status = "idle"

    active_thread = threading.Thread(
        target=run_bot_thread,
        args=(search_config, portal_creds, gemini_key, udd, pd),
        daemon=True
    )
    active_thread.start()

    return jsonify({"status": "started"})


@app.route("/api/stop", methods=["POST"])
def stop_run():
    global run_status
    run_status = "done"
    emit("status", {"status": "stopped"})
    return jsonify({"status": "stopped"})


@app.route("/api/status")
def get_status():
    return jsonify({
        "status": run_status,
        "stats": run_stats,
        "log_count": len(run_log),
    })


@app.route("/api/jobs")
def get_jobs():
    return jsonify(load_existing_jobs())


@app.route("/api/profiles", methods=["GET"])
def get_profiles():
    p = load_profiles()
    return jsonify(p.get("profiles", {}))


@app.route("/api/profiles", methods=["POST"])
def save_profile():
    data = request.json or {}
    name = data.get("name", "").strip()
    profile_data = data.get("profile", {})
    if not name:
        return jsonify({"error": "Profile name required"}), 400
    p = load_profiles()
    if "profiles" not in p:
        p["profiles"] = {}
    p["profiles"][name] = profile_data
    save_profiles(p)
    return jsonify({"status": "saved", "name": name})


@app.route("/api/profiles/<name>", methods=["DELETE"])
def delete_profile(name):
    p = load_profiles()
    if name in p.get("profiles", {}):
        del p["profiles"][name]
        save_profiles(p)
    return jsonify({"status": "deleted"})


@app.route("/api/clear-jobs", methods=["POST"])
def clear_jobs():
    if os.path.exists(JOBS_CSV):
        os.remove(JOBS_CSV)
    return jsonify({"status": "cleared"})


@app.route("/api/posts")
def get_posts():
    return jsonify({"posts": posts_history, "status": post_status})


# ── Gemini post suggestion ─────────────────────────────────────────────────────
@app.route("/api/post/suggest", methods=["POST"])
def suggest_post():
    data = request.json or {}
    topic      = (data.get("topic") or "").strip()
    gemini_key = (data.get("gemini_key") or "").strip()
    if not topic:
        return jsonify({"error": "Topic is required"}), 400
    if not gemini_key:
        return jsonify({"error": "Gemini API key is required — add it in the Credentials tab"}), 400
    prompt = (
        f"Write a professional LinkedIn post about:\n\n{topic}\n\n"
        "Guidelines: 150–300 words, hook opening, short paragraphs, "
        "end with a question or CTA, 3–5 hashtags. "
        "Output ONLY the post text."
    )
    text, err = gemini_generate(prompt, gemini_key)
    if err:
        return jsonify({"error": err}), 500
    return jsonify({"text": text})


# ── Scheduled posts ────────────────────────────────────────────────────────────
@app.route("/api/post/schedule", methods=["POST"])
def schedule_post():
    import uuid
    data           = request.json or {}
    text           = (data.get("text") or "").strip()
    scheduled_time = (data.get("scheduled_time") or "").strip()
    li_email       = (data.get("li_email") or "").strip()
    li_password    = (data.get("li_password") or "").strip()
    udd, pd        = _chrome_args(data)

    if not text:
        return jsonify({"error": "Post text is required"}), 400
    if not scheduled_time:
        return jsonify({"error": "Scheduled time is required"}), 400

    entry = {
        "id":               str(uuid.uuid4())[:8],
        "text":             text,
        "scheduled_time":   scheduled_time,
        "status":           "pending",
        "created_at":       datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "li_email":         li_email,
        "li_password":      li_password,
        "user_data_dir":    udd,
        "profile_dir":      pd,
    }
    scheduled_posts.append(entry)
    save_scheduled()
    return jsonify({"status": "scheduled", "id": entry["id"]})


@app.route("/api/post/scheduled", methods=["GET"])
def get_scheduled_posts():
    return jsonify({"posts": [
        {k: v for k, v in p.items() if k not in ("li_email", "li_password")}
        for p in scheduled_posts
    ]})


@app.route("/api/post/scheduled/<post_id>", methods=["DELETE"])
def cancel_scheduled_post(post_id):
    for p in scheduled_posts:
        if p.get("id") == post_id:
            p["status"] = "cancelled"
            save_scheduled()
            return jsonify({"status": "cancelled"})
    return jsonify({"error": "Not found"}), 404


# ── LinkedIn inbox & reply ─────────────────────────────────────────────────────
@app.route("/api/chrome-profiles", methods=["GET"])
def list_chrome_profiles():
    """Return available Chrome profiles on this machine."""
    from core.browser import DEFAULT_CHROME_PROFILE
    import json as _json
    results = []
    base = DEFAULT_CHROME_PROFILE
    if not os.path.exists(base):
        return jsonify({"profiles": [], "base": base})
    candidates = ["Default"] + sorted(
        d for d in os.listdir(base)
        if d.startswith("Profile") and os.path.isdir(os.path.join(base, d))
    )
    for d in candidates:
        pref_file = os.path.join(base, d, "Preferences")
        name = d
        try:
            with open(pref_file, encoding="utf-8") as f:
                prefs = _json.load(f)
            name = prefs.get("profile", {}).get("name") or d
        except Exception:
            pass
        results.append({"dir": d, "name": name})
    return jsonify({"profiles": results, "base": base})


@app.route("/api/chat/inbox", methods=["POST"])
def fetch_inbox():
    data        = request.json or {}
    li_email    = (data.get("li_email") or "").strip()
    li_password = (data.get("li_password") or "").strip()
    udd, pd     = _chrome_args(data)
    try:
        from core.models import JobTracker
        from portals.linkedin import LinkedInPortal

        driver = _open_driver(udd, pd)
        driver.implicitly_wait(5)
        merged_cfg = {
            "profile": {}, "search": {},
            "portals": {"linkedin": {"email": li_email, "password": li_password, "enabled": True}},
            "browser": {"headless": False},
        }
        li = LinkedInPortal(driver, merged_cfg, JobTracker("outputs/posts_tracker.csv"))
        if not li.login():
            try: driver.quit()
            except Exception: pass
            return jsonify({"error": "LinkedIn login failed — check credentials or use Chrome profile"}), 400
        conversations = li.get_inbox()
        try: driver.quit()
        except Exception: pass
        return jsonify({"conversations": conversations})
    except Exception as e:
        logger.error(f"Inbox error: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/api/chat/suggest", methods=["POST"])
def suggest_reply():
    data       = request.json or {}
    sender     = (data.get("sender") or "someone").strip()
    message    = (data.get("message") or "").strip()
    context    = (data.get("context") or "").strip()
    gemini_key = (data.get("gemini_key") or "").strip()
    if not message:
        return jsonify({"error": "Message text is required"}), 400
    if not gemini_key:
        return jsonify({"error": "Gemini API key is required"}), 400
    prompt = (
        f"You received this LinkedIn message from {sender}:\n\n\"{message}\"\n\n"
        + (f"About you: {context}\n\n" if context else "")
        + "Write a professional, friendly reply (2–4 sentences). Output ONLY the reply."
    )
    text, err = gemini_generate(prompt, gemini_key)
    if err:
        return jsonify({"error": err}), 500
    return jsonify({"reply": text})


@app.route("/api/chat/reply", methods=["POST"])
def send_reply():
    data             = request.json or {}
    conversation_url = (data.get("url") or "").strip()
    reply_text       = (data.get("reply") or "").strip()
    li_email         = (data.get("li_email") or "").strip()
    li_password      = (data.get("li_password") or "").strip()
    udd, pd          = _chrome_args(data)
    if not conversation_url or not reply_text:
        return jsonify({"error": "URL and reply text required"}), 400
    try:
        from core.models import JobTracker
        from portals.linkedin import LinkedInPortal

        driver = _open_driver(udd, pd)
        driver.implicitly_wait(5)
        merged_cfg = {
            "profile": {}, "search": {},
            "portals": {"linkedin": {"email": li_email, "password": li_password, "enabled": True}},
            "browser": {"headless": False},
        }
        li = LinkedInPortal(driver, merged_cfg, JobTracker("outputs/posts_tracker.csv"))
        if not li.login():
            try: driver.quit()
            except Exception: pass
            return jsonify({"error": "LinkedIn login failed — check credentials or use Chrome profile"}), 400
        success = li.reply_to_conversation(conversation_url, reply_text)
        try: driver.quit()
        except Exception: pass
        return jsonify({"status": "sent" if success else "failed"})
    except Exception as e:
        logger.error(f"Reply error: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/api/post/now", methods=["POST"])
def post_now():
    global post_thread, post_status

    if post_status == "posting":
        return jsonify({"error": "A post is already being published"}), 400

    data = request.json or {}
    text        = (data.get("text") or "").strip()
    li_email    = (data.get("li_email") or "").strip()
    li_password = (data.get("li_password") or "").strip()
    udd, pd     = _chrome_args(data)

    if not text:
        return jsonify({"error": "Post text is required"}), 400

    post_status = "idle"
    post_thread = threading.Thread(
        target=run_post_thread,
        args=(text, li_email, li_password, udd, pd),
        daemon=True,
    )
    post_thread.start()
    return jsonify({"status": "started"})


@app.route("/stream")
def stream():
    """Server-Sent Events endpoint for live updates."""
    def event_generator():
        while True:
            try:
                event = event_queue.get(timeout=30)
                data = json.dumps(event)
                yield f"data: {data}\n\n"
            except queue.Empty:
                yield f"data: {json.dumps({'type': 'ping'})}\n\n"
    return Response(event_generator(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    os.makedirs("templates", exist_ok=True)
    os.makedirs("outputs", exist_ok=True)
    profiles = load_profiles()
    posts_history[:] = load_posts()
    scheduled_posts[:] = load_scheduled()
    threading.Thread(target=run_scheduler, daemon=True).start()
    print("\n" + "="*55)
    print("  Job Bot Dashboard")
    print("  http://localhost:1112")
    print("="*55 + "\n")
    app.run(host="0.0.0.0", port=1112, debug=False, threaded=True)
