"""
main.py - Multi-Portal Job Bot Entry Point

Usage:
  python main.py                    → run all enabled portals (jobs + posting)
  python main.py --jobs-only        → only job search/apply
  python main.py --post-only        → only LinkedIn post
  python main.py --portal linkedin  → run a specific portal only
  python main.py --list-portals     → show all available portals
"""

import sys
import os
import argparse
import logging
from datetime import datetime

# ── Dependency check ─────────────────────────────────────────────────────────
def check_deps():
    missing = []
    try:
        import yaml
    except ImportError:
        missing.append("pyyaml")
    try:
        import selenium
    except ImportError:
        missing.append("selenium")
    if missing:
        print(f"❌ Missing packages: {', '.join(missing)}")
        print(f"   Run: pip install {' '.join(missing)}")
        sys.exit(1)

check_deps()

import yaml

# ── Local imports ─────────────────────────────────────────────────────────────
from core.browser import get_driver
from core.models import JobTracker


PORTALS = {
    "linkedin":  ("portals.linkedin",  "LinkedInPortal"),
    "naukri":    ("portals.naukri",    "NaukriPortal"),
    "indeed":    ("portals.indeed",    "IndeedPortal"),
    "foundit":   ("portals.foundit",   "FounditPortal"),
    "shine":     ("portals.shine",     "ShinePortal"),
    "timesjobs": ("portals.timesjobs", "TimesJobsPortal"),
}


def setup_logging(log_file: str = None):
    os.makedirs("outputs", exist_ok=True)
    handlers = [logging.StreamHandler(sys.stdout)]
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
    )


def load_config(path: str) -> dict:
    if not os.path.exists(path):
        print(f"❌ Config file not found: {path}")
        sys.exit(1)
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def validate_config(config: dict) -> bool:
    portals_cfg = config.get("portals", {})
    any_enabled = any(v.get("enabled", False) for v in portals_cfg.values())
    if not any_enabled:
        logging.warning("⚠️  No portals are enabled in config.yaml")
        return False
    return True


def print_banner():
    print("""
╔══════════════════════════════════════════════════════════╗
║        Multi-Portal Job Bot  🚀                         ║
║  LinkedIn · Naukri · Indeed · Foundit · Shine · Times   ║
╚══════════════════════════════════════════════════════════╝
""")


def print_summary(tracker: JobTracker, post_results: dict):
    summary = tracker.summary()
    print("\n" + "=" * 60)
    print("  📊  RUN SUMMARY")
    print("=" * 60)
    total_applied = 0
    total_found = 0

    for portal, counts in summary.items():
        a = counts["applied"]
        s = counts["skipped"]
        f = counts["failed"]
        found = counts["found"]
        total_applied += a
        total_found += found
        print(f"  {portal:<12}  found: {found:<4}  ✅ applied: {a:<4}  ⏭️ skipped: {s:<4}  ❌ failed: {f}")

    print("-" * 60)
    print(f"  {'TOTAL':<12}  found: {total_found:<4}  ✅ applied: {total_applied}")

    if post_results:
        print(f"\n  📝 LinkedIn Posts: {post_results.get('succeeded', 0)} succeeded / "
              f"{post_results.get('failed', 0)} failed")

    print("=" * 60)
    print(f"  Finished: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  CSV saved to: outputs/jobs_found.csv")
    print("=" * 60 + "\n")


def get_portal_instance(portal_key: str, driver, config: dict, tracker: JobTracker):
    """Dynamically imports and instantiates a portal class."""
    import importlib
    module_path, class_name = PORTALS[portal_key]
    module = importlib.import_module(module_path)
    cls = getattr(module, class_name)
    return cls(driver, config, tracker)


def main():
    print_banner()

    parser = argparse.ArgumentParser(description="Multi-Portal Job Bot")
    parser.add_argument("--jobs-only",    action="store_true", help="Only run job search/apply")
    parser.add_argument("--post-only",    action="store_true", help="Only run LinkedIn posting")
    parser.add_argument("--portal",       type=str, help=f"Run a single portal: {', '.join(PORTALS.keys())}")
    parser.add_argument("--list-portals", action="store_true", help="List all portals and exit")
    parser.add_argument("--config",       default="config.yaml", help="Path to config file")
    args = parser.parse_args()

    if args.list_portals:
        print("Available portals:")
        for k in PORTALS:
            print(f"  • {k}")
        return

    config = load_config(args.config)
    log_cfg = config.get("output", {})
    setup_logging(log_cfg.get("log_file", "outputs/bot_log.txt"))

    logger = logging.getLogger(__name__)

    if not validate_config(config):
        logger.error("Fix config.yaml and re-run.")
        sys.exit(1)

    # Determine which portals to run
    if args.portal:
        portal_key = args.portal.lower()
        if portal_key not in PORTALS:
            logger.error(f"Unknown portal '{portal_key}'. Use --list-portals to see options.")
            sys.exit(1)
        portals_to_run = [portal_key]
    else:
        portals_to_run = list(PORTALS.keys())

    run_jobs = not args.post_only
    run_posts = not args.jobs_only

    # Setup tracker
    tracker = JobTracker(log_cfg.get("csv_file", "outputs/jobs_found.csv"))
    post_results = {}

    # Launch browser
    browser_cfg = config.get("browser", {})
    logger.info(f"Launching browser (headless={browser_cfg.get('headless', False)})...")
    driver = None

    try:
        driver = get_driver(headless=browser_cfg.get("headless", False))
        driver.implicitly_wait(5)

        # ── LinkedIn post first ─────────────────────────────────────────────
        if run_posts and not args.portal:
            posting_cfg = config.get("linkedin_posting", {})
            if posting_cfg.get("enabled", False):
                from portals.linkedin import LinkedInPortal
                li = LinkedInPortal(driver, config, tracker)
                logged_in = li.login()
                if logged_in:
                    posts = posting_cfg.get("posts", [])
                    post_results = {"attempted": 0, "succeeded": 0, "failed": 0}
                    for i, p in enumerate(posts, 1):
                        text = p.get("text", "").strip()
                        if not text:
                            continue
                        logger.info(f"\n📝 Publishing LinkedIn post {i}/{len(posts)}...")
                        post_results["attempted"] += 1
                        ok = li.post(text)
                        if ok:
                            post_results["succeeded"] += 1
                        else:
                            post_results["failed"] += 1
                        if i < len(posts):
                            import time
                            logger.info("Waiting 30s before next post...")
                            time.sleep(30)

        # ── Run job portals ─────────────────────────────────────────────────
        if run_jobs:
            for portal_key in portals_to_run:
                portal_cfg = config.get("portals", {}).get(portal_key, {})
                if not portal_cfg.get("enabled", False):
                    logger.info(f"⏭️  {portal_key}: disabled, skipping.")
                    continue

                try:
                    portal = get_portal_instance(portal_key, driver, config, tracker)
                    portal.run()
                except Exception as e:
                    logger.error(f"❌ Portal {portal_key} crashed: {e}", exc_info=True)

                # Save progress after each portal
                tracker.save()

    except KeyboardInterrupt:
        logger.info("\n⚠️  Interrupted by user. Saving progress and exiting...")
    except Exception as e:
        logger.error(f"❌ Fatal error: {e}", exc_info=True)
    finally:
        tracker.save()
        print_summary(tracker, post_results)
        if driver:
            logger.info("Closing browser...")
            try:
                driver.quit()
            except Exception:
                pass


if __name__ == "__main__":
    main()
