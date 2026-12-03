"""NiceGUI interface. The UI only calls the domain engine; every rule lives in domain.py."""
from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

from nicegui import run, ui

from arxiv_client import ArxivApiSource
from domain import (DEFAULT_BATCH_SIZE, MAX_BATCH_SIZE, DigestEngine, DomainError,
                    ReadingQueueItem, ReferenceImport, SearchQuery, SearchSession, Status)
from downloader import FileDownloader
from sample_data import SAMPLE_REFERENCES, OfflineSource

DOWNLOAD_ROOT = Path(os.environ.get("DOWNLOAD_DIR", Path(__file__).parent / "downloads"))
IS_CLOUD = "PORT" in os.environ          # Render, Hugging Face, Railway, Docker... set PORT
# When hosted, PDFs live on the server, so also send them to the visitor's browser by default.
BROWSER_DOWNLOADS = os.environ.get("BROWSER_DOWNLOADS", "1" if IS_CLOUD else "0") == "1"
AUTHORS = ["Nickholas", "Sandrine", "Jeffry Tan", "Calvin", "Surya Kumara"]   # Group 4
COURSE = "System Analysis Practice 1"
SOURCES = {"arXiv API": ArxivApiSource, "Offline catalog": OfflineSource}
CATEGORIES = ["cs.AI", "cs.LG", "cs.CL", "cs.CV", "cs.RO", "cs.CR", "cs.DC", "cs.SE", "eess.SP",
              "eess.SY", "stat.ML", "math.OC", "math.ST", "physics.comp-ph", "quant-ph", "q-bio.QM",
              "astro-ph", "gr-qc", "hep-ex", "econ.EM"]
SORTS = {"relevance": "Relevance", "title": "Title (A–Z)", "newest": "Newest", "status": "Status"}
STATUS_STYLE = {
    Status.DISCOVERED: ("grey-6", "travel_explore"),
    Status.TRIAGED: ("indigo-5", "check_circle"),
    Status.DOWNLOADED: ("teal-5", "download_done"),
    Status.ANNOTATED: ("amber-7", "edit_note"),
    Status.ARCHIVED: ("brown-5", "inventory_2"),
}

CSS = """
<style>
  body.body--dark  { background: radial-gradient(1100px 520px at 5% -10%, rgba(99,102,241,.28), transparent),
                                   radial-gradient(900px 480px at 105% 0%, rgba(236,72,153,.18), transparent), #0b1020; }
  body.body--light { background: radial-gradient(1100px 520px at 5% -10%, rgba(99,102,241,.14), transparent),
                                   radial-gradient(900px 480px at 105% 0%, rgba(236,72,153,.10), transparent), #f5f7fb; }
  .glass { border-radius: 18px !important; backdrop-filter: blur(12px); box-shadow: none !important; }
  .body--dark  .glass { background: rgba(255,255,255,.045) !important; border: 1px solid rgba(255,255,255,.08); }
  .body--light .glass { background: rgba(255,255,255,.85) !important; border: 1px solid rgba(15,23,42,.08); }
  .paper-card { transition: transform .15s ease, border-color .15s ease; }
  .paper-card:hover { transform: translateY(-2px); border-color: rgba(129,140,248,.65) !important; }
  .paper-card.selected { border-color: rgba(99,102,241,.9) !important; }
  .gradient-text { background: linear-gradient(90deg,#818cf8,#f472b6); -webkit-background-clip: text;
                   background-clip: text; color: transparent; }
  .muted { opacity: .65; }
  .q-tab-panels { background: transparent !important; }
  .q-drawer { background: transparent !important; }
  .q-header { backdrop-filter: blur(10px); }
  .marquee { flex: 1; min-width: 0; overflow: hidden; border-radius: 999px; padding: 6px 0;
             mask-image: linear-gradient(90deg, transparent, #000 8%, #000 92%, transparent); }
  .body--dark  .marquee { background: rgba(255,255,255,.05); border: 1px solid rgba(255,255,255,.08); }
  .body--light .marquee { background: rgba(255,255,255,.8);  border: 1px solid rgba(15,23,42,.08); }
  .marquee-track { display: flex; width: max-content; animation: marquee 22s linear infinite; }
  .marquee:hover .marquee-track { animation-play-state: paused; }
  .marquee-item { white-space: nowrap; padding: 0 2rem; font-size: .85rem; font-weight: 700; }
  @keyframes marquee { from { transform: translateX(0); } to { transform: translateX(-50%); } }
  @media (prefers-reduced-motion: reduce) { .marquee-track { animation: none; } }
</style>
"""


@ui.page("/")
def main_page() -> None:
    ui.add_head_html(CSS)
    ui.colors(primary="#6366f1", secondary="#ec4899", accent="#22d3ee", positive="#14b8a6")
    dark = ui.dark_mode(True)

    engine = DigestEngine(ArxivApiSource(), FileDownloader(DOWNLOAD_ROOT))
    state: dict = {"search": None, "job": None, "sort": "relevance", "board": "search", "page": "search"}

    # ------------------------------------------------------------------ helpers
    def is_network_error(e: Exception) -> bool:
        msg = str(e).lower()
        return any(k in msg for k in ("403", "http", "timed out", "urlopen", "connection", "name resolution"))

    def notify_error(e: Exception) -> None:
        msg = str(e)
        if is_network_error(e):
            msg = ("arXiv API is not reachable from this network (arXiv answered HTTP 403). "
                   "Use the 'Offline catalog' data source in the sidebar, or try another network.")
        ui.notify(msg, type="negative", multi_line=True, timeout=7000)

    async def call_source(fn, *args):
        """Run a call that talks to the paper source. If the live arXiv API is blocked,
        switch to the offline catalog once and retry, so the user is never stuck."""
        try:
            return await run.io_bound(fn, *args)
        except DomainError:
            raise
        except Exception as e:
            if not (isinstance(engine.source, ArxivApiSource) and is_network_error(e)):
                raise
            source_toggle.set_value("Offline catalog")   # also swaps engine.source
            ui.notify("arXiv API is blocked on this network (HTTP 403), so the app switched to the "
                      "Offline catalog. Switch back in the sidebar when you are on another network.",
                      type="warning", multi_line=True, timeout=9000)
            return await run.io_bound(fn, *args)

    def attempt(action, success: str | None = None) -> bool:
        try:
            action()
        except DomainError as e:
            ui.notify(str(e), type="negative")
            return False
        if success:
            ui.notify(success, type="positive")
        refresh_all()
        return True

    def refresh_all() -> None:
        results.refresh()
        references.refresh()
        library.refresh()
        stats.refresh()

    def switch_source(e) -> None:
        engine.source = SOURCES[e.value]()

    def send_to_browser(items: list[ReadingQueueItem], zip_name: str) -> None:
        """Deliver downloaded PDFs to the visitor's computer (one PDF, or a ZIP of several)."""
        files = [Path(i.file_path) for i in items if i.file_path and Path(i.file_path).exists()]
        if not files:
            ui.notify("No downloaded PDFs to save yet.", type="warning")
            return
        if len(files) == 1:
            ui.download.file(files[0], files[0].name)
            return
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as zf:
            for f in files:
                zf.write(f, f.name)
        ui.download.content(buffer.getvalue(), f"{zip_name}.zip", "application/zip")

    # ------------------------------------------------------------------ actions
    async def do_search() -> None:
        try:
            query = SearchQuery(tuple(keywords.value or ()), tuple(categories.value or ()),
                                title_input.value or "", bool(exact.value))
        except DomainError as e:
            ui.notify(str(e), type="warning")
            return
        search_btn.props("loading")
        try:
            state["search"] = await call_source(engine.start_search, query,
                                                 int(batch.value), float(threshold.value))
            state["board"] = "search"
        except DomainError as e:
            ui.notify(str(e), type="negative")
        except Exception as e:
            notify_error(e)
        finally:
            search_btn.props(remove="loading")
        refresh_all()

    async def load_more(session: SearchSession) -> None:
        try:
            added = await call_source(engine.load_next_batch, session)
            ui.notify(f"{added} more papers loaded")
        except DomainError as e:
            ui.notify(str(e), type="warning")
        except Exception as e:
            notify_error(e)
        refresh_all()

    async def download(session: SearchSession) -> None:
        n = len(session.selected())
        dialog_note = ui.notification(f"Downloading {n} PDF(s)…", spinner=True, timeout=None)
        try:
            report = await run.io_bound(engine.download_selected, session)
        except DomainError as e:
            dialog_note.dismiss()
            ui.notify(str(e), type="negative")
            return
        dialog_note.dismiss()
        kind = "positive" if not report.failed else "warning"
        ui.notify(f"{report.summary()} → downloads/{session.folder_name}/", type=kind, multi_line=True)
        for item, reason in report.failed:
            ui.notify(f"Failed: {item.paper.title[:60]}… ({reason})", type="negative")
        if save_switch.value:
            send_to_browser(report.downloaded + [i for i, _ in report.skipped], session.folder_name)
        refresh_all()

    def toggle_select(item: ReadingQueueItem, value: bool) -> None:
        attempt(item.triage if value else item.untriage)

    def select_all(session: SearchSession) -> None:
        free = session.batch_size - len(session.selected())
        for item in session.visible(state["sort"]):
            if free <= 0:
                break
            if item.status == Status.DISCOVERED:
                item.triage()
                free -= 1
        refresh_all()

    def open_note(item: ReadingQueueItem) -> None:
        note_dialog.item = item
        note_text.value = item.notes
        note_dialog.open()

    def save_note() -> None:
        if attempt(lambda: note_dialog.item.annotate(note_text.value or ""), "Note saved"):
            note_dialog.close()

    def show_bibtex(items: list[ReadingQueueItem]) -> None:
        try:
            text = engine.export_bibtex(items)
        except DomainError as e:
            ui.notify(str(e), type="negative")
            return
        bibtex_code.set_content(text)
        bibtex_dialog.open()

    async def import_refs() -> None:
        import_btn.props("loading")
        try:
            state["job"] = await call_source(engine.start_reference_import, ref_text.value or "",
                                              int(batch.value))
            state["board"] = "references"
        except DomainError as e:
            ui.notify(str(e), type="warning")
        except Exception as e:
            notify_error(e)
        finally:
            import_btn.props(remove="loading")
        refresh_all()

    async def resolve_more(job: ReferenceImport) -> None:
        try:
            await call_source(engine.resolve_next_batch, job)
        except DomainError as e:
            ui.notify(str(e), type="warning")
        except Exception as e:
            notify_error(e)
        refresh_all()

    # ------------------------------------------------------------------ dialogs
    with ui.dialog() as note_dialog, ui.card().classes("glass w-[28rem]"):
        ui.label("Reading notes").classes("text-lg font-bold")
        note_text = ui.textarea(placeholder="What is the key idea of this paper?").classes("w-full")
        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=note_dialog.close).props("flat")
            ui.button("Save", icon="save", on_click=save_note)

    with ui.dialog() as bibtex_dialog, ui.card().classes("glass w-[44rem] max-w-full"):
        ui.label("BibTeX").classes("text-lg font-bold")
        bibtex_code = ui.code("", language="bibtex").classes("w-full")

    # ------------------------------------------------------------------ sidebar + top bar
    pages = {"search": ("Search", "search"), "refs": ("Import references", "playlist_add"),
             "library": ("Library", "dashboard")}

    def go(page: str) -> None:
        state["page"] = page
        panels.set_value(page)
        page_title.set_text(pages[page][0])
        nav.refresh()

    with ui.left_drawer(value=None, fixed=True).props("width=290 breakpoint=900").classes("p-3") as drawer:
        with ui.column().classes("glass w-full h-full p-4 gap-4 no-wrap"):
            with ui.row().classes("items-center gap-3 no-wrap"):
                ui.icon("auto_stories", size="2.2rem").classes("text-indigo-400")
                with ui.column().classes("gap-0"):
                    ui.label("arXiv Triage").classes("text-xl font-extrabold gradient-text")
                    ui.label("Search · Select · Download").classes("text-xs muted")

            @ui.refreshable
            def nav() -> None:
                with ui.column().classes("w-full gap-1"):
                    ui.label("MENU").classes("text-[10px] tracking-widest muted")
                    for key, (label, icon) in pages.items():
                        active = state["page"] == key
                        ui.button(label, icon=icon, on_click=lambda k=key: go(k)).props(
                            "flat no-caps align=left").classes(
                            "w-full rounded-xl " + ("bg-indigo-500/20 text-indigo-300 font-bold" if active else ""))

            nav()

            @ui.refreshable
            def stats() -> None:
                sessions = [s for s in (state["search"], state["job"] and state["job"].session) if s]
                items = [i for s in sessions for i in s.items]
                count = lambda *st: sum(1 for i in items if i.status in st)
                tiles = [("Found", len(items), "travel_explore", "text-indigo-300"),
                         ("Selected", count(Status.TRIAGED), "check_circle", "text-pink-300"),
                         ("Downloaded", count(Status.DOWNLOADED, Status.ANNOTATED), "download_done", "text-teal-300"),
                         ("Archived", count(Status.ARCHIVED), "inventory_2", "text-amber-300")]
                ui.label("OVERVIEW").classes("text-[10px] tracking-widest muted")
                with ui.grid(columns=2).classes("w-full gap-2"):
                    for label, value, icon, color in tiles:
                        with ui.column().classes("glass p-3 gap-0"):
                            with ui.row().classes("items-center gap-1"):
                                ui.icon(icon, size="1rem").classes(color)
                                ui.label(label).classes("text-[11px] muted")
                            ui.label(str(value)).classes("text-2xl font-extrabold")

            stats()

            ui.label("SETTINGS").classes("text-[10px] tracking-widest muted")
            with ui.column().classes("w-full gap-1"):
                ui.label("Data source").classes("text-xs muted")
                source_toggle = ui.toggle(list(SOURCES), value="arXiv API", on_change=switch_source).props(
                    "rounded unelevated dense no-caps spread").classes("w-full")
            with ui.column().classes("w-full gap-0"):
                ui.label("Papers per batch (hard limit)").classes("text-xs muted")
                batch = ui.slider(min=5, max=MAX_BATCH_SIZE, step=5, value=DEFAULT_BATCH_SIZE).props(
                    "label color=secondary markers")
            with ui.column().classes("w-full gap-0"):
                ui.label("Relevance threshold (auto-archive below)").classes("text-xs muted")
                threshold = ui.slider(min=0, max=1, step=0.05, value=0).props("label color=accent")
            ui.space()
            save_switch = ui.switch("Also save PDFs to my computer", value=BROWSER_DOWNLOADS) \
                .tooltip("After downloading, your browser receives the PDF (or a ZIP of several)")
            ui.switch("Dark mode", value=True).bind_value(dark, "value")
            if not IS_CLOUD:
                ui.label(f"Server folder: {DOWNLOAD_ROOT}").classes("text-[10px] muted break-all")
            with ui.column().classes("glass w-full p-3 gap-1"):
                with ui.row().classes("items-center gap-1"):
                    ui.icon("groups", size="1rem").classes("text-indigo-300")
                    ui.label("MADE BY GROUP 4").classes("text-[10px] tracking-widest muted")
                ui.label(", ".join(AUTHORS)).classes("text-xs")
                ui.label(COURSE).classes("text-[10px] muted")

    with ui.header().classes("bg-transparent items-center px-6 pt-4 pb-2 gap-2"):
        ui.button(icon="menu", on_click=lambda: drawer.run_method("toggle")).props("flat round").classes("text-inherit")
        page_title = ui.label("Search").classes("text-2xl font-extrabold")
        credit = f"arXiv Triage  ·  {COURSE}  ·  Made by Group 4: {' · '.join(AUTHORS)}"
        with ui.element("div").classes("marquee ml-4"):
            with ui.element("div").classes("marquee-track"):
                for _ in range(4):   # two identical halves -> seamless loop at -50%
                    ui.label(credit).classes("marquee-item gradient-text")

    # ------------------------------------------------------------------ paper card
    def paper_card(item: ReadingQueueItem, session: SearchSession) -> None:
        p = item.paper
        color, icon = STATUS_STYLE[item.status]
        selectable = item.status in (Status.DISCOVERED, Status.TRIAGED)
        with ui.card().classes("glass paper-card w-full p-4" + (" selected" if item.is_selected else "")):
            with ui.row().classes("w-full items-start gap-3 sm:flex-nowrap"):
                ui.checkbox(value=item.is_selected,
                            on_change=lambda e, i=item: toggle_select(i, e.value)).props(
                    "" if selectable else "disable").tooltip("Select for download")
                with ui.circular_progress(value=item.score, min=0, max=1, show_value=False,
                                          size="44px", color="secondary").props("thickness=0.18 track-color=grey-8"):
                    ui.label(f"{round(item.score * 100)}").classes("text-xs font-bold")
                with ui.column().classes("flex-1 gap-1 min-w-[12rem]"):
                    ui.link(p.title, p.abs_url, new_tab=True).classes(
                        "text-base font-semibold no-underline text-inherit hover:text-indigo-400")
                    meta = ", ".join(p.authors[:3]) + (" et al." if len(p.authors) > 3 else "")
                    if p.published:
                        meta += f" · {p.published:%d %b %Y}"
                    ui.label(f"{meta} · arXiv:{p.arxiv_id}").classes("text-xs muted")
                    with ui.row().classes("gap-1 items-center"):
                        ui.chip(item.status.value, icon=icon, color=color, text_color="white").props("dense square")
                        if item.total_words:
                            ui.chip(f"{item.matched_words}/{item.total_words} words", color="transparent").props(
                                "dense outline")
                        for c in p.categories[:3]:
                            ui.chip(c, color="transparent").props("dense outline")
                        if p.metadata_verified:
                            ui.chip("metadata ✓", color="positive", text_color="white").props("dense square")
                    if item.notes:
                        ui.label(f"📝 {item.notes}").classes("text-sm")
                    if item.file_path:
                        ui.label(f"💾 downloads/{session.folder_name}/{Path(item.file_path).name}").classes("text-xs muted break-all")
                with ui.row().classes("gap-0 no-wrap max-sm:w-full max-sm:justify-end"):
                    if item.file_path:
                        ui.button(icon="save_alt", on_click=lambda i=item: send_to_browser([i], i.paper.base_id)) \
                            .props("flat round dense color=positive").tooltip("Save PDF to my computer")
                    ui.button(icon="picture_as_pdf", on_click=lambda u=p.pdf_url: ui.navigate.to(u, new_tab=True)) \
                        .props("flat round dense").tooltip("Open PDF in browser")
                    ui.button(icon="fact_check", on_click=lambda x=p: attempt(x.verify_metadata, "Metadata verified")) \
                        .props("flat round dense").tooltip("Verify metadata")
                    ui.button(icon="format_quote", on_click=lambda i=item: show_bibtex([i])) \
                        .props("flat round dense").tooltip("BibTeX")
                    ui.button(icon="edit_note", on_click=lambda i=item: open_note(i)) \
                        .props("flat round dense").tooltip("Annotate")
                    ui.button(icon="inventory_2", on_click=lambda i=item: attempt(i.archive, "Archived")) \
                        .props("flat round dense").tooltip("Archive")

    def toolbar(session: SearchSession, more_label: str, more_action, can_more: bool) -> None:
        sel = len(session.selected())
        with ui.row().classes("w-full items-center gap-2"):
            ui.select(SORTS, value=state["sort"], label="Sort by",
                      on_change=lambda e: (state.update(sort=e.value), refresh_all())).props(
                "dense outlined options-dense").classes("w-40")
            ui.button("Select batch", icon="done_all", on_click=lambda: select_all(session)).props("flat no-caps")
            ui.space()
            if can_more:
                ui.button(more_label, icon="expand_more", on_click=lambda: more_action()).props("outline no-caps")
            ui.button(f"Download selected ({sel}/{session.batch_size})", icon="download",
                      on_click=lambda: download(session)).props("unelevated no-caps").classes(
                "bg-gradient-to-r from-indigo-500 to-pink-500 text-white").set_enabled(sel > 0)

    # ------------------------------------------------------------------ layout
    with ui.column().classes("w-full max-w-6xl mx-auto px-6 pb-10 gap-4"):
        with ui.tab_panels(value="search").props("animated").classes("w-full") as panels:
            # ---------------- Search
            with ui.tab_panel("search").classes("p-0 gap-4"):
                with ui.card().classes("glass w-full p-5"):
                    ui.label("New search").classes("text-lg font-bold")
                    ui.label("Topics are not saved: type them in, search, and download into a folder "
                             "named after the search.").classes("text-xs muted -mt-2")
                    with ui.grid().classes("w-full gap-3 grid-cols-1 sm:grid-cols-2"):
                        keywords = ui.input_chips("Keywords (press Enter after each)", value=[]).props(
                            "outlined dense")
                        categories = ui.select(CATEGORIES, label="arXiv categories", multiple=True,
                                               with_input=True, new_value_mode="add-unique",
                                               clearable=True).props("outlined dense use-chips")
                        title_input = ui.input("Title (exact or some of its words)").props("outlined dense")
                        exact = ui.switch("Exact title match")
                    with ui.row().classes("w-full items-end gap-6 mt-2"):
                        ui.space()
                        search_btn = ui.button("Search arXiv", icon="travel_explore", on_click=do_search).props(
                            "unelevated no-caps size=lg").classes(
                            "bg-gradient-to-r from-indigo-500 to-pink-500 text-white")
                    title_input.on("keydown.enter", do_search)

                @ui.refreshable
                def results() -> None:
                    session: SearchSession | None = state["search"]
                    if session is None:
                        with ui.column().classes("w-full items-center py-12 muted"):
                            ui.icon("manage_search", size="4rem")
                            ui.label("Search by keywords, categories or title to get started.")
                        return
                    items = session.visible(state["sort"])
                    archived = len(session.items) - len(items)
                    with ui.row().classes("w-full items-baseline gap-2"):
                        ui.label(f"{len(items)} papers").classes("text-lg font-bold")
                        ui.label(f"for {session.label}").classes("muted")
                        if archived:
                            ui.label(f"· {archived} auto-archived (low relevance)").classes("text-xs muted")
                    toolbar(session, f"Load next {session.batch_size}", lambda: load_more(session),
                            not session.exhausted)
                    if not items:
                        ui.label("No papers found.").classes("muted")
                    for item in items:
                        paper_card(item, session)

                results()

            # ---------------- Import references
            with ui.tab_panel("refs").classes("p-0 gap-4"):
                with ui.card().classes("glass w-full p-5"):
                    ui.label("Download every paper from a reference list").classes("text-lg font-bold")
                    ui.label("Paste the References section of a paper. Each reference is matched on arXiv by its "
                             "arXiv ID or title, processed in batches, and saved to downloads/references/.") \
                        .classes("text-xs muted -mt-2")
                    ref_text = ui.textarea(placeholder="[1] A. Vaswani et al., \"Attention is all you need,\" 2017.\n"
                                                       "[2] ...").props("outlined autogrow").classes("w-full")
                    with ui.row().classes("w-full gap-2"):
                        ui.button("Paste example", icon="content_paste",
                                  on_click=lambda: ref_text.set_value(SAMPLE_REFERENCES)).props("flat no-caps")
                        ui.space()
                        import_btn = ui.button("Find on arXiv", icon="find_in_page", on_click=import_refs).props(
                            "unelevated no-caps").classes("bg-gradient-to-r from-indigo-500 to-pink-500 text-white")

                @ui.refreshable
                def references() -> None:
                    job: ReferenceImport | None = state["job"]
                    if job is None:
                        return
                    with ui.row().classes("w-full items-baseline gap-2"):
                        ui.label(f"{len(job.found)} found").classes("text-lg font-bold text-teal-400")
                        ui.label(f"· {len(job.not_found)} not on arXiv · {job.remaining} still to process") \
                            .classes("muted")
                    toolbar(job.session, f"Process next {job.session.batch_size}",
                            lambda: resolve_more(job), job.remaining > 0)
                    for item in job.session.visible(state["sort"]):
                        paper_card(item, job.session)
                    if job.not_found:
                        with ui.expansion(f"Not found on arXiv ({len(job.not_found)})", icon="help_outline") \
                                .classes("glass w-full"):
                            for ref in job.not_found:
                                ui.label(ref.raw).classes("text-sm py-1 border-b border-white/10")

                references()

            # ---------------- Library / status board
            with ui.tab_panel("library").classes("p-0 gap-4"):
                @ui.refreshable
                def library() -> None:
                    sessions = {"search": state["search"], "references": state["job"] and state["job"].session}
                    sessions = {k: v for k, v in sessions.items() if v}
                    if not sessions:
                        with ui.column().classes("w-full items-center py-12 muted"):
                            ui.icon("dashboard", size="4rem")
                            ui.label("Nothing here yet. Run a search or import references first.")
                        return
                    key = state["board"] if state["board"] in sessions else next(iter(sessions))
                    session = sessions[key]
                    with ui.row().classes("w-full items-center gap-3"):
                        ui.toggle({k: ("Current search" if k == "search" else "Imported references")
                                   for k in sessions}, value=key,
                                  on_change=lambda e: (state.update(board=e.value), library.refresh())) \
                            .props("rounded unelevated no-caps dense")
                        ui.label(f"Folder: downloads/{session.folder_name}/").classes("text-xs muted")
                        ui.space()
                        saved = [i for i in session.items if i.file_path]
                        ui.button(f"Save all as ZIP ({len(saved)})", icon="folder_zip",
                                  on_click=lambda v=saved, f=session.folder_name: send_to_browser(v, f)) \
                            .props("outline no-caps").set_enabled(bool(saved))
                        verified = [i for i in session.items if i.paper.metadata_verified]
                        ui.button(f"Export BibTeX ({len(verified)} verified)", icon="format_quote",
                                  on_click=lambda v=verified: show_bibtex(v)).props("outline no-caps") \
                            .set_enabled(bool(verified))
                    with ui.grid().classes("w-full gap-3 grid-cols-2 md:grid-cols-5"):
                        for status, items in session.board().items():
                            color, icon = STATUS_STYLE[status]
                            with ui.card().classes("glass p-3 gap-2 min-w-0"):
                                with ui.row().classes("items-center gap-1"):
                                    ui.icon(icon, color=color)
                                    ui.label(status.value.title()).classes("font-bold text-sm")
                                    ui.badge(str(len(items)), color=color)
                                for item in items:
                                    ui.label(item.paper.title).classes("text-xs py-1 border-b border-white/10")

                library()


if __name__ in {"__main__", "__mp_main__"}:
    on_air = os.environ.get("ON_AIR")              # ON_AIR=1 -> public link via on-air.nicegui.io
    ui.run(
        title="arXiv Triage",
        favicon="📚",
        host="0.0.0.0" if IS_CLOUD else None,
        port=int(os.environ.get("PORT", 8080)),    # local: http://localhost:8080
        reload=not IS_CLOUD and not on_air,
        show=False,
        on_air=(True if on_air == "1" else on_air) or None,
    )
