"""
Phase 2 -- Desktop GUI backend.

Architecture:
- pywebview gives us a native window + native OS folder-picker dialogs.
- The pipeline runs on a background thread so the UI never freezes.
- Instead of a polling HTTP server, this thread pushes JSON events
  straight into the page with window.evaluate_js(). Cheaper and
  simpler than running Flask + fetch polling for a single-user desktop app.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
import webview

# Make "src.*" importable regardless of the working directory the GUI
# is launched from.
sys.path.append(str(Path(__file__).resolve().parents[1]))

from src.core.pdf_reader import PDFReader
from src.pipeline.pipeline import Pipeline
from src.utils.file_utils import FileUtils
from src.utils.output_checker import OutputChecker
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

from src.utils import config as cfg
from src.utils.config import PREFERRED_MODELS, SYNTHESIS_MODEL_OPTIONS
from src.knowledge_base.synthesizer import Synthesizer
from src.packs.loader import PackLoader
from src.packs.pack import Pack, ComplianceRule
from src.packs.output_guard import check_output_folder

SETTINGS_FILE = Path(__file__).parent / "gui_settings.json"
DEFAULT_INPUT_DIR = "papers/input"
DEFAULT_OUTPUT_DIR = "outputs"
# Used to be typed out here AND in synthesize.py -- the two copies had
# quietly drifted apart. Both now read the same active pack's envelope
# (packs/<id>/pack.json) instead. See src/packs/.
DEFAULT_ENVELOPE = PackLoader.get_active().envelope


# Models whose output is not plain text (speech, images, video, live audio,
# embeddings) can't do the tool's work, so the model list leaves them out.
_NOT_TEXT_OUT = ("embedding", "tts", "image", "imagen", "veo", "audio", "live", "aqa")
# Google's 429 for a model with no free quota says "limit: 0"; a used-up
# daily quota names the real limit instead.
_ZERO_QUOTA = re.compile(r"limit:\s*0\b")


class PipelineAPI:
    """Exposed to the frontend as `pywebview.api.<method>`."""

    def __init__(self):
        self._window = None
        self._running = False
        self._cancel_requested = False
        self._synthesis_running = False
        self.current_input_dir = DEFAULT_INPUT_DIR

    def set_window(self, window):
        # Kept private (leading underscore) so pywebview's own JS-bridge
        # auto-discovery (inject_pywebview() in webview/util.py, which
        # walks every public, non-callable attribute of this class via
        # dir()) never recurses into the live Window/native WinForms
        # object -- it used to, spamming the console with COM/UI-thread
        # errors from blindly probing hundreds of unrelated .NET
        # properties on window.native.
        self._window = window

    # ------------------------------------------------------------------
    # Settings (remembers last-used folders/model between launches)
    # ------------------------------------------------------------------

    def load_settings(self):
        # NOTE on "envelope": deliberately NOT cached blindly. If the
        # active pack's envelope text gets improved later (e.g. a
        # corrected requirement), a settings file holding an old copy
        # would silently keep showing the stale text forever -- exactly
        # what happened here once already. So a saved settings file only
        # carries an "envelope" key when the user genuinely typed
        # something different from the pack's own default (see
        # save_settings below); otherwise this always reads the pack's
        # current envelope live.
        current_pack_envelope = PackLoader.get_active().envelope
        if SETTINGS_FILE.exists():
            try:
                settings = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                self.current_input_dir = settings.get("input_dir", DEFAULT_INPUT_DIR)
                settings.setdefault("synthesis_model", "flash")
                settings.setdefault("envelope", current_pack_envelope)
                return settings
            except Exception:
                pass
        self.current_input_dir = DEFAULT_INPUT_DIR
        return {
            "input_dir": DEFAULT_INPUT_DIR,
            "output_dir": DEFAULT_OUTPUT_DIR,
            "model": PREFERRED_MODELS[0],
            "synthesis_model": "flash",
            "envelope": current_pack_envelope,
        }

    def save_settings(self, input_dir, output_dir, model, synthesis_model=None, envelope=None):
        self.current_input_dir = input_dir
        # Read back whatever's already saved so partial saves (e.g. just
        # the pipeline settings, without touching the envelope textarea)
        # don't clobber the other half of the settings file.
        existing = {}
        if SETTINGS_FILE.exists():
            try:
                existing = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            except Exception:
                pass

        current_pack_envelope = PackLoader.get_active().envelope
        resolved_envelope = envelope if envelope is not None else existing.get("envelope")
        # Only persist "envelope" as a real key when it's an actual
        # override of the pack's own text -- otherwise omit it entirely
        # so future loads always pick up the pack's live default instead
        # of a frozen copy from whenever this was last saved.
        settings_out = {
            "input_dir": input_dir,
            "output_dir": output_dir,
            "model": model,
            "synthesis_model": synthesis_model if synthesis_model is not None else existing.get("synthesis_model", "flash"),
        }
        if resolved_envelope is not None and resolved_envelope != current_pack_envelope:
            settings_out["envelope"] = resolved_envelope

        SETTINGS_FILE.write_text(json.dumps(settings_out, indent=2), encoding="utf-8")
        return {"ok": True}

    # ------------------------------------------------------------
    # Domain packs -- which research focus (metrics, relevance targets,
    # compliance rule, envelope) the pipeline is currently configured
    # for. See src/packs/. This is the in-app "Topic" screen backend.
    # ------------------------------------------------------------

    def list_packs(self):
        """Every pack found under packs/*/pack.json, plus which one is
        currently active -- for populating the Topic dropdown."""
        packs = PackLoader.list_available()
        active_id = PackLoader.get_active_id()
        return {
            "packs": [
                {"id": p.id, "name": p.name, "application": p.application}
                for p in packs
            ],
            "active_id": active_id,
        }

    def get_pack(self, pack_id=None):
        """Full editable definition of one pack (or the active one if no
        id given), for the Topic screen's form fields."""
        pack = PackLoader.load(pack_id) if pack_id else PackLoader.get_active()
        return pack.model_dump()

    def set_active_pack(self, pack_id):
        """Switches which pack is active. Takes effect immediately for
        anything resolved per-call (prompt wording, synthesis config,
        the output-folder safety check) -- but NOT for the shape of the
        per-paper extraction schema itself (PerformanceMetrics/Relevance
        field names), which is fixed for this already-running process.
        The frontend should tell the user a restart is needed before
        running the main per-paper pipeline under a newly-selected pack;
        see src/packs/loader.py's docstring for why that's a deliberate
        simplification rather than a bug."""
        PackLoader.set_active(pack_id)
        return {"ok": True, "active_id": pack_id}

    def save_pack(self, pack_dict):
        """Creates a new pack, or overwrites an existing one with the
        same id -- called from the Topic screen's "Save" button. Metrics
        and relevance_targets arrive as comma/newline-separated strings
        from plain text inputs (no add/remove-row widget yet -- see the
        note in gui/index.html) and get split here.

        Deliberately validated through the real Pack model (raises with
        a clear pydantic error if something's missing/malformed) rather
        than writing whatever JSON the form produced straight to disk."""

        def _split(value):
            if isinstance(value, list):
                return [v.strip() for v in value if v.strip()]
            return [v.strip() for v in str(value or "").replace("\n", ",").split(",") if v.strip()]

        pack = Pack(
            id=pack_dict["id"].strip(),
            name=pack_dict.get("name", "").strip() or pack_dict["id"].strip(),
            application=pack_dict.get("application", "").strip(),
            metrics=_split(pack_dict.get("metrics")),
            relevance_targets=_split(pack_dict.get("relevance_targets")),
            compliance=ComplianceRule(
                mode=pack_dict.get("compliance", {}).get("mode", "note"),
                prompt_text=pack_dict.get("compliance", {}).get("prompt_text", ""),
            ),
            envelope=pack_dict.get("envelope", "").strip(),
            requirements_dir=pack_dict.get("requirements_dir", "").strip() or f"docs/requirements-{pack_dict['id'].strip()}",
            output_dir=pack_dict.get("output_dir", "").strip() or f"outputs_{pack_dict['id'].strip()}",
        )

        pack_dir = Path("packs") / pack.id
        pack_dir.mkdir(parents=True, exist_ok=True)
        (pack_dir / "pack.json").write_text(
            json.dumps(pack.model_dump(), indent=2, ensure_ascii=False), encoding="utf-8"
        )
        # Create the requirements folder immediately, even empty -- so
        # there's always a real, existing place to drop reference PDFs
        # into (by hand or via add_requirement_files below) without
        # anyone needing to know or create the path themselves first.
        Path(pack.requirements_dir).mkdir(parents=True, exist_ok=True)
        return {"ok": True, "id": pack.id}

    def delete_pack(self, pack_id):
        """Removes a topic entirely -- its pack.json and its requirements
        folder. Refuses to delete the currently active topic (switch to a
        different one first) and refuses to delete the last remaining
        topic (there always has to be an active one)."""
        import shutil

        available = PackLoader.list_available()
        if len(available) <= 1:
            return {"error": "Can't delete the only topic that exists -- create another one first."}

        if pack_id == PackLoader.get_active_id():
            return {"error": "This topic is currently active. Switch to a different topic first, then delete this one."}

        pack_dir = Path("packs") / pack_id
        if not pack_dir.exists():
            return {"error": f"No topic named '{pack_id}' found."}

        shutil.rmtree(pack_dir)
        return {"ok": True}

    def list_requirement_files(self, pack_id):
        """PDF filenames currently sitting in this topic's requirements
        folder -- for showing what's already there in the Topic panel."""
        pack = PackLoader.load(pack_id)
        req_dir = Path(pack.requirements_dir)
        if not req_dir.exists():
            return {"dir": pack.requirements_dir, "files": []}
        return {
            "dir": pack.requirements_dir,
            "files": sorted(p.name for p in req_dir.glob("*.pdf")),
        }

    def pick_requirement_files(self):
        """Same native multi-file picker as pick_papers, reused here so
        adding reference documents doesn't need a second dialog
        implementation."""
        return self.pick_papers()

    def upload_requirement_files(self, pack_id, file_paths):
        """Copies picked PDFs into this topic's requirements folder --
        same copy logic as upload_papers, targeting the pack's
        requirements_dir instead of the pipeline's input folder."""
        import shutil

        pack = PackLoader.load(pack_id)
        dest_dir = Path(pack.requirements_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)

        copied, skipped = [], []
        for src in file_paths:
            src_path = Path(src)
            if src_path.suffix.lower() != ".pdf":
                skipped.append(src_path.name)
                continue
            dest = dest_dir / src_path.name
            try:
                shutil.copy2(src_path, dest)
                copied.append(src_path.name)
            except Exception:
                skipped.append(src_path.name)

        return {"copied": copied, "skipped": skipped, "dir": pack.requirements_dir}

    def get_models(self):
        return PREFERRED_MODELS

    # ------------------------------------------------------------------
    # Advanced: model names (saved per PC in model_settings.json)
    # ------------------------------------------------------------------

    def get_model_settings(self):
        return {
            "current": cfg.current_model_settings(),
            "defaults": cfg.DEFAULT_MODEL_SETTINGS,
            "customised": Path(cfg.MODEL_SETTINGS_FILE).exists(),
        }

    def save_model_settings(self, settings):
        if self._running:
            return {"error": "Wait until the current run has finished."}
        cleaned = cfg.clean_model_settings(settings)
        Path(cfg.MODEL_SETTINGS_FILE).write_text(json.dumps(cleaned, indent=2), encoding="utf-8")
        cfg.apply_model_settings(cleaned)
        return {"ok": True, "settings": cleaned}

    def reset_model_settings(self):
        if self._running:
            return {"error": "Wait until the current run has finished."}
        Path(cfg.MODEL_SETTINGS_FILE).unlink(missing_ok=True)
        cfg.apply_model_settings(cfg.DEFAULT_MODEL_SETTINGS)
        return {"ok": True, "settings": cfg.current_model_settings()}

    def _test_client(self):
        if not cfg.FREE_API_KEYS:
            return None
        return genai.Client(
            api_key=cfg.FREE_API_KEYS[0],
            http_options=genai_types.HttpOptions(timeout=30_000),
        )

    def test_models(self, names):
        """One tiny request per name. A busy model or a used-up key still
        proves the name exists, so those count as found."""
        client = self._test_client()
        if client is None:
            return {"error": "No API key found. Add your key to the .env file first."}
        results = {}
        for name in dict.fromkeys(cfg.normalize_model_name(n) for n in names if n):
            try:
                client.models.generate_content(model=name, contents="Reply with the word OK.")
                results[name] = {"ok": True, "message": "Works"}
            except genai_errors.APIError as e:
                code = getattr(e, "code", None)
                if code == 404:
                    msg, ok = "Not found. Check the spelling or use Show available models.", False
                elif code == 429 and _ZERO_QUOTA.search(str(e)):
                    msg, ok = "No free quota for this model on your key (limit 0). Pick another one.", False
                elif code == 429:
                    msg, ok = "Name is right, but this key's daily limit is used up.", True
                elif code in (503, 504):
                    msg, ok = "Name is right, but the model is busy right now.", True
                elif code in (401, 403):
                    msg, ok = "Google refused your API key.", False
                else:
                    msg, ok = f"Not accepted ({code}): {getattr(e, 'message', '') or e}", False
                results[name] = {"ok": ok, "message": msg}
            except Exception as e:
                results[name] = {"ok": False, "message": f"No answer from Google: {e}"}
        return {"results": results}

    def list_available_models(self):
        client = self._test_client()
        if client is None:
            return {"error": "No API key found. Add your key to the .env file first."}
        try:
            names = [
                m.name for m in client.models.list()
                if "gemini" in (m.name or "")
                and "generateContent" in (getattr(m, "supported_actions", None) or [])
                and not any(word in m.name for word in _NOT_TEXT_OUT)
            ]
        except Exception as e:
            return {"error": f"Could not get the list from Google: {e}"}
        return {"models": sorted(set(names), reverse=True)}

    def get_synthesis_models(self):
        # [{key: "flash", label: "Flash (fast, cheap)"}, {key: "pro", label: "Pro (slower, stronger reasoning)"}]
        labels = {
            "flash": "Flash -- fast, cheap, good for iterating",
            "pro": "Pro -- slower, stronger cross-paper reasoning",
        }
        return [
            {"key": k, "model": v, "label": labels.get(k, k)}
            for k, v in SYNTHESIS_MODEL_OPTIONS.items()
        ]

    # ------------------------------------------------------------------
    # Native folder picker
    # ------------------------------------------------------------------

    def browse_folder(self, current_path=""):
        start_dir = current_path if current_path and Path(current_path).exists() else str(Path.cwd())
        result = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=start_dir)
        if result:
            return result[0]
        return None

    # ------------------------------------------------------------------
    # Scan folders (updates the Found / Already Processed / Remaining stats)
    # ------------------------------------------------------------------

    def scan(self, input_dir, output_dir):
        try:
            folder = Path(input_dir)
            if not folder.exists():
                return {"error": f"Folder not found: {input_dir}"}

            pdfs = sorted(folder.glob("*.pdf"))
            processed = 0
            for pdf in pdfs:
                base_name = FileUtils.safe_name(pdf.name)
                if OutputChecker.already_processed(base_name, output_dir):
                    processed += 1

            return {
                "found": len(pdfs),
                "processed": processed,
                "remaining": len(pdfs) - processed,
            }
        except Exception as e:
            return {"error": str(e)}

    # ------------------------------------------------------------------
    # Run the pipeline
    # ------------------------------------------------------------------

    def start_pipeline(self, input_dir, output_dir, model):
        if self._running:
            return {"error": "Pipeline is already running."}

        self._cancel_requested = False
        self._running = True

        thread = threading.Thread(
            target=self._run_worker,
            args=(input_dir, output_dir, model),
            daemon=True,
        )
        thread.start()
        return {"started": True}

    def cancel_pipeline(self):
        self._cancel_requested = True
        return {"cancelling": True}

    def is_running(self):
        return {"running": self._running}

    # ------------------------------------------------------------------
    # Internal: push an event to the page
    # ------------------------------------------------------------------

    def _push(self, event, payload):
        if not self._window:
            return
        try:
            self._window.evaluate_js(
                f"window.onPipelineEvent({json.dumps(event)}, {json.dumps(payload)})"
            )
        except Exception:
            pass  # window may be closing -- never let this crash the worker

    def _on_model_fallback(self, requested, used, reason):
        self._push("model_fallback", {
            "requested": requested,
            "used": used,
            "reason": reason,
        })

    # ------------------------------------------------------------------
    # Cross-paper synthesis (runs ONCE on demand, not per-paper -- see
    # src/knowledge_base/synthesizer.py for why this is a separate stage
    # from the main pipeline, including why it's worth using "pro" for the
    # version that actually informs a real materials decision rather than
    # defaulting to "flash" everywhere).
    # ------------------------------------------------------------------

    def run_synthesis(self, output_dir, model_key, envelope):
        if self._synthesis_running:
            return {"error": "Synthesis is already running."}

        self._synthesis_running = True

        thread = threading.Thread(
            target=self._synthesis_worker,
            args=(output_dir, model_key, envelope),
            daemon=True,
        )
        thread.start()
        return {"started": True}

    def _synthesis_worker(self, output_dir, model_key, envelope):
        try:
            self._push("synthesis_start", {"model_key": model_key})

            synthesizer = Synthesizer(model_key=model_key, output_dir=output_dir)
            report = synthesizer.run(operating_envelope=envelope)

            unverified = sum(1 for r in report.ranked_materials if not r.citation_verified)

            md_path = synthesizer.kb_dir / f"{synthesizer.pack.id}_synthesis_{model_key}.md"

            self._push("synthesis_done", {
                "model_key": model_key,
                "model_used": report.model_used,
                "ranked_count": len(report.ranked_materials),
                "unverified_count": unverified,
                "contradiction_count": len(report.contradictions),
                "gap_count": len(report.gaps),
                "markdown_path": str(md_path),
                "markdown": md_path.read_text(encoding="utf-8") if md_path.exists() else "",
            })
        except Exception as e:
            traceback.print_exc()
            self._push("synthesis_error", {"message": str(e)})
        finally:
            self._synthesis_running = False

# ------------------------------------------------------------------

    # Drag-and-drop / file-picker paper upload

    # ------------------------------------------------------------------



    def upload_papers(self, input_dir, file_paths):

        """file_paths: list of absolute source paths (from JS drag-drop or

        a native file-picker dialog) to copy into the input folder."""

        import shutil



        dest_dir = Path(input_dir)

        dest_dir.mkdir(parents=True, exist_ok=True)



        copied, skipped = [], []

        for src in file_paths:

            src_path = Path(src)

            if src_path.suffix.lower() != ".pdf":

                skipped.append(src_path.name)

                continue

            dest = dest_dir / src_path.name

            try:

                shutil.copy2(src_path, dest)

                copied.append(src_path.name)

            except Exception:

                skipped.append(src_path.name)



        return {"copied": copied, "skipped": skipped}



    def pick_papers(self):

        """Native multi-file picker, as an alternative to drag-drop."""

        result = self._window.create_file_dialog(

            webview.FileDialog.OPEN,

            allow_multiple=True,

            file_types=("PDF Files (*.pdf)",),

        )

        return list(result) if result else []



    def open_folder(self, path):

        try:

            os_platform = sys.platform

            if os_platform.startswith("win"):

                os.startfile(path)  # noqa

            elif os_platform == "darwin":

                subprocess.Popen(["open", path])

            else:

                subprocess.Popen(["xdg-open", path])

            return {"ok": True}

        except Exception as e:

            return {"error": str(e)}



    def _run_worker(self, input_dir, output_dir, model):

        try:

            documents = PDFReader.read_all(input_dir)

        except Exception as e:

            self._push("error", {"message": str(e)})

            self._running = False

            return



        to_process = []

        already = 0

        for doc in documents:

            base_name = FileUtils.safe_name(doc.filename)

            if OutputChecker.already_processed(base_name, output_dir):

                already += 1

            else:

                to_process.append(doc)



        total = len(to_process)

        self._push("scan", {

            "found": len(documents),

            "processed": already,

            "remaining": total,

        })



        if total == 0:

            self._push("done", {"message": "Nothing to do -- all papers already processed."})

            self._running = False

            return



        # Fail fast, once, with a clear message -- rather than letting the

        # same pack-mismatch error repeat once per paper in the console.

        # (Pipeline.run() checks this too; this is just a faster/quieter

        # way to surface the same thing before starting a whole batch.)

        try:

            active_pack = PackLoader.get_active()

            check_output_folder(output_dir, active_pack)

        except Exception as e:

            self._push("error", {"message": str(e)})

            self._running = False

            return



        pipeline = Pipeline(model_override=model or None, on_fallback=self._on_model_fallback)

        durations = []



        for idx, document in enumerate(to_process, start=1):

            if self._cancel_requested:

                self._push("cancelled", {"message": "Cancelled by user."})

                self._running = False

                return



            self._push("paper_start", {

                "index": idx, "total": total, "filename": document.filename,

            })



            t0 = time.perf_counter()



            def on_step(step, step_total, label, _idx=idx, _name=document.filename):

                self._push("step", {

                    "paper_index": _idx,

                    "paper_total": total,

                    "filename": _name,

                    "step": step,

                    "step_total": step_total,

                    "label": label,

                })



            try:

                pipeline.run(document, output_dir=output_dir, progress_callback=on_step)

                elapsed = time.perf_counter() - t0

                durations.append(elapsed)

                avg = sum(durations) / len(durations)

                eta_seconds = round(avg * (total - idx))

                self._push("paper_done", {

                    "index": idx, "total": total, "filename": document.filename,

                    "seconds": round(elapsed, 1), "eta_seconds": eta_seconds,

                })

            except Exception as e:

                traceback.print_exc()

                self._push("paper_error", {

                    "index": idx, "total": total,

                    "filename": document.filename, "message": str(e),

                })



        self._push("done", {"message": f"Pipeline completed -- {total} paper(s) processed."})

        self._running = False


def main():
    api = PipelineAPI()
    html_path = Path(__file__).parent / "index.html"

    window = webview.create_window(
        "Engineering Knowledge Extractor",
        str(html_path),
        js_api=api,
        width=1120,
        height=780,
        min_size=(900, 640),
        background_color="#0b0f14",
    )
    api.set_window(window)

    # Confirmed bug in pywebview 6.2.1 itself (webview/platforms/winforms.py,
    # init_storage()): with the default private_mode=True and no storage_path,
    # the WebView2 profile directory is created via the throwaway expression
    # `tempfile.TemporaryDirectory().name` -- nothing keeps a reference to
    # that TemporaryDirectory object, so CPython's refcounting GC can finalize
    # it (deleting the directory it just created) before or while WebView2 is
    # still initializing into it. That race is what produces "CoreWebView2
    # can only be accessed from the UI thread" / E_NOINTERFACE / "maximum
    # recursion depth exceeded" on later launches. Passing an explicit
    # storage_path routes init_storage() through its other branch instead: a
    # real, persistent directory created with os.makedirs, no throwaway
    # object to race against.
    webview_cache_dir = Path(__file__).parent / ".webview_cache"
    webview_cache_dir.mkdir(exist_ok=True)

    webview.start(storage_path=str(webview_cache_dir))

