# KRITIS-Report-Finder

The KRITIS-Report-Finder looks for published reports about security incidents at critical infrastructure (KRITIS).

It works in these steps:

1. It reads news feeds and a fixed list of report pages.
2. It searches Google.
3. It downloads the web pages and PDFs it finds.
4. It checks each one with simple keyword rules. A document counts as relevant when a **sector word and an incident word appear in the same part of the text**.
5. It hands over every new relevant document, together with an index file called `findings.json`.

The tool runs on **Windows**.

## 1. Setup (once)

1. **Python 3.12.** Get it from [python.org](https://www.python.org/downloads/). During installation, tick "Add python.exe to PATH".
2. **Firefox.** The tool controls a visible Firefox window for the Google search and for pages that block automatic downloads. Install it with:
   ```
   winget install --id Mozilla.Firefox -e
   ```
3. **geckodriver.** This program connects Python to Firefox. It is already included as `data\drivers\geckodriver.exe`. If it is missing, download `geckodriver-…-win64.zip` from [github.com/mozilla/geckodriver/releases](https://github.com/mozilla/geckodriver/releases) and put `geckodriver.exe` into `data\drivers\`.
4. **Python libraries.** In the project folder, open PowerShell or the VS Code terminal and run:
   ```
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
5. **Check.** Run `.venv\Scripts\python -m pytest`. It should end with *209 passed, 1 xfailed*. The one *xfailed* test is expected: it documents a known limit of the keyword rule, which cannot tell advice about an attack from a report of an attack. The tests take under a minute and need no internet connection.

## 2. Running

| Command | When to use it | What happens when a page or search is blocked |
|---|---|---|
| `.venv\Scripts\python main.py` | **Attended**: someone is at the computer. | Google CAPTCHAs and blocked pages wait for the person. When you are needed, a **sound** plays and Firefox comes to the front. |
| `.venv\Scripts\python main.py --unattended` | Nobody is at the computer, for example when Windows Task Scheduler starts the run. | A CAPTCHA puts the search query on hold (`pending`). Blocked pages also stay `pending` until the next attended run. |
| `.venv\Scripts\python main.py --help` | You want to see how to use the command. | |

A run that is started without a terminal window counts as unattended automatically. For example, a scheduled task set to run while nobody is logged on has no terminal window. A scheduled task that runs while you are logged on opens a console window and counts as attended. So always give scheduled tasks the `--unattended` option.

**While it runs,** the terminal shows each stage with its position and a running count, for example `[4/8] 3 download … 153 / 317 links (48 %)`. It also shows when it is waiting for links that Google is holding back. At the end, it prints a summary with counts and the time per stage. The full log is in `data\logs\`.

**When the tool needs you (attended runs only):**
- *Google shows a CAPTCHA:* solve it in Firefox. The search then continues by itself.
- *A page is blocked (stage 4):* get past the block in Firefox, for example by accepting cookies or solving the check. Then press one of these keys in the terminal:
  - `Enter`: the page is visible now. The tool checks it and saves it.
  - `s`: skip it. The tool tries again in the next attended run.
  - `x`: never try this page again, for example because of a paywall or a login.

  You never decide here whether a page is relevant. The keyword rules decide that.

**Scheduling (optional):**
1. Open Windows Task Scheduler and choose *Create Basic Task*.
2. For the action, choose *Start a program* and enter:
   - Program: `C:\…\kritis-report-finder-D\.venv\Scripts\python.exe`
   - Arguments: `main.py --unattended`
   - Start in: `C:\…\kritis-report-finder-D`

**Exit codes:**

| Code | Meaning |
|---|---|
| `0` | The run finished. Problems with single links still give `0`. |
| `1` | Configuration error. Nothing was started. |
| `2` | The run was stopped by an error. See the log. |

## 3. Results

Every run writes a folder called `exports\run_<date>_<time>\`. It does this even when nothing new was found.

```text
exports\run_2026-12-05_101500\
  findings.json            the index
  files\001_abw.gov.pl.pdf original files of the new relevant documents
  files\002_heise.de.html  web page as downloaded
  files\002_heise.de.txt   its cleaned article text with a short header
```

`findings.json` has three parts:
- `run`: the start and end time, whether the run was attended or unattended, and the counts.
- `findings`: one entry per **new** relevant document. Each entry contains:
  - title, URL and language
  - where the document was found (`found_via`)
  - the publication date and where that date came from
  - the date the tool found the document
  - the sectors
  - for each matching passage: the pages (for PDFs), the sector words, the incident words and the context words

  The paths are relative, so you can zip the run folder and hand it over.
- `not_retrieved`: links that could not be downloaded, with the feed summary or the Google snippet. These links are either still pending or failed in this run, for example because of `robots`, `consent` or `paywall`.

Each document is reported only once. A second run on unchanged sources reports nothing new.

## 4. Changing what the tool looks for (no code changes)

There are four configuration files in `config\`. They are plain YAML files:
- Indent with spaces, never with tabs.
- If a file has a typo, the run stops with a clear message before anything is downloaded.

### sources.yaml: feeds and fixed pages

Each source is one block:

```yaml
  - id: my_feed              # unique name
    name: My feed            # for people, not used by the program
    type: feed               # feed, pdf or html
    url: https://…
    language: de             # de or en
    group: specialist media  # optional, for people
    note: …                  # optional, for people
```

To switch a source off, delete its block or put `#` in front of each of its lines.

### queries.yaml: Google searches

The searches are listed separately for each language (`de`, `en`). Each language has three parts:
- `combinations:` a sector phrase with a list of incident words. The tool runs one search for each pair, for example `Wasserwerk Cyberangriff`. Only incident words that fit the sector are paired.
- `reports:` these searches get ` filetype:pdf` added, to find annual reports, threat reports and incident reports.
- `extra:` your own searches. They are searched exactly as written, so Google's operators work: `"exact phrase"`, `(a OR b)`, `-word`, `site:bsi.bund.de`, `intitle:word`. If a search starts with `"` or contains `": `, put it in single quotes. This is a YAML rule.

These lists are used when `search.mode` in `settings.yaml` is `curated` (the default) or `both`.

### keywords.yaml: the relevance check

A unit of text is relevant when it contains at least one **sector** word and at least one **incident** word. A unit is either a web article or three neighbouring PDF pages (N-1, N, N+1).
- `sectors:` the 12 KRITIS sectors, plus `general` for critical infrastructure that does not name a sector.
- `incidents:` the incident classes `cyber`, `physical`, `outage`, `exploitation` and `actor`. A named attacker group in `actor` counts like an incident word.
- The `context` groups (`technical`, `actor_types`, `methods`, `motives`) are only shown as evidence in `findings.json`. They never decide whether a document is relevant.

Each sector and each incident class has a `de:` list and an `en:` list. Write each word in its basic form (singular, no inflections). The tool matches the variants automatically:
- Upper and lower case do not matter. Hyphens count as spaces, so "cyber-attack" matches "cyber attack".
- **German:** words are reduced to their stem, so "Krankenhäuser" matches "Krankenhaus". A single word of 7 or more letters also matches longer words that start with it, so "Wasserwerk" matches "Wasserwerksbetreiber".
- **English:** only whole words match, so "TI" never matches inside "continuity". Each word may end in -s, -es or -ies, so "hospital" matches "hospitals".
- Words in a multi-word term must appear next to each other and in the given order. If a term can be written in other word orders, list each one, for example "abgeflossene Daten" and "Daten abgeflossen". Also list real spelling variants, for example "cyberattack" and "cyber attack".

After you change `keywords.yaml`, the next run checks again the documents that were checked with the old lists. Documents that are newly relevant are reported in that run.

### settings.yaml: how a run behaves

Every setting has a built-in default. Delete a line to use the default. A misspelled or unknown setting stops the run with an error.

| Setting | Default | Meaning |
|---|---|---|
| `run.languages` | `[de, en]` | `[de, en]`, `[de]` or `[en]`: only sources and searches in these languages are used. |
| `network.timeout_seconds` | `30` | How long to wait for a slow website before giving up. |
| `network.retries` | `2` | Extra tries after timeouts and server errors (5xx). |
| `network.pause_per_host_seconds` | `2` | Pause between two requests to the same website. |
| `network.max_file_size_mb` | `100` | Larger files are not downloaded. They are marked `failed: too_large`. |
| `network.parallel_downloads` | `5` | Number of websites downloaded at the same time. Each website still keeps its own pause. |
| `search.mode` | `curated` | `curated`: the lists in `queries.yaml`. `generated`: every sector word combined with every incident word from `keywords.yaml`. `both`: both kinds. |
| `search.result_pages_per_query` | `10` | Number of Google result pages read for each search, about 10 links per page. The maximum is 30. |
| `search.max_queries_per_run` | empty | Empty means all searches. With a number, each run does that many searches and the next run continues with the following ones. The list is mixed evenly, so even a small number covers all sectors. |
| `search.pause_between_queries_seconds` | `5` | Pause between two Google searches. |
| `search.pause_between_pages_seconds` | `3` | Pause between two Google result pages. |
| `date_filter.published_from` | empty | Earliest publication date to keep, as `YYYY-MM-DD`. Empty means no lower limit. This filter is also passed to Google. |
| `date_filter.published_until` | empty | Latest publication date to keep, as `YYYY-MM-DD`. Empty means up to today. If both dates are empty, documents are not checked by date. Documents without a publication date are always kept. |
| `paths.*` | `data/…`, `exports/` | Where the database, exports, logs, temporary files and the Firefox profile are stored. The paths are relative to the project folder. |

**Ready-made settings for typical uses.** To use one, copy its values into `settings.yaml`. The times are estimates from measured runs: about 4 seconds per Google page, 5 seconds between searches, and 2 documents downloaded per second. The curated list has 397 searches. Attended runs take longer when someone has to solve a CAPTCHA or check blocked pages.

| Use | Settings | Time |
|---|---|---|
| **Quick update**, e.g. for a newsletter: everything recent, only the top results | `search.mode: curated`, `result_pages_per_query: 1`, `max_queries_per_run:` (empty), `date_filter.published_from:` today minus 14 days | about 1.5 h for both languages; about 45 min with only one language |
| **Regular run**, e.g. once a week: a quarter of the list, deeper results | `search.mode: curated`, `result_pages_per_query: 3`, `max_queries_per_run: 100` | about 1 h per run; after 4 runs, every search has been done once |
| **Deep search**, for the big picture: all searches, all pages | `search.mode: curated`, `result_pages_per_query: 10`, `max_queries_per_run:` (empty), both dates empty | about 8–12 h attended in one go. It is better to split it with `max_queries_per_run: 50`: about 1.5 h per run, 8 runs for the whole list |
| **Exploring new combinations**: every sector word with every incident word | `search.mode: generated`, `result_pages_per_query: 1`, `max_queries_per_run: 200` | about 1 h per run, unattended, e.g. every night with Task Scheduler. The generated list has about 477,000 searches, so it is never finished. Each run searches 200 more, spread over all sectors. |

### Small test runs

You can try the tool on a small scale without touching your configuration:

| Command | Duration | Working folder |
|---|---|---|
| `.venv\Scripts\python tests\manual\short_run.py` | about 6 minutes | `data\short-run\` |
| `.venv\Scripts\python tests\manual\short_run.py medium` | about 20 minutes | `data\medium-run\` |

Add `--unattended` to either command for an unattended test run.

## 5. Troubleshooting

| Problem | Cause and fix |
|---|---|
| `geckodriver not found` | `geckodriver.exe` is missing from `data\drivers\`. See setup step 3. |
| Firefox does not start, with the message "An Application Control policy blocked this file" | Windows Smart App Control is blocking Selenium's own helper program, which is not signed. Use the signed geckodriver in `data\drivers\` (setup step 3). Launchers such as `pytest.exe` in `.venv\Scripts\` are blocked too, so always use `.venv\Scripts\python -m …`. |
| Many searches are `pending` after unattended runs | Google showed CAPTCHAs. Do one attended run: pending searches are done first. Reading fewer pages per search, or setting `max_queries_per_run`, reduces CAPTCHAs. |
| Log warning "Google shows results but no links were read" | Google has changed the format of its result page. The link extraction (`result_links` in `kritis_finder\stage1b_search.py`) needs adjusting. Saved result pages for the tests are in `tests\fixtures\search_pages\`. |
| Many links `failed: robots` | The website's robots.txt excludes automated tools (e.g. The Register, Zeit). The tool respects this on purpose. These links are listed under `not_retrieved`. |
| The same consent page appears in every run | Accept it once in an attended run. Firefox keeps its own profile in `data\browser_profile\`, so later pages of that site are saved without asking. |
| The run stopped (exit code 2) | See the newest log in `data\logs\`. When you start the tool again, it continues where it stopped. |
| You want to start from scratch | Delete `data\findings.db`. This also deletes the record of what was already reported. |

## 6. Project layout

```text
main.py                start of the program: --unattended, --help, exit codes
requirements.txt       the Python libraries
config\                the four YAML files
kritis_finder\         one module per pipeline stage (stage0_config.py … stage8_summary.py),
                       db.py (SQLite database), browser.py (Firefox), models.py, pipeline.py
tests\                 automatic tests (pytest), with their example files in tests\fixtures\
tests\manual\          short_run.py for small live runs
data\                  geckodriver; the database, logs and Firefox profile are created here
exports\               the run folders (created by the first run)
```
