# AGENTS.md

Rules for any coding agent working in this repo. Architecture and stack notes live in `CLAUDE.md`.

## Conventions

### Constants and enums go in `consts` modules

- A constant or enum used by more than one file goes in its owning module's consts file:
  - Backend: `<app>/consts.py`. For example, `billing/consts.py` holds `SubscriptionStatus`, `SUB_PAID_STATUSES` and `OPEN_TO_WORK_DISCOUNT`, and `profiles/consts.py` holds `Status` and `CV_EDIT_COOLDOWN`.
  - Frontend: `frontend/src/features/<feature>/consts.ts`.
- This includes Django `TextChoices` / `IntegerChoices`. `models.py` defines no module-level constants; it imports them from `consts`.
- Callers import from `consts` directly (`from billing.consts import SubscriptionStatus`), not through a re-export from `models`.
- A consts module imports only the stdlib, the framework, third-party packages or types. Never import project models or services into it, so no import cycles can form.
- A constant used only in the file that defines it stays there, like the `CRAWL_ITEM_LIMIT` tuning knob in `assessment/tasks.py`. Move it to `consts` once a second file needs it.

### Project rules

- Use `BaseModel` for new models so PKs stay BSON ObjectIds and audit fields are uniform.
- Each app declares `app_label` explicitly in `Meta` (mirrors existing models).
- Templates go in the project-root `templates/` dir, not per-app.
- New REST endpoints register under `api/v1/urls.py` (top-level `api` package), not at the project root or under `core/`.
- All OpenAI calls go through `core.openai.get_prompt_manager()` — don't instantiate `openai.OpenAI` directly in new code.
- The `verdict` field on Assessment is **Bahasa Indonesia, casual, "kamu"** by design. The assessor prompt also encodes a job-type / remote-option mismatch rule (cap score ~30 for one mismatch, ~15 for both, and say so in the verdict). Preserve both when editing `assessment/services.py`.
- `core.auth.EmailBackend` allows email-based login; preserve that contract when touching auth flows.
- The Celery pipeline gates crawls on **ACTIVE Subscription OR `profile.whitelist`**, not just Preference status — don't loosen this without intent.
- Scrapers must degrade gracefully: log + skip a bad posting, log + `break` on a block, never raise out of `crawl()`. `crawl_health_check` depends on those log records to explain failures.
- Custom template tag lib: `core/templatetags/format_number.py` — load with `{% load format_number %}`.
- `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, DB, Celery/Redis, OpenAI, Mayar, Google OAuth, Discord, SMTP (`EMAIL_*`, `DEFAULT_FROM_EMAIL`), `SITE_URL`, `FRONTEND_URL`, `APIFY_TOKEN`, and CORS/CSRF origins are read from env (see `.env.example` — note it currently omits `APIFY_TOKEN`, which `core/settings.py` does read). `SECRET_KEY` falls back to a hardcoded `django-insecure-` dev value; production boot raises `RuntimeError` if `DEBUG=False` and that fallback is still in use — never rely on that fallback in prod.

### Run `make lint` before you finish

- After every change, run `make lint` (`ruff format .` then `ruff check . --fix`) before you report the work as done.
- Fix each error it reports in the code itself. Don't silence it with `# noqa`, `# type: ignore`, or by adding a rule or path to ruff's `ignore` / `exclude` / `per-file-ignores` in `pyproject.toml`.
- Exception: the existing `# noqa: F401` on the signal imports in `core/apps.py` and `profiles/apps.py`. Those imports run for their side effect (registering signals), and they were there before this rule.
- Re-run `make lint` after your fixes and stop only when it reports no errors.
