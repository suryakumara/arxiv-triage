"""NiceGUI interface. The UI only calls the domain engine; every rule lives in domain.py."""
from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

from nicegui import run, ui

from arxiv_client import ArxivApiSource
from domain import (ARXIV_CATEGORIES, CITATION_STYLES, DEFAULT_BATCH_SIZE, DEFAULT_THRESHOLD,
                    MAX_BATCH_SIZE, DigestEngine, DomainError, ReadingQueueItem,
                    ReferenceImport, SearchQuery, SearchSession, Status)
from downloader import FileDownloader
from sample_data import SAMPLE_REFERENCES, OfflineSource

DOWNLOAD_ROOT = Path(os.environ.get("DOWNLOAD_DIR", Path(__file__).parent / "downloads"))
IS_CLOUD = "PORT" in os.environ          # Render, Hugging Face, Railway, Docker... set PORT
# When hosted, PDFs live on the server, so also send them to the visitor's browser by default.
BROWSER_DOWNLOADS = os.environ.get("BROWSER_DOWNLOADS", "1" if IS_CLOUD else "0") == "1"
AUTHORS = ["Nickholas", "Agnes S.", "Jeffry", "Calvin", "Surya Kumara"]   # Group 4
COURSE = "System Analysis Practice 1"
SUPERVISOR = "Prof. Loke Kar Seng"
LOGO_PATH = Path(__file__).parent / "ntust.png"
SOURCES = {"arXiv API": ArxivApiSource, "Offline catalog": OfflineSource}
CATEGORIES = list(ARXIV_CATEGORIES)
SORTS = {"relevance": "Relevance", "title": "Title (A–Z)", "newest": "Newest", "status": "Status"}
STATUS_STYLE = {
    Status.DISCOVERED: ("grey-6", "travel_explore"),
    Status.TRIAGED: ("blue-grey-5", "check_circle"),
    Status.DOWNLOADED: ("teal-7", "download_done"),
    Status.ANNOTATED: ("grey-7", "edit_note"),
    Status.ARCHIVED: ("grey-8", "inventory_2"),
}

CSS = """
<style>
  body.body--dark  { background: #0f1117; }
  body.body--light { background: #f8fafc; }
  .glass { border-radius: 12px !important; box-shadow: none !important; }
  .body--dark  .glass { background: #161922 !important; border: 1px solid rgba(255,255,255,.08); }
  .body--light .glass { background: #ffffff !important; border: 1px solid rgba(15,23,42,.09); }
  .paper-card { transition: border-color .15s ease; }
  .paper-card:hover { border-color: rgba(148,163,184,.5) !important; }
  .paper-card.selected { border-color: rgba(100,116,139,.85) !important; }
  .muted { opacity: .62; }
  .q-tab-panels { background: transparent !important; }
  .q-drawer { background: transparent !important; }
  .q-header { backdrop-filter: blur(8px); }
  .marquee { flex: 1; min-width: 0; overflow: hidden; border-radius: 999px; padding: 6px 0;
             mask-image: linear-gradient(90deg, transparent, #000 8%, #000 92%, transparent); }
  .body--dark  .marquee { background: rgba(255,255,255,.04); border: 1px solid rgba(255,255,255,.08); }
  .body--light .marquee { background: rgba(255,255,255,.9);  border: 1px solid rgba(15,23,42,.08); }
  .marquee-track { display: flex; width: max-content; animation: marquee 22s linear infinite; }
  .marquee:hover .marquee-track { animation-play-state: paused; }
  .marquee-item { white-space: nowrap; padding: 0 2rem; font-size: .85rem; font-weight: 600; opacity: .82; }
  @keyframes marquee { from { transform: translateX(0); } to { transform: translateX(-50%); } }
  @media (prefers-reduced-motion: reduce) { .marquee-track { animation: none; } }
</style>
"""


@ui.page("/")
def main_page() -> None:
    ui.add_head_html(CSS)
    ui.colors(primary="#3b82f6", secondary="#64748b", accent="#64748b", positive="#0d9488")
    dark = ui.dark_mode(True)

    engine = DigestEngine(ArxivApiSource(), FileDownloader(DOWNLOAD_ROOT))
    state: dict = {
        "search": None,
        "job": None,
        "sort": "relevance",
        "board": "search",
        "page": "search",
        "citation_style": "LaTeX (BibTeX)",
        "citation_items": [],
    }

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
                                                 int(batch.value), float(threshold.value) / 100.0)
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

    def toggle_select(item: ReadingQueueItem, value: bool, card=None, on_change=None) -> None:
        try:
            (item.triage if value else item.untriage)()
        except DomainError as e:
            ui.notify(str(e), type="negative")
            return
        if card is not None:
            card.classes(add="selected") if item.is_selected else card.classes(remove="selected")
        if on_change is not None:
            on_change()
        stats.refresh()

    def restore_item(item: ReadingQueueItem) -> None:
        attempt(item.restore, "Paper restored")

    def archive_item(item: ReadingQueueItem) -> None:
        try:
            item.archive(auto=False)
        except DomainError as e:
            ui.notify(str(e), type="negative")
            return
        refresh_all()
        ui.notify(
            f"Archived: {item.paper.title[:50]}",
            type="info",
            actions=[{"label": "Undo", "color": "white", "handler": lambda i=item: restore_item(i)}],
            timeout=6000,
        )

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

    def update_citation_output() -> None:
        items = state["citation_items"]
        if not items:
            return
        try:
            text = engine.export_bibtex(items, style=state["citation_style"])
        except DomainError as e:
            ui.notify(str(e), type="negative")
            return
        bibtex_code.set_content(text)

    def show_bibtex(items: list[ReadingQueueItem]) -> None:
        state["citation_items"] = list(items)
        try:
            text = engine.export_bibtex(items, style=state["citation_style"])
        except DomainError as e:
            ui.notify(str(e), type="negative")
            return
        bibtex_code.set_content(text)
        bibtex_dialog.open()

    async def import_refs() -> None:
        import_btn.props("loading")
        try:
            state["job"] = await call_source(engine.start_reference_import, ref_text.value or "",
                                              int(batch.value), ref_topic.value or "")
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
        with ui.row().classes("w-full items-center justify-between gap-3"):
            ui.label("Citation / BibTeX").classes("text-lg font-bold")
            ui.select(
                list(CITATION_STYLES),
                value=state["citation_style"],
                label="Citation style",
                on_change=lambda e: (state.update(citation_style=e.value), update_citation_output()),
            ).props("dense outlined options-dense").classes("w-60")
        bibtex_code = ui.code("", language="bibtex").classes("w-full")

    # ------------------------------------------------------------------ sidebar + top bar
    pages = {"search": ("Search", "search"), "refs": ("Import references", "playlist_add"),
             "library": ("Library", "dashboard")}

    def go(page: str) -> None:
        state["page"] = page
        panels.set_value(page)
        page_title.set_text(pages[page][0])
        nav.refresh()
        stats.refresh()

    with ui.left_drawer(value=None, fixed=True).props("width=290 breakpoint=900").classes("p-3") as drawer:
        with ui.column().classes("glass w-full h-full p-4 gap-4 no-wrap"):
            with ui.row().classes("items-center gap-3 no-wrap"):
                ui.icon("auto_stories", size="2rem").classes("muted")
                with ui.column().classes("gap-0"):
                    ui.label("arXiv Triage").classes("text-xl font-bold")
                    ui.label("Search · Select · Download").classes("text-xs muted")

            @ui.refreshable
            def nav() -> None:
                with ui.column().classes("w-full gap-1"):
                    ui.label("MENU").classes("text-[10px] tracking-widest muted")
                    for key, (label, icon) in pages.items():
                        active = state["page"] == key
                        ui.button(label, icon=icon, on_click=lambda k=key: go(k)).props(
                            "flat no-caps align=left").classes(
                            "w-full rounded-lg " + ("bg-slate-500/15 font-semibold" if active else "muted"))

            nav()

            @ui.refreshable
            def stats() -> None:
                page = state["page"]
                if page == "refs":
                    active_session = state["job"] and state["job"].session
                elif page == "library":
                    sessions = {"search": state["search"], "references": state["job"] and state["job"].session}
                    sessions = {k: v for k, v in sessions.items() if v}
                    key = state["board"] if state["board"] in sessions else next(iter(sessions), None)
                    active_session = sessions.get(key) if key else None
                else:
                    active_session = state["search"]
                items = active_session.items if active_session else []
                count = lambda *st: sum(1 for i in items if i.status in st)
                tiles = [("Found", len(items), "travel_explore"),
                         ("Selected", count(Status.TRIAGED), "check_circle"),
                         ("Downloaded", count(Status.DOWNLOADED, Status.ANNOTATED), "download_done"),
                         ("Archived", count(Status.ARCHIVED), "inventory_2")]
                ui.label("OVERVIEW").classes("text-[10px] tracking-widest muted")
                with ui.grid(columns=2).classes("w-full gap-2"):
                    for label, value, icon in tiles:
                        with ui.column().classes("glass p-3 gap-0"):
                            with ui.row().classes("items-center gap-1"):
                                ui.icon(icon, size="1rem").classes("muted")
                                ui.label(label).classes("text-[11px] muted")
                            ui.label(str(value)).classes("text-2xl font-bold")

            stats()

            ui.label("SETTINGS").classes("text-[10px] tracking-widest muted")
            with ui.column().classes("w-full gap-1"):
                ui.label("Data source").classes("text-xs muted")
                source_toggle = ui.toggle(list(SOURCES), value="arXiv API", on_change=switch_source).props(
                    "rounded unelevated dense no-caps spread").classes("w-full")
            with ui.column().classes("w-full gap-0"):
                ui.label("Papers per batch (hard limit)").classes("text-xs muted")
                batch = ui.slider(min=5, max=MAX_BATCH_SIZE, step=5, value=DEFAULT_BATCH_SIZE).props(
                    "label markers")
            with ui.column().classes("w-full gap-0"):
                ui.label("Relevance threshold % (auto-archive below)").classes("text-xs muted")
                threshold = ui.slider(min=0, max=100, step=1, value=round(DEFAULT_THRESHOLD * 100)).props("label")
            ui.space()
            save_switch = ui.switch("Also save PDFs to my computer", value=BROWSER_DOWNLOADS) \
                .tooltip("After downloading, your browser receives the PDF (or a ZIP of several)")
            ui.switch("Dark mode", value=True).bind_value(dark, "value")
            if not IS_CLOUD:
                ui.label(f"Server folder: {DOWNLOAD_ROOT}").classes("text-[10px] muted break-all")
            with ui.column().classes("glass w-full p-3 gap-1"):
                with ui.row().classes("items-center gap-1"):
                    ui.icon("groups", size="1rem").classes("muted")
                    ui.label("MADE BY GROUP 4").classes("text-[10px] tracking-widest muted")
                ui.label(", ".join(AUTHORS)).classes("text-xs")
                ui.label(COURSE).classes("text-[10px] muted")

    with ui.header().classes("bg-transparent items-center px-6 pt-4 pb-2 gap-3"):
        ui.button(icon="menu", on_click=lambda: drawer.run_method("toggle")).props("flat round").classes("text-inherit")
        if LOGO_PATH.exists():
            ui.image(LOGO_PATH).classes("w-9 h-9 rounded-md object-contain shrink-0")
        page_title = ui.label("Search").classes("text-2xl font-bold shrink-0")
        credit = f"arXiv Triage  ·  {COURSE}  ·  Supervisor: {SUPERVISOR}  ·  Made by Group 4: {' · '.join(AUTHORS)}"
        with ui.element("div").classes("marquee ml-2"):
            with ui.element("div").classes("marquee-track"):
                for _ in range(4):   # two identical halves -> seamless loop at -50%
                    ui.label(credit).classes("marquee-item")
        ui.label(f"Supervisor: {SUPERVISOR}").classes("text-xs muted hidden md:block shrink-0")

    # ------------------------------------------------------------------ paper card
    def paper_card(item: ReadingQueueItem, session: SearchSession, on_select_change=None) -> None:
        p = item.paper
        color, icon = STATUS_STYLE[item.status]
        selectable = item.status in (Status.DISCOVERED, Status.TRIAGED)
        with ui.card().classes("glass paper-card w-full p-4" + (" selected" if item.is_selected else "")) as card:
            with ui.row().classes("w-full items-start gap-3 sm:flex-nowrap"):
                ui.checkbox(value=item.is_selected,
                            on_change=lambda e, i=item, c=card: toggle_select(i, e.value, c, on_select_change)).props(
                    ('title="Select for download"' if selectable else 'disable title="Cannot select in current status"'))
                with ui.circular_progress(value=item.score, min=0, max=1, show_value=False,
                                          size="44px", color="secondary").props("thickness=0.14 track-color=grey-8"):
                    ui.label(f"{round(item.score * 100)}").classes("text-xs font-semibold")
                with ui.column().classes("flex-1 gap-1 min-w-[12rem]"):
                    ui.link(p.title, p.abs_url, new_tab=True).classes(
                        "text-base font-semibold no-underline text-inherit hover:opacity-80")
                    meta = ", ".join(p.authors[:3]) + (" et al." if len(p.authors) > 3 else "")
                    if p.published:
                        meta += f" · {p.published:%d %b %Y}"
                    ui.label(f"{meta} · arXiv:{p.arxiv_id}").classes("text-xs muted")
                    with ui.row().classes("gap-1 items-center"):
                        ui.chip(item.status.value, icon=icon, color=color).props("dense outline")
                        if item.total_words:
                            ui.chip(f"{item.matched_words}/{item.total_words} words", color="transparent").props(
                                "dense outline")
                        for c in p.categories[:3]:
                            ui.chip(c, color="transparent").props("dense outline")
                        if p.metadata_verified:
                            ui.chip("metadata ✓", color="positive").props("dense outline")
                    if item.notes:
                        ui.label(f"📝 {item.notes}").classes("text-sm")
                    if item.file_path:
                        ui.label(f"💾 downloads/{session.folder_name}/{Path(item.file_path).name}").classes("text-xs muted break-all")
                with ui.row().classes("gap-0 no-wrap max-sm:w-full max-sm:justify-end"):
                    if item.file_path:
                        ui.button(icon="save_alt", on_click=lambda i=item: send_to_browser([i], i.paper.base_id)) \
                            .props('flat round dense color=positive title="Save PDF to my computer"')
                    ui.button(icon="picture_as_pdf", on_click=lambda u=p.pdf_url: ui.navigate.to(u, new_tab=True)) \
                        .props('flat round dense title="Open PDF in browser"')
                    ui.button(icon="fact_check", on_click=lambda x=p: attempt(x.verify_metadata, "Metadata verified")) \
                        .props('flat round dense title="Verify metadata"')
                    ui.button(icon="format_quote", on_click=lambda i=item: show_bibtex([i])) \
                        .props('flat round dense title="Cite / BibTeX"')
                    ui.button(icon="edit_note", on_click=lambda i=item: open_note(i)) \
                        .props('flat round dense title="Annotate"')
                    ui.button(icon="inventory_2", on_click=lambda i=item: archive_item(i)) \
                        .props('flat round dense title="Archive"')

    def toolbar(session: SearchSession, more_label: str, more_action, can_more: bool):
        sel = len(session.selected())
        with ui.row().classes("w-full items-center gap-2"):
            ui.select(SORTS, value=state["sort"], label="Sort by",
                      on_change=lambda e: (state.update(sort=e.value), refresh_all())).props(
                "dense outlined options-dense").classes("w-40")
            ui.button("Select batch", icon="done_all", on_click=lambda: select_all(session)).props("flat no-caps")
            ui.space()
            if can_more:
                ui.button(more_label, icon="expand_more", on_click=lambda: more_action()).props("outline no-caps")
            dl_btn = ui.button(f"Download selected ({sel})", icon="download",
                               on_click=lambda: download(session)).props(
                f'unelevated no-caps color=primary title="Max {session.batch_size} per batch"')
            dl_btn.set_enabled(sel > 0)
        return lambda: (
            dl_btn.set_text(f"Download selected ({len(session.selected())})"),
            dl_btn.set_enabled(len(session.selected()) > 0),
        )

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
                            "outlined dense new-value-mode=add-unique")
                        categories = ui.select(CATEGORIES, label="arXiv categories", multiple=True,
                                               with_input=True,
                                               clearable=True).props("outlined dense use-chips")
                        title_input = ui.input("Title (exact or some of its words)").props("outlined dense")
                        exact = ui.switch("Exact title match")
                    with ui.row().classes("w-full items-end gap-6 mt-2"):
                        ui.space()
                        search_btn = ui.button("Search arXiv", icon="travel_explore", on_click=do_search).props(
                            "unelevated no-caps size=lg color=primary")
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
                    auto_archived = sum(1 for i in session.items if i.status == Status.ARCHIVED and i.auto_archived)
                    manual_archived = sum(1 for i in session.items if i.status == Status.ARCHIVED and not i.auto_archived)
                    with ui.row().classes("w-full items-baseline gap-2"):
                        ui.label(f"{len(items)} papers").classes("text-lg font-bold")
                        ui.label(f"for {session.label}").classes("muted")
                        if auto_archived:
                            ui.label(f"· {auto_archived} auto-archived (low relevance)").classes("text-xs muted")
                        if manual_archived:
                            ui.label(f"· {manual_archived} archived").classes("text-xs muted")
                    on_sel = toolbar(session, f"Load next {session.batch_size}", lambda: load_more(session),
                                     not session.exhausted)
                    if not items:
                        ui.label("No papers found.").classes("muted")
                    for item in items:
                        paper_card(item, session, on_select_change=on_sel)

                results()

            # ---------------- Import references
            with ui.tab_panel("refs").classes("p-0 gap-4"):
                with ui.card().classes("glass w-full p-5"):
                    ui.label("Download every paper from a reference list").classes("text-lg font-bold")
                    ui.label("Paste the References section of a paper. Each reference is matched on arXiv by its "
                             "arXiv ID or title, processed in batches, and saved to downloads/<topic>/ (or references/).") \
                        .classes("text-xs muted -mt-2")
                    ref_topic = ui.input("Topic / folder name (optional)",
                                         placeholder="e.g. attention-mechanisms").props("outlined dense")
                    ref_text = ui.textarea(placeholder="[1] A. Vaswani et al., \"Attention is all you need,\" 2017.\n"
                                                       "[2] ...").props("outlined autogrow").classes("w-full")
                    with ui.row().classes("w-full gap-2"):
                        ui.button("Paste example", icon="content_paste",
                                  on_click=lambda: ref_text.set_value(SAMPLE_REFERENCES)).props("flat no-caps")
                        ui.space()
                        import_btn = ui.button("Find on arXiv", icon="find_in_page", on_click=import_refs).props(
                            "unelevated no-caps color=primary")

                @ui.refreshable
                def references() -> None:
                    job: ReferenceImport | None = state["job"]
                    if job is None:
                        return
                    with ui.row().classes("w-full items-baseline gap-2"):
                        ui.label(f"{len(job.found)} found").classes("text-lg font-bold")
                        ui.label(
                            f"· {len(job.not_found)} not on arXiv · {len(job.unparseable)} unparseable · "
                            f"{job.remaining} still to process"
                        ).classes("muted")
                    on_sel = toolbar(job.session, f"Process next {job.session.batch_size}",
                                     lambda: resolve_more(job), job.remaining > 0)
                    for item in job.session.visible(state["sort"]):
                        paper_card(item, job.session, on_select_change=on_sel)
                    if job.not_found:
                        with ui.expansion(f"Not found on arXiv ({len(job.not_found)})", icon="help_outline") \
                                .classes("glass w-full"):
                            for ref in job.not_found:
                                ui.label(ref.raw).classes("text-sm py-1 border-b border-slate-500/15")
                    if job.unparseable:
                        with ui.expansion(f"Unparseable lines ({len(job.unparseable)})", icon="warning_amber") \
                                .classes("glass w-full"):
                            for ref in job.unparseable:
                                ui.label(ref.raw).classes("text-sm py-1 border-b border-slate-500/15")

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
                                  on_change=lambda e: (state.update(board=e.value), library.refresh(), stats.refresh())) \
                            .props("rounded unelevated no-caps dense")
                        ui.label(f"Folder: downloads/{session.folder_name}/").classes("text-xs muted")
                        ui.space()
                        saved = [i for i in session.items if i.file_path]
                        ui.button(f"Save all as ZIP ({len(saved)})", icon="folder_zip",
                                  on_click=lambda v=saved, f=session.folder_name: send_to_browser(v, f)) \
                            .props("outline no-caps").set_enabled(bool(saved))
                        verified = [i for i in session.items if i.paper.metadata_verified]
                        ui.button(f"Export citations ({len(verified)} verified)", icon="format_quote",
                                  on_click=lambda v=verified: show_bibtex(v)).props("outline no-caps") \
                            .set_enabled(bool(verified))
                    with ui.grid().classes("w-full gap-3 grid-cols-2 md:grid-cols-5"):
                        for status, items in session.board().items():
                            color, icon = STATUS_STYLE[status]
                            with ui.card().classes("glass p-3 gap-2 min-w-0"):
                                with ui.row().classes("items-center gap-1"):
                                    ui.icon(icon, color=color)
                                    ui.label(status.value.title()).classes("font-bold text-sm")
                                    ui.badge(str(len(items)), color=color).props("outline")
                                for item in items:
                                    if status == Status.ARCHIVED:
                                        with ui.row().classes("w-full items-center justify-between gap-1 py-1 border-b border-slate-500/15 no-wrap"):
                                            ui.label(item.paper.title).classes("text-xs flex-1")
                                            ui.button(icon="restore", on_click=lambda i=item: restore_item(i)) \
                                                .props('flat round dense size=xs title="Restore paper"')
                                    else:
                                        ui.label(item.paper.title).classes("text-xs py-1 border-b border-slate-500/15")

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
