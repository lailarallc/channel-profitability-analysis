# Channel Profitability Analysis — Decisions Log

Permanent record of choices that should survive session turnover.
If a decision is reversed, strike it through and add the replacement
below — don't delete.

---

## Format

Each entry:
- **Date** — when decided
- **Decision** — one sentence, imperative voice
- **Why** — the reasoning, including what was tried and rejected
- **Scope** — what this applies to (file, chunk, deliverable, or "global")
- **Do not** — explicit anti-instructions, if any

---

## Architecture & Pipeline

### 2026-05-16 — Astro + React/D3 islands (not React SPA)
- **Why:** Narrative-first content benefits from static HTML with hydrated chart components. Better scroll performance, cleaner MDX authoring, deferred hydration via `client:visible`. Siblings use React SPAs because they're interactive tools, not articles.
- **Scope:** Framework choice for this project's web deliverable
- **Do not:** Switch to a React SPA or Streamlit. If the framework needs to change, it's a full restart.

---

## Data & Schema

### 2026-05-16 — Canonical contribution in dbt mart, narrative layers in local Python
- **Why:** Strict consistency across 4-5 sibling projects requires a single source of truth for "contribution by channel." Narrative-specific intermediate views (revenue before deductions, after deductions, etc.) are presentation logic local to this repo.
- **Scope:** Data pipeline for this project; also affects cinderhaven-data-platform repo (new mart model)
- **Do not:** Compute canonical contribution numbers in a local script. If the number could be cited by another project, it belongs in the platform mart.

### 2026-05-17 — Data export uses generate_json.py with embedded constants
- **Why:** Live DB connection from export scripts is fragile on Windows (password management, flyctl proxy). Extracting data via piped SQL to `flyctl postgres connect`, then embedding in a Python script that generates JSON, is reproducible without DB access.
- **Scope:** Any re-export of channels.json, layers.json, trends.json
- **Do not:** Rely on `scripts/export_data.py` (the old live-connection approach) without first solving the password problem

---

## Visualization

### 2026-05-16 — Interactivity proves claims, not explores data
- **Why:** The piece is a guided narrative for executives. Click-to-pin drill-downs let skeptics verify each claim. Free-form exploration would undermine the narrative authority and balloon scope.
- **Scope:** All interactive elements in the deliverable
- **Do not:** Add filters, parameter sliders, or "explore your own view" features. If a viewer can change the story, the story isn't being told.

---

### 2026-06-20 — Strategic recommendations use full-range data regardless of time filter
- **Why:** Capital-allocation action cards show strategic recommendations (grow retail, restructure disputes, review Costco). These are portfolio-level conclusions that shouldn't shift when a user selects a single quarter. Synthesized time-filtered data also lacks dispute granularity (trends.json combines all post-COGS erosion). Computing from baseLayers/baseChannels ensures stable, complete figures.
- **Scope:** ActionCards component and any future strategic/recommendation sections
- **Do not:** Compute strategic recommendation metrics from time-filtered data. If a new recommendation needs time-varying data, add it as a separate time-aware section, not in the action cards.

### 2026-05-17 — Quarterly trend margin excludes fines and operational overhead
- **Why:** Compliance fines and operational overhead are reported with quarterly lags and would produce misleading quarter-by-quarter trends. The annual contribution margin includes all five layers; the quarterly trend uses a three-layer formula (revenue − COGS − deductions) / revenue. This is disclosed in the trends section footnote.
- **Scope:** Trends section (06-trends.mdx) and trends.json generation
- **Do not:** Add fines or overhead to quarterly margin without solving the reporting-lag problem first.

### 2026-05-22 — Postgres is the SSOT; tools use JSON/SQLite intermediaries
- **Why:** User directive. The Postgres database on Fly.io (cinderhaven-db) is the single source of truth. generate_json.py embeds snapshot constants extracted from Postgres for offline use. Scripts must never modify Postgres.
- **Scope:** All data pipeline scripts (generate_json.py, refresh_data.py)
- **Do not:** Write to or modify the Postgres database. Pull from it only.

---

## Output Formats

### 2026-05-16 — Scrollable web narrative, not PDF or slides
- **Why:** The Economist-style narrative format with interactive drill-downs is the differentiator. PDF/slides are a follow-on phase after the web version is solid. The format itself — progressive disclosure through scroll + click-to-pin — is what makes this portfolio piece unique.
- **Scope:** Primary deliverable format
- **Do not:** Add PDF export to this arc. It's explicitly out of scope in PLAN.md.

---

## Writing & Voice

### 2026-05-16 — Economist style, no marketing voice
- **Why:** The narrative targets executives who are skeptical of consultant jargon. Sober, declarative, data-forward prose builds credibility. Marketing voice ("unlock value," "drive synergy") undermines it. The data leads; the prose follows.
- **Scope:** All MDX narrative sections
- **Do not:** Hedge findings or soften conclusions. If the data says a channel is underperforming, say so directly.

---

## Testing & QA

### 2026-05-22 — Prose-data tests validate pipeline math, not UI rendering
- **Why:** The DTC case mismatch (`"dtc"` vs `"DTC"`) passed all 34 automated tests but produced empty charts on the live site. Pipeline tests confirm numbers are correct; they cannot confirm components render those numbers. Visual verification (browser testing via /qa or preview) is required after any change to channel_type, channel_id, or filter logic.
- **Scope:** Test suite design and QA workflow
- **Do not:** Assume passing prose-data tests means the site renders correctly. Always run /qa or check the live site after data pipeline changes.

---

### 2026-12-05 — Contribution is definition R; labour stays an assumption
- **Decision (owner ruling):** Contribution = revenue − COGS − all deductions (before recoveries) − promo (`fct_promotions`) − DTC shipping, platform fees, refunds, chargebacks − dispute labour. Labour = chargebacks × 1.5 h × $35, shown as its own step with margin before and after. Both tools agree to the cent; the canon (49.01%) is unchanged and bridged in the method note.
- **Why:** The two tools subtracted different costs and gave different margins for the same channel. Recorded hours (12,095 h all channels, earlier pull; ~1.8 h per dispute, synthetic) were not adopted: they are on the data model 2.0 list and switching would move every figure a second time. The note says labour is likely understated.
- **Calls made by Claude, for review:** refresh_data.py carries the DTC rows of DEDUCTIONS and QUARTERLY_DEDUCTIONS forward rather than fetching DTC costs, so a refresh cannot drop them; the all-channel recorded-hours figure comes from the earlier pull because the 2026-06-30 copy holds retailer hours only.
- **Do not:** Do not type a margin figure into page copy; read it from the generated JSON. Do not subtract net-of-recovery deductions without the owner's ruling.

### 2026-12-24 — Trade is never counted twice (Claude, for owner review)

**Decision:** The refresh leaves out billbacks the platform marks as inside the trade allowance.

**Why:** In the rebuilt world a promo billback is one part of its payment's trade allowance (platform U11, ruling 20261223-2316), so adding the two counts trade twice. Today's production still has billbacks on top of the allowance, so today's figures must not move. The code reads the platform's own flag, `int_all_deductions.inside_trade_allowance`, through `to_jsonb`: missing or false, every row counts as before; true, the row is left out. No switch to remember on go-live day.

**Scope:** Deductions by type and by quarter in `scripts/refresh_data.py`. Dispute counts keep every dispute, as the canon does.

---

## Reversed / Superseded

When a decision is overturned:
1. Strike through the original entry above (don't delete)
2. Add a new entry below with the replacement decision
3. Note the link in both directions

This preserves the history of why something is the way it is.

### 2026-12-11 — A failed live read says why before it falls back
- **Decision:** A failed connect or query in generate_json.py prints the exception class and first line to stderr, then falls back to the snapshot as before. (Passing POSTGRES_PASSWORD to psycopg2 was part of this in cac50ea; backed out, see the next entry.)
- **Why:** With every exception swallowed, a refresh silently produced snapshot data (2026-09-23 audit). Raising instead was rejected: the offline fallback is a recorded choice (2026-05-17) and CI has no DB.
- **Scope:** scripts/generate_json.py `_pg_connect`, `fetch_live_channel_data`.
- **Do not:** Do not print the DSN or the password in the fallback message; tests/test_generate_json_fallback.py asserts the password is absent.

### 2026-12-11 — POSTGRES_PASSWORD is not passed to psycopg2 (pending owner)
- **Decision:** generate_json.py's POSTGRES_PASSWORD fallback connects without a password, as before cac50ea; it authenticates only if libpq finds credentials elsewhere (PGPASSWORD, pgpass, trust auth). Backed out in the code-review backfill.
- **Why:** cac50ea made it pass the machine-wide POSTGRES_PASSWORD, which turns on a credential path that could never authenticate before. Enabling a credential path is the owner's call (orchestrator decision, 2026-12-11). prod_guard still runs before any connect.
- **Scope:** scripts/generate_json.py `_pg_connect`; tests/test_generate_json_fallback.py asserts no password kwarg.
- **Needs you:** Allow generate_json to authenticate with POSTGRES_PASSWORD? Backed out pending your call; prod_guard still runs first.

### 2026-12-11 — Safe defaults taken for the owner (/improve batch)
- **Decision:** Left unchanged: the 8 unrendered MDX files and TrendChart/ChannelChart/CalloutCard; the hero sentence; the redesign arc's open gates; Astro 5 (no major upgrade).
- **Why:** Each is a scope, copy or structure call, or needs a build and visual check this batch could not give. Logged under Needs you in HANDOFF.
- **Scope:** This improvement pass only.

### 2026-12-12 — Hero reads CY2025 margin next to CY2025 revenue (NEEDS-YOU #11)
- **Decision:** The hero margin range is the per-channel range of net contribution (definition R, layer 4) over revenue for Q1-Q4 2025, from trends.json via synthesizeFromTrends; the revenue label comes from the same quarters. Sentence says "in 2025".
- **Why:** Owner rec on #11. Kept a per-channel range (not one blended figure) because the sentence argues across ten channels. trends.json is the committed non-production copy; summed over all quarters it reproduces layers.json layer 4, so the field is the same one the 3-year view uses.
- **Scope:** src/pages/index.astro; tests/test_definition_r.py.

### 2026-12-12 — Astro 7 keeps the legacy content config file as a pointer (NEEDS-YOU #26)
- **Decision:** On `claude/astro-7-2026-12-12`, the collection config moved to src/content.config.ts (Astro 7 throws LegacyContentConfigError otherwise). src/content/config.ts is reduced to a comment, not deleted.
- **Why:** The 2026-12-12 brief forbids deleting files. Astro reads src/content.config.ts first and ignores the old path, so the build is unaffected.
- **Needs you:** delete src/content/config.ts after merging the Astro 7 branch. The wrangler chain (5 high advisories) is a separate upgrade.

### 2026-12-20 — svgo's css-what advisories are left open; the build never runs svgo (OPEN-ITEMS #37)
- **Decision:** `npm audit fix` within ranges (wrangler 4.176, esbuild 0.28.2, astro 7.5.2): 11 findings to 5. The 5 left are one chain: astro -> svgo 4.1.0 -> css-what 7 (GHSA-4x64-245j-54h4, GHSA-2xp8-p559-r942, GHSA-9j36-46c5-8qff, moderate).
- **Why:** Astro imports svgo only when an SVG optimizer is set in astro.config.mjs, and none is. svgo 4.1.0 is the latest and requires css-what ^7, so no in-range fix exists; overriding to css-what 8 would put a major version under svgo for no reachable gain. The built dist/ is byte-identical before and after this change.
- **Do not:** enable Astro's SVG optimizer while svgo still pins css-what 7. Re-run `npm audit --omit=dev` when svgo releases a version on css-what 8.

## 2026-12-20 — Dead narrative MDX and three unused chart components deleted

Owner ruling (OPEN-ITEMS #10). Deleted the 8 src/content/narrative/*.mdx files (never rendered), TrendChart, ChannelChart and CalloutCard (used only by those MDX files), src/content.config.ts (it defined only that collection) and the legacy src/content/config.ts pointer. The built dist/ is byte-identical to main's. tests/test_prose_data.py stays: it checks the JSON data against fixed figures and never read the MDX. The @astrojs/mdx integration is now unused but left installed.

## 2026-12-24 — refresh_data.py signs in as this project's own login (owner)

`flyctl postgres connect` with no user named signs in as `postgres`, the administrator. The refresh now reads `DATABASE_URL` from `.env`, this project's own read-only login, on a read-only connection. This replaces the piped-SQL route in the 2026-05-17 entry; the embedded constants stay.

**Do not:** bring back `flyctl postgres connect`, or fall back to any other login when `DATABASE_URL` is missing.
