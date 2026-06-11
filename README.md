# Multi-Portal Job Bot 🚀

Automatically search and apply for jobs across **6 major Indian job portals** simultaneously, plus auto-post on LinkedIn. No API needed — pure Python + Selenium.

---

## Portals Supported

| Portal | Job Search | Auto Apply | Notes |
|--------|-----------|-----------|-------|
| **LinkedIn** | ✅ | ✅ Easy Apply | + Auto posting |
| **Naukri.com** | ✅ | ✅ | India's #1 portal |
| **Indeed India** | ✅ | ✅ Easily Apply | |
| **Foundit** (Monster India) | ✅ | ✅ | |
| **Shine.com** | ✅ | ✅ | |
| **TimesJobs** | ✅ | ✅ | |

---

## Setup (one-time)

### Step 1 — Install Python dependencies

```bash
pip install -r requirements.txt
```

### Step 2 — Add your resume

Place your resume as `resume.pdf` in the same folder as `main.py`.

### Step 3 — Edit `config.yaml`

Fill in ALL your credentials and preferences:

```yaml
profile:
  full_name: "Your Name"
  email: "you@gmail.com"
  phone: "+91-9999999999"
  current_city: "Noida"
  years_of_experience: "5"
  resume_path: "resume.pdf"

portals:
  linkedin:
    enabled: true
    email: "linkedin_email@gmail.com"
    password: "your_password"
  naukri:
    enabled: true
    email: "naukri_email@gmail.com"
    password: "your_password"
  # ... same for indeed, foundit, shine, timesjobs
```

**Important:** You need separate accounts on each portal. Disable portals you don't have accounts on by setting `enabled: false`.

---

## Usage

```bash
# Run everything — all enabled portals + LinkedIn post
python main.py

# Job search only (no posting)
python main.py --jobs-only

# LinkedIn post only (no job search)
python main.py --post-only

# Run a single specific portal
python main.py --portal naukri
python main.py --portal indeed
python main.py --portal linkedin

# List all available portals
python main.py --list-portals

# Use a different config file
python main.py --config my_config.yaml
```

---

## Output Files

After each run, check the `outputs/` folder:

| File | Contents |
|------|----------|
| `outputs/jobs_found.csv` | All jobs found + application status |
| `outputs/bot_log.txt` | Full detailed log of every action |

The CSV tracks which jobs you've already applied to — re-running won't duplicate applications.

### CSV columns:
`portal, title, company, location, experience, salary, posted_date, job_url, applied, apply_status, scraped_at`

---

## Project Structure

```
jobbot/
├── main.py              ← Entry point — run this
├── config.yaml          ← All your settings
├── requirements.txt
├── resume.pdf           ← Add your resume here
├── core/
│   ├── browser.py       ← Stealth Chrome driver
│   ├── models.py        ← Job data model + CSV tracker
│   └── base_portal.py   ← Base class for all portals
├── portals/
│   ├── linkedin.py      ← LinkedIn (jobs + posting)
│   ├── naukri.py        ← Naukri.com
│   ├── indeed.py        ← Indeed India
│   ├── foundit.py       ← Foundit (Monster India)
│   ├── shine.py         ← Shine.com
│   └── timesjobs.py     ← TimesJobs
└── outputs/             ← Created automatically
    ├── jobs_found.csv
    └── bot_log.txt
```

---

## Configuration Reference

### Search settings

```yaml
search:
  keywords:
    - "Azure Administrator"
    - "Cloud Engineer"
  location: "Noida"
  experience_min: 3        # years
  experience_max: 8
  date_posted: "past_week" # any_time | past_month | past_week | past_24h
  max_per_portal: 15       # max applications per portal per run
  blacklisted_companies:
    - "XYZ Corp"           # skip these companies
  blacklisted_keywords:
    - "unpaid"             # skip jobs with these words in title
    - "intern"
```

### LinkedIn posting

```yaml
linkedin_posting:
  enabled: true
  posts:
    - text: |
        Your post text here...
        #Hashtag1 #Hashtag2
    - text: |
        Another post...
```

---

## Tips for Best Results

1. **Disable 2FA** on all portal accounts before running
2. **Start with `headless: false`** so you can see what's happening
3. **Run once per day** — don't spam portals or they'll flag your account
4. **Keep `max_per_portal: 15`** — safe threshold to avoid detection
5. **First run**: do `--check-login` style test by enabling only one portal and running `--portal naukri` etc.
6. If a **CAPTCHA or OTP** appears, the bot will pause and ask you to complete it manually in the browser
7. **Naukri** gives the best results for IT roles in India — make sure your Naukri profile is complete

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `No module named 'undetected_chromedriver'` | `pip install undetected-chromedriver` |
| Chrome doesn't start | Update Chrome to latest version |
| Login fails on a portal | Check credentials in config.yaml; disable 2FA |
| 0 jobs found | Portal changed their UI — try `--portal X` to isolate |
| Bot applies to wrong jobs | Tighten keywords or add to blacklisted_keywords |
| CSV not saving | Make sure `outputs/` folder is writable |

---

## Disclaimer

This tool is for personal use only. Automating job portals may violate their Terms of Service. Use responsibly and at your own risk.
