# arXiv Triage (Project 1)

A domain engine plus NiceGUI dashboard for searching arXiv, selecting papers and downloading their PDFs into one folder per search. It is built from the stakeholder interview; see `docs/Interview_Summary.pdf`.

**System Analysis Practice 1 · Made by Group 4:** Nickholas, Sandrine, Jeffry Tan, Calvin, Surya Kumara.

## Quick start

Requires **Python 3.11 or newer** (NiceGUI 4 and `arxiv` need it). Check with `python3 --version`.
macOS ships Python 3.9, so install a newer one from https://www.python.org/downloads/ or with `brew install python@3.12`, then use `python3.12` in place of `python3` below.

**macOS / Linux**
```bash
cd arxiv-digest
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q        # 25 unit tests, no internet needed
.venv/bin/python app.py              # open http://localhost:8080
```

**Windows (PowerShell)**
```powershell
cd arxiv-digest
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m pytest -q
.venv\Scripts\python app.py
```

> **arXiv API blocked (HTTP 403)?** Some networks (e.g. office or campus networks, VPNs) are blocked by arXiv's API
> server `export.arxiv.org`, while `arxiv.org` itself still works. When that happens the app automatically switches
> the **Data source** to **Offline catalog** (27 real arXiv papers whose real PDFs still download). To use live search,
> try another network (e.g. a phone hotspot). You can check quickly by opening
> https://export.arxiv.org/api/query?search_query=ti:transformer&max_results=1 in a browser: XML means it works, "403" means blocked.

## Share it with friends (deploy)

The app needs a running Python server with WebSockets, so static hosts (Vercel, Netlify, GitHub Pages) will **not** work.
When hosted, the switch **"Also save PDFs to my computer"** is on by default: each visitor gets the PDF (or a ZIP of
several) in their own browser. The server copy is temporary.

### Option A: quick demo from your laptop (NiceGUI On Air)
```bash
ON_AIR=1 .venv/bin/python app.py
```
The terminal prints a public `https://on-air.nicegui.io/...` link. It works only while your laptop and the app are running,
and it uses your network (so the arXiv API may still be blocked there).

### Option B: Render (free, always available; recommended)
1. Put this folder in a GitHub repository (the folder itself is the repo root).
2. On https://render.com choose **New → Blueprint** and pick the repo. `render.yaml` sets everything up.
   Without a blueprint: **New → Web Service**, build `pip install -r requirements.txt`, start `python app.py`.
3. Share the `https://arxiv-triage-xxxx.onrender.com` link. The free plan sleeps after 15 minutes idle, so the first visit takes about 30 s.

### Option C: Hugging Face Spaces (free, Docker)
1. Create a Space with **SDK: Docker**.
2. Upload these files, and put this block at the very top of the Space's `README.md`:
   ```yaml
   ---
   title: arXiv Triage
   emoji: 📚
   sdk: docker
   app_port: 7860
   ---
   ```
3. The Space builds from the `Dockerfile` and gets a `https://huggingface.co/spaces/<user>/<name>` link.

### Environment variables
| Variable | Default | Meaning |
|---|---|---|
| `PORT` | 8080 | Set by the host. When present, the app listens on `0.0.0.0` with auto-reload off. |
| `BROWSER_DOWNLOADS` | `1` when hosted, `0` locally | Also send PDFs to the visitor's browser after downloading. |
| `DOWNLOAD_DIR` | `./downloads` | Where the server stores PDFs. |
| `ON_AIR` | unset | `1` = public link via on-air.nicegui.io. |

Test the arXiv API from the server after deploying. Cloud IPs may or may not be blocked; if they are, the app falls back to the Offline catalog automatically.

## Features
| Page | What it does |
|---|---|
| **Search** | Search by keywords, arXiv categories and/or title (exact or partial). Results come in batches (default 20, max 30); use **Load next** to resume. Tick papers, then **Download selected**. |
| **Import references** | Paste a paper's *References* section. Each reference is matched on arXiv by ID or title, and the found papers are auto-selected for download into `downloads/references/`. |
| **Library** | Status board (Discovered → Triaged → Downloaded → Annotated → Archived), **Save all as ZIP**, and BibTeX export of verified papers. |
| **Sidebar** | Navigation, overview counters, data source, batch size, relevance threshold, dark mode. |

PDFs are saved to `downloads/<search-name>/<arxiv-id> - <title>.pdf`.

## Architecture
```
app.py            NiceGUI UI: only calls DigestEngine
domain.py         Domain engine: entities, state machine, guards, invariants (no I/O)
arxiv_client.py   Adapter: live arXiv API        ┐ both implement the
sample_data.py    Adapter: offline catalog       ┘ PaperSource port
downloader.py     Adapter: saves PDFs to disk (Downloader port)
Dockerfile        Container for Hugging Face / Render / Railway / Fly.io
render.yaml       Render blueprint
test_domain.py    Unit tests with fake adapters
```

**Domain classes:** `SearchQuery`, `ArxivPaper`, `RelevanceScorer`, `ReadingQueueItem`, `SearchSession`, `ReferenceImport`, `BibtexExporter`, `DigestEngine` (facade).

## Business rules enforced in `domain.py`
- A search needs at least one keyword, category or title (`EmptyQueryError`).
- **Hard batch limit:** at most 30 papers per batch, and no more than one batch downloaded at a time (`BatchLimitExceededError`).
- Status flow: `DISCOVERED ⇄ TRIAGED → DOWNLOADED → ANNOTATED → ARCHIVED`. A paper can be archived from any status, and `ARCHIVED` is final (`InvalidTransitionError`).
- A paper must be selected (TRIAGED) before it can be downloaded, and a paper is never downloaded twice (`DuplicateDownloadError`).
- Relevance = matched query words ÷ query words, in the title and abstract. Papers scoring below the threshold are auto-archived.
- All versions of a paper are shown. Only the exact same arXiv ID is de-duplicated within one session.
- BibTeX can only be exported after the metadata is verified (`MetadataNotVerifiedError`).
- Topics are not stored: each search is a one-off session.
