"""Stateless upload/forecast/Excel API: uvicorn backend.demo_server:app --host 0.0.0.0.

This fresh app deliberately does not mount server.app, its local-library routes,
static files, middleware or startup scheduler. Only deterministic helpers are reused.
"""
import io
import hashlib
import os
import tempfile
from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, FiniteFloat, ValidationError, model_validator
from openpyxl.utils.cell import range_boundaries, coordinate_to_tuple
from starlette.concurrency import run_in_threadpool

from backend import ai
from backend import guidance
from backend import lender
from backend import model
from backend import pdf_ai
from backend import server
from backend import sources

# The hosted service has no personal library: exchange caches (public filings) and any file the shared
# engine writes go to a scratch folder, never the repository's models/ folder.
server.MODELS = Path(os.environ.get("DEMO_DATA_DIR") or Path(tempfile.gettempdir()) / "stock-model-demo")
# the public site reads published exchange files and feeds only, never an exchange website's data interface
sources.SITE_API = False
server.CACHE_HOME = Path(tempfile.gettempdir()) / "stock-model-cache"  # published files' cache, apart from any library

MAX_UPLOAD = 4 * 1024 * 1024  # fits Vercel's standard request limit with multipart overhead
MAX_BODY = MAX_UPLOAD + 128 * 1024
MAX_JSON = 1024 * 1024
MAX_EXPANDED = 32 * 1024 * 1024
# an analyst's model can carry a sheet of daily prices; the reader looks only at each sheet's top-left (workbook.MAX_ROWS)
SHEET_ROWS, SHEET_COLS = 50_000, 1024


class BodyLimit:
    """Bound actual streamed bytes, including requests without Content-Length."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = MAX_BODY if scope["path"] in ("/api/parse", "/api/xbrl", "/api/company/shareholding/files", "/api/company/governance/files", "/api/company/segments/files") else MAX_JSON
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > limit:
                return await JSONResponse({"detail": "Request is too large."}, status_code=413)(scope, receive, send)
            if not message.get("more_body"):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def _bounded(company, filings=(), notes=None, track=()):
    if len(company.hist) > 30 or len(company.pl_only or []) > 30:
        raise HTTPException(422, "The shared app accepts up to 30 reported years.")
    if company.quarters and len(company.quarters.dates) > 80:
        raise HTTPException(422, "The shared app accepts up to 80 reported quarters.")
    if len(filings) > 80 or any(len(f.facts) > 5000 for f in filings):
        raise HTTPException(422, "Too many attached filings or facts for one request.")
    if len(notes or {}) > 500 or len(track) > model.MAX_TRACK:
        raise HTTPException(422, "Too many notes or tracked forecasts for one request.")


class DemoRequest(server.ModelRequest):
    """Full client-owned model inputs; saved-document metadata is ignored."""
    @model_validator(mode="after")
    def _limits(self):
        _bounded(self.company, self.filings, self.notes, self.track)
        return self


class CompanyRequest(server.DefaultsRequest):
    @model_validator(mode="after")
    def _limits(self):
        _bounded(self.company, self.filings, self.notes)
        return self


class RestatedRequest(server.RestatedRequest):
    @model_validator(mode="after")
    def _limits(self):
        _bounded(self.company, self.filings, self.notes)
        return self


class DocumentRequest(server.DraftRequest):
    # The visitor owns these sources in browser storage. They are sent only for
    # source checks and are never read from the server's model library.
    page_text: dict[str, list[str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _limits(self):
        _bounded(self.company, self.filings, self.notes)
        if len(self.reports) > 100 or sum(len(p) for p in self.page_text.values()) > 1500:
            raise ValueError("Too many report pages for one request.")
        return self


class GuidanceRequest(DocumentRequest):
    item: dict


class NotesRequest(server.NotesRequest):
    page_text: dict[str, list[str]] = Field(default_factory=dict)

    def pages(self):
        _bounded(self.company, self.filings)
        if self.report.kind != "annual":
            raise HTTPException(422, "Attach an annual report for annual-report note checks.")
        return _pages(self.page_text, self.report)


class NoteDecision(server.NoteDecision):
    page_text: dict[str, list[str]] = Field(default_factory=dict)

    def pages(self):
        if self.report is None:
            raise HTTPException(422, "Attach the source report before approving a note.")
        return NotesRequest(company=self.company, filings=self.filings, report=self.report,
                            page_text=self.page_text).pages()


class PeerMetricsRequest(BaseModel):
    company: server.Company
    valuation: server.Valuation | None = None
    price: FiniteFloat | None = None
    shares: FiniteFloat | None = None
    scenarios: dict | None = None  # the peer's saved scenarios: its base case's next year gives the NTM multiples


class PortfolioRequest(BaseModel):
    portfolio: dict


IMPORT_KEYS = set(model.PL.values()) | set(model.BS.values()) | set(model.CF.values()) | {"cogs"}
IMPORT_REQUIRED = (set(model.PL.values()) | set(model.BS.values())) - {"other_liab", "other_assets"}
IMPORT_UNITS = {"crore": 1.0, "million": 0.1, "lakh": 0.01, "rupees": 0.0000001, "thousand": 0.0001, "billion": 100.0}


class FinancialImportRequest(BaseModel):
    """User-reviewed reported figures, independent of any PDF/Excel layout.

    Amounts in rows use ``unit``. Market price/face value remain rupees per share;
    market share count is always in crore shares, just as elsewhere in the app.
    """
    name: str = Field(min_length=1, max_length=200)
    basis: Literal["consolidated", "standalone"]
    unit: Literal["crore", "million", "lakh", "rupees", "thousand", "billion"]
    dates: list[date] = Field(min_length=2, max_length=30)
    rows: list[dict[str, FiniteFloat | None]] = Field(min_length=2, max_length=30)
    market: server.Market = Field(default_factory=server.Market)
    # An update of a saved company: its earlier years, already in crore and accepted when first saved, so that the
    # new statement's first year is derived against them (capex, cash flow, average-balance ratios).
    history_dates: list[date] = Field(default_factory=list, max_length=30)
    history: list[dict[str, FiniteFloat | None]] = Field(default_factory=list, max_length=30)

    @model_validator(mode="before")
    @classmethod
    def _numbers_not_switches(cls, value):
        if isinstance(value, dict) and isinstance(value.get("rows"), list):
            if any(isinstance(v, bool) for row in value["rows"] if isinstance(row, dict) for v in row.values()):
                raise ValueError("Financial figures must be numbers, not true/false values.")
        return value

    @model_validator(mode="after")
    def _reviewed(self):
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("Enter the company name.")
        if len(self.dates) != len(self.rows):
            raise ValueError("Each reporting date needs one column of financial figures.")
        if any(not 1900 <= value.year <= 2100 for value in self.dates):
            raise ValueError("Reporting years must be between 1900 and 2100.")
        if any(not 330 <= (b - a).days <= 400 for a, b in zip(self.dates, self.dates[1:])):
            raise ValueError("Use distinct annual reporting dates, oldest first; do not mix quarters or duplicate years.")
        for index, row in enumerate(self.rows):
            missing = sorted(k for k in IMPORT_REQUIRED if row.get(k) is None)
            if missing:
                raise ValueError(f"{self.dates[index].isoformat()}: enter reported values for {', '.join(missing)}. Enter zero only when appropriate; blanks are not zero.")
            if set(row) - IMPORT_KEYS:
                raise ValueError(f"Unrecognised financial fields: {', '.join(sorted(set(row) - IMPORT_KEYS))}.")
            if row["revenue"] <= 0 or row["total_assets"] <= 0 or row["total_liab"] <= 0:
                raise ValueError("Revenue, total assets and total equity/liabilities must be positive for each year.")
            for key in ("share_cap", "borrowings", "net_block", "cwip", "investments", "receivables", "inventory", "cash"):
                if row[key] < 0:
                    raise ValueError(f"{key} cannot be negative. Review the sign and statement mapping.")
            if any(abs(v * IMPORT_UNITS[self.unit]) > 1e15 for v in row.values() if v is not None):
                raise ValueError("The figures are too large for this model. Review the printed unit.")
        if len(self.history) != len(self.history_dates) or len(self.history) + len(self.rows) > 30:
            raise ValueError("Each earlier year needs one column of figures, up to 30 years in all.")
        if any(set(row) - IMPORT_KEYS for row in self.history):
            raise ValueError("Unrecognised financial fields in the saved history.")
        if any(row.get(k) is None for row in self.history for k in IMPORT_REQUIRED):  # a saved lender's years have other lines
            raise ValueError("The saved years lack statement lines this import needs. Import every year from the statements instead.")
        if any(not 330 <= (b - a).days <= 400 for a, b in zip(self.history_dates, [*self.history_dates[1:], self.dates[0]][:len(self.history_dates)])):
            raise ValueError("The saved years and the new statement must be consecutive annual years.")
        for key in ("price", "shares", "face_value"):
            if (value := getattr(self.market, key)) is not None and value <= 0:
                raise ValueError(f"Market {key} must be positive or left blank.")
        return self


def _reviewed_company(req: FinancialImportRequest):
    factor = IMPORT_UNITS[req.unit]
    rows, derived = [], set()
    for source in [*req.history, *req.rows]:
        saved = len(rows) < len(req.history)
        row = {key: value * (1 if saved else factor) if value is not None else None for key, value in source.items()}
        for key in (*model.CF.values(), "cogs"):
            row.setdefault(key, None)
        if row.get("other_liab") is None:
            row["other_liab"] = row["total_liab"] - row["share_cap"] - row["reserves"] - row["borrowings"]
            derived.add("other_liab")
        if row.get("other_assets") is None:
            row["other_assets"] = row["total_assets"] - row["net_block"] - row["cwip"] - row["investments"]
            derived.add("other_assets")
        for key in ("other_liab", "other_assets"):
            if not saved and row[key] < -max(1.0, row["total_assets"] * .01):
                raise HTTPException(422, f"The mapped {key.replace('_', ' ')} balance is negative. Review the totals and classifications.")
        rows.append(row)
    dates = [datetime.combine(d, datetime.min.time()) for d in [*req.history_dates, *req.dates]]
    labels = model.labels(dates)
    notes = ["Figures were imported from uploaded financial statements; no live market data was fetched. Source figures and calculated classifications remain available for inspection."]
    if derived:
        notes.append("Other liabilities = total equity/liabilities minus share capital, reserves and borrowings; other assets = total assets minus net block, capital work in progress and investments. These are balancing classifications, not separately reported figures.")
    co = {"name": req.name, "dates": dates, "hist": model._derive(rows), "market": req.market.model_dump(),
          "quarters": None, "source": {"symbol": "", "exchange": "Uploaded statements", "basis": req.basis,
            "fetched_at": datetime.now().isoformat(timespec="seconds"), "price_at": None,
            "years": {year: "Imported financial statement" for year in labels}, "missing": [], "from": "Uploaded financial statements",
            "mismatches": [], "notes": notes, "documents": []}}
    try:
        model._not_lender(co["hist"])
    except model.Lender:
        if not lender.is_lender_export(co["hist"]):
            raise HTTPException(422, "These figures do not fit the industrial or lender model. Insurers need a separate model.")
        if req.basis != "standalone":
            raise HTTPException(422, "The lender model requires standalone statements. Choose standalone financials for a bank or NBFC.")
        co = lender.from_export(co)
    # Reuse the same structural validation used for every model calculation.
    checked = server.Company.model_validate(co)
    return server._company_payload(checked.model_dump()) | {"import_review": {"basis": req.basis, "input_unit": req.unit, "derived_fields": sorted(derived)}}


def _pages(page_text, report):
    pages = page_text.get(report.id)
    if not pages:
        raise HTTPException(422, f"The browser source text for {report.file} is missing; attach it again.")
    if len(pages) > 1500:
        raise HTTPException(422, "Too many source pages for one request.")
    return [(page, page) for page in pages]


def _origins():
    out = [o.strip().rstrip("/") for o in os.environ.get("DEMO_ORIGINS", "").split(",") if o.strip()]
    for origin in out:
        u = urlsplit(origin)
        if u.scheme not in ("https", "http") or not u.netloc or u.path or u.query or u.fragment or "*" in origin or u.username:
            raise ValueError("DEMO_ORIGINS must contain exact http(s) origins, separated by commas.")
    return out


app = FastAPI(title="Stock Model Builder demo", docs_url=None, redoc_url=None, openapi_url=None)
app.add_exception_handler(RequestValidationError, server._invalid)
app.add_middleware(BodyLimit)
app.add_middleware(CORSMiddleware, allow_origins=_origins(), allow_methods=["GET", "POST"],
                   allow_headers=["Content-Type"], expose_headers=["Content-Disposition"], allow_credentials=False)


@app.middleware("http")
async def _private_response(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/api/health")
def health():
    return {"ok": True, "mode": "demo"}


@app.get("/api/sample")
def sample():
    return server.sample()


class ExtractPage(BaseModel):
    page: int = Field(ge=1, le=1000)
    text: str = Field(max_length=20_000)


class ExtractRequest(BaseModel):
    pages: list[ExtractPage] = Field(min_length=1, max_length=pdf_ai.MAX_PAGES)


# ponytail: ~3k tokens of page text a call, so an answer and its one retry fit Groq's free tier (8k tokens a minute);
# raise with a paid plan.
ASK_CHARS = 12_000


class AskPage(BaseModel):
    report: str = Field(pattern=r"^[0-9a-f]{12}$")
    page: int = Field(ge=1, le=1000)
    text: str = Field(min_length=1, max_length=ASK_CHARS)


class AskAnswerRequest(BaseModel):
    """What the browser picked: the question, the company's name, and the best-matching pages of its documents."""
    question: str = Field(min_length=3, max_length=400)
    company: str = Field(min_length=1, max_length=200)
    reports: list[server.Report] = Field(min_length=1, max_length=ai.ASK_PAGES)
    pages: list[AskPage] = Field(min_length=1, max_length=ai.ASK_PAGES)

    @model_validator(mode="after")
    def _limits(self):
        if sum(len(p.text) for p in self.pages) > ASK_CHARS:
            raise ValueError(f"Send at most {ASK_CHARS:,} characters of page text.")
        known = {r.id: r.pages for r in self.reports}
        if any(p.report not in known or p.page > known[p.report] for p in self.pages):
            raise ValueError("Each page must belong to one of the documents sent.")
        if len({(p.report, p.page) for p in self.pages}) < len(self.pages):
            raise ValueError("A page was sent twice.")
        return self


def _client(request):
    return (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "?")


@app.get("/api/import/ai")
def import_ai():
    return {"available": pdf_ai.available()}


@app.post("/api/import/extract")
def import_extract(req: ExtractRequest, request: Request):
    """Statement figures proposed by an LLM from the selected pages' text, kept only where the quoted line is on the
    page and prints the number. The browser still asks the user to review every figure before a model is built."""
    if not pdf_ai.available():
        raise HTTPException(503, "AI extraction is not configured on this site.")
    if not pdf_ai.allow(_client(request)):
        raise HTTPException(429, "Too many AI extractions from this connection. Wait a few minutes and try again.")
    pages = [(p.page, p.text) for p in req.pages]
    try:
        proposal = pdf_ai.ask(pages)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    return pdf_ai.verify(proposal, pages)


@app.post("/api/ask/answer")
def ask_answer(req: AskAnswerRequest, request: Request):
    """Ask the filings on the shared site. The browser ranks its own documents' pages and sends the best ones; the
    model answers from those only, and the local app's rules check every quote and number (server.answer_pages, one
    retry). Nothing is kept here: the browser saves the answer. No driver proposal: that needs the full model."""
    if not pdf_ai.available():
        raise HTTPException(503, "AI answers are not configured on this site.")
    if not pdf_ai.allow("ask:" + _client(request), limit=int(os.environ.get("AI_ASK_LIMIT", "10"))):
        raise HTTPException(429, "Too many questions from this connection. Wait a few minutes and try again.")
    labels = {r.id: f"D{i + 1}" for i, r in enumerate(req.reports)}
    docs = {labels[r.id]: (r, {}) for r in req.reports}
    for p in req.pages:
        docs[labels[p.report]][1][p.page - 1] = (p.text, p.text)  # only the sent pages: the checks read nothing else
    picks = [(0, labels[p.report], p.page) for p in req.pages]
    hits = [{"report": p.report, "file": docs[lb][0].file, "year": docs[lb][0].year, "kind": docs[lb][0].kind,
             "date": getattr(docs[lb][0], "date", None), "page": n} for (_, lb, n), p in zip(picks, req.pages)]
    return server.answer_pages(req.company, " ".join(req.question.split()), docs, picks, hits)[0]


@app.post("/api/import/financials")
def import_financials(req: FinancialImportRequest):
    """Build a model only from figures explicitly confirmed in the import review."""
    try:
        return _reviewed_company(req)
    except HTTPException:
        raise
    except (ValueError, ValidationError, OverflowError) as exc:
        raise HTTPException(422, str(exc))


def _parse(data, name=None, overrides=None, saved=None):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as workbook:
            members = workbook.infolist()
            if len(members) > 1000 or sum(i.file_size for i in members) > MAX_EXPANDED:
                raise HTTPException(413, "That workbook expands beyond the demo limit. Use a smaller financials export.")
            # Sparse worksheets can declare billions of blank cells despite tiny
            # ZIP members. Bound both declared dimensions and explicit cells/rows
            # before openpyxl iterates the sheet's rectangular extent.
            for member in members:
                if not (member.filename.startswith("xl/worksheets/") and member.filename.endswith(".xml")):
                    continue
                with workbook.open(member) as sheet:
                    for _, element in ET.iterparse(sheet, events=("end",)):
                        tag = element.tag.rsplit("}", 1)[-1]
                        if tag == "dimension" and element.get("ref"):
                            _, _, col, row = range_boundaries(element.get("ref"))
                            if col is None or row is None or col > SHEET_COLS or row > SHEET_ROWS:
                                raise HTTPException(413, "The workbook has too many rows or columns for the demo.")
                        elif tag == "row" and int(element.get("r", "0")) > SHEET_ROWS:
                            raise HTTPException(413, "The workbook has too many rows for the demo.")
                        elif tag == "c" and element.get("r"):
                            row, col = coordinate_to_tuple(element.get("r"))
                            if row > SHEET_ROWS or col > SHEET_COLS:
                                raise HTTPException(413, "The workbook has too many rows or columns for the demo.")
                        element.clear()
        co = model.parse_export(io.BytesIO(data), name=name, overrides=overrides, saved=saved)
        if len(co["hist"]) > 30:
            raise HTTPException(422, "The demo accepts up to 30 reported years.")
        return server._company_payload(co) | {"import_map": co.get("import_map")}
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception:
        raise HTTPException(422, "Couldn't read that workbook. Upload an Excel .xlsx or .xlsm file.")


@app.post("/api/parse")
async def parse(file: UploadFile, overrides: str | None = Form(None), saved: str | None = Form(None)):
    try:
        if not (file.filename or "").lower().endswith((".xlsx", ".xlsm")):  # .xlsm: only stored values are read, never macros
            raise HTTPException(422, "Upload an Excel workbook (.xlsx or .xlsm): a financials export, or your own model with the statements laid out by year.")
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "That workbook is over 4 MB. Use a smaller financials export.")
        fixes, kept = server.workbook_fixes(overrides, saved)
        return await run_in_threadpool(_parse, data, server.upload_name(file.filename), fixes, kept)
    finally:
        await file.close()


@app.post("/api/project")
def project(req: DemoRequest):
    return server.project(req)


@app.post("/api/export")
def export(req: DemoRequest):
    return server.export(req)


@app.post("/api/company")
def company(req: CompanyRequest):
    return req.payload()


@app.post("/api/defaults")
def defaults(req: CompanyRequest):
    return req.payload()["defaults"]


@app.post("/api/restated")
def restated(req: RestatedRequest):
    return server.restated(req)


@app.post("/api/xbrl")
async def xbrl(file: UploadFile, company: str | None = Form(None)):
    try:
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "That filing is over 4 MB.")
        if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
            raise HTTPException(422, "XBRL files with document type declarations are not supported.")
        co = server.Company.model_validate_json(company) if company else None
        if co:
            _bounded(co)
        parsed = await run_in_threadpool(model.parse_xbrl, data, {}, co.model_dump() if co else None)
        return {"id": hashlib.sha1(data).hexdigest()[:12], "file": (file.filename or "filing.xml")[:200], **parsed}
    except HTTPException:
        raise
    except (ValueError, ET.ParseError, ValidationError) as exc:
        raise HTTPException(422, f"Could not read that XBRL filing: {str(exc)[:250]}")
    finally:
        await file.close()


@app.post("/api/track/apply")
def track_apply(req: server.ApplyRequest):
    _bounded(req.doc.company, req.doc.filings, req.doc.notes, req.doc.track)
    _bounded(req.company, req.filings)
    return server.track_apply(req)


@app.post("/api/guidance/evaluate")
def guidance_evaluate(req: DocumentRequest):
    co = req.company.model_dump()
    return {"items": guidance.evaluate(co, req.notes), "metrics": guidance.metrics(co)}


@app.post("/api/guidance/check")
def guidance_check(req: GuidanceRequest):
    return guidance.check(req.item, [r.model_dump() for r in req.reports],
                          lambda r: _pages(req.page_text, server.Report.model_validate(r)),
                          company=req.company.model_dump())


@app.post("/api/assumptions/draft")
def draft(req: DocumentRequest):
    ctx = server._draft_ctx(req)
    return {"proposals": [server._history(k, ctx) for k in ctx["kinds"]], "pages": [],
            "message": "These proposals use the reported-history rule defaults. AI document drafting is not configured on the shared app."}


@app.post("/api/assumptions/check")
def assumptions_check(req: DocumentRequest):
    ctx = server._draft_ctx(req)
    base = {k: v.model_dump() for k, v in req.scenarios.get("base", {}).items()}
    items, ids, out = [], [], {}
    for proposal in req.proposals:
        key = proposal.get("field")
        if proposal.get("kind") != "assumption" or key not in ctx["kinds"]:
            raise HTTPException(422, "That is not an assumption proposal.")
        if proposal.get("from_history"):
            out[proposal.get("id")] = server._history(key, ctx, proposal.get("id"))
            continue
        report = next((r for r in req.reports if r.id == proposal.get("report")), None)
        reply = proposal.get("reply")
        if report is None or not isinstance(reply, dict) or ai._assume_shape([key])({"drivers": [reply]}):
            raise HTTPException(422, "The proposal or its attached source is missing or damaged.")
        items.append((reply, report, [n for n in proposal.get("pages") or [] if isinstance(n, int)], _pages(req.page_text, report)))
        ids.append(proposal.get("id"))
    for pid, checked in zip(ids, server._checked(items, ctx, base)):
        out[pid] = dict(checked, id=pid)
    return {"proposals": [out[p.get("id")] for p in req.proposals]}


@app.post("/api/notes/plan")
def notes_plan(req: NotesRequest):
    return server.notes_plan(req)


@app.post("/api/notes/approve")
def notes_approve(req: NoteDecision):
    return server.notes_approve(req)


@app.post("/api/merger/target")
def merger_target(req: server.MergerTargetRequest):
    _bounded(req.company)
    return server.merger_target(req)


@app.post("/api/montecarlo")
def monte_carlo(req: server.MonteCarloRequest):
    _bounded(req.company, req.filings, req.notes, req.track)
    return server.monte_carlo(req)


app.post("/api/risk/parse")(server.risk_parse)
app.post("/api/ask/statements")(server.ask_statements)
app.post("/api/market/fetch")(server.market_fetch)
app.post("/api/market/search")(server.market_search)


@app.post("/api/market/quotes")
def market_quotes(req: server.QuotesRequest, request: Request):
    if not pdf_ai.allow("quotes:" + _client(request), limit=int(os.environ.get("QUOTES_LIMIT", "20"))):
        raise HTTPException(429, "Too many price refreshes from this connection. Wait a few minutes and try again.")
    return server.market_quotes(req)


@app.post("/api/feeds/today")
def feeds_today(req: server.TodayRequest, request: Request):
    if not pdf_ai.allow("feeds:" + _client(request), limit=int(os.environ.get("FEEDS_LIMIT", "20"))):
        raise HTTPException(429, "Too many refreshes from this connection. Wait a few minutes and try again.")
    return server.feeds_today(req)


@app.post("/api/funds/holders")
async def funds_upload(request: Request, file: UploadFile, companies: str = Form("[]")):
    if not pdf_ai.allow("funds:" + _client(request), limit=int(os.environ.get("FUNDS_LIMIT", "10"))):
        raise HTTPException(429, "Too many uploads from this connection. Wait a few minutes and try again.")
    try:
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "That file is over 4 MB, the online app's limit. Use the app on your computer for larger files.")
        return await run_in_threadpool(server.funds_holders, data, Path(file.filename or "portfolio.xlsx").name, companies)
    finally:
        await file.close()

# Price & market risk: each call goes to Yahoo (ten years, twice) or NSE, so a per-visitor limit like the quotes'
@app.post("/api/market/bands")
def market_bands(req: server.BandsRequest, request: Request):
    _bounded(req.company)
    if not pdf_ai.allow("bands:" + _client(request), limit=int(os.environ.get("BANDS_LIMIT", "20"))):
        raise HTTPException(429, "Too many band charts from this connection. Wait a few minutes and try again.")
    return server.market_bands(req)


@app.post("/api/market/delivery")
def market_delivery(req: server.SymbolRequest, request: Request):
    if not pdf_ai.allow("delivery:" + _client(request), limit=int(os.environ.get("DELIVERY_LIMIT", "20"))):
        raise HTTPException(429, "Too many delivery checks from this connection. Wait a few minutes and try again.")
    return server.market_delivery(req)

@app.post("/api/company/events")
def company_events(req: server.EventsRequest, request: Request):
    """Events & disclosures, a few loads per visitor. Here sources.SITE_API is off: only the exchanges' published feeds
    are read (kept 15 minutes in the scratch folder), and each list NSE's data service would fill links to the exchange."""
    if not pdf_ai.allow("events:" + _client(request), limit=int(os.environ.get("EVENTS_LIMIT", "20"))):
        raise HTTPException(429, "Too many event lookups from this connection. Wait a few minutes and try again.")
    return server.company_events(req)

@app.post("/api/company/shareholding")
def company_shareholding(req: server.ShareholdingRequest, request: Request):
    server._sym(req.symbol)  # a bad symbol is refused before it counts against the limit
    if not pdf_ai.allow("shareholding:" + _client(request), limit=int(os.environ.get("SHAREHOLDING_LIMIT", "10"))):
        raise HTTPException(429, "Too many shareholding requests from this connection. Wait a few minutes and try again.")
    return server.company_shareholding(req)


app.post("/api/company/shareholding/files")(server.company_shareholding_files)  # the visitor's own files, never kept


# Indices: NSE's published daily file, a few files a call (indices.BUDGET), each kept a day in the scratch folder
@app.post("/api/indices")
def indices_today(req: server.IndicesRequest, request: Request):
    if not pdf_ai.allow("indices:" + _client(request), limit=int(os.environ.get("INDICES_LIMIT", "30"))):
        raise HTTPException(429, "Too many index requests from this connection. Wait a few minutes and try again.")
    return server.indices_today(req)


@app.post("/api/indices/history")
def indices_history(req: server.IndexHistoryRequest, request: Request):
    if not pdf_ai.allow("indices:" + _client(request), limit=int(os.environ.get("INDICES_LIMIT", "30"))):
        raise HTTPException(429, "Too many index requests from this connection. Wait a few minutes and try again.")
    return server.indices_history(req)

@app.post("/api/company/governance")
def company_governance(req: server.GovernanceRequest, request: Request):
    """Board & management. Here no exchange list is read, so the answer is quick: links to the filings, and the
    visitor's own files read on /files."""
    server._sym(req.symbol)  # a bad symbol is refused before it counts against the limit
    if not pdf_ai.allow("governance:" + _client(request), limit=int(os.environ.get("GOVERNANCE_LIMIT", "10"))):
        raise HTTPException(429, "Too many board and management requests from this connection. Wait a few minutes and try again.")
    return server.company_governance(req)


app.post("/api/company/governance/files")(server.company_governance_files)  # the visitor's own files, never kept

@app.post("/api/company/segments")
def company_segments(req: server.SegmentsRequest, request: Request):
    """Segment results: here NSE's list isn't read (sources.SITE_API is off), so the page says to add files; links the
    visitor gives to results XBRL files on NSE's archive are fetched when asked, a few per visitor."""
    server._sym(req.symbol)  # a bad symbol is refused before it counts against the limit
    if not pdf_ai.allow("segments:" + _client(request), limit=int(os.environ.get("SEGMENTS_LIMIT", "10"))):
        raise HTTPException(429, "Too many segment requests from this connection. Wait a few minutes and try again.")
    return server.company_segments(req)


app.post("/api/company/segments/files")(server.company_segments_files)  # the visitor's own files, never kept

@app.post("/api/company/ratings")
def company_ratings(req: server.RatingsRequest, request: Request):
    """Credit ratings, a few loads per visitor. Here only the exchanges' published feeds are read (today's filings),
    each linked; a letter is a published file on the exchange's archive, read when asked, never stored in bulk."""
    server._sym(req.symbol)  # a bad symbol is refused before it counts against the limit
    if not pdf_ai.allow("ratings:" + _client(request), limit=int(os.environ.get("RATINGS_LIMIT", "20"))):
        raise HTTPException(429, "Too many rating lookups from this connection. Wait a few minutes and try again.")
    return server.company_ratings(req)


app.post("/api/peers/yahoo")(server.peers_yahoo)
app.post("/api/merger/target/yahoo")(server.merger_target_yahoo)
app.post("/api/peers/similar")(server.peers_similar)
app.post("/api/risk/portfolio")(server.risk_portfolio)
app.post("/api/fund")(server.fund_returns)


@app.post("/api/peers/metrics")
def peer_metrics(req: PeerMetricsRequest):
    _bounded(req.company)
    market = req.company.market
    price = req.price if req.price is not None else req.valuation.price if req.valuation and req.valuation.price is not None else market.price
    shares = req.shares if req.shares is not None else req.valuation.shares if req.valuation and req.valuation.shares is not None else market.shares
    eng = lender if req.company.kind == "lender" else model
    ntm = None
    if req.scenarios and eng is model:
        try:  # the peer's own base case, one year ahead; an unusable saved forecast just leaves NTM out
            ntm = server.ModelRequest(company=req.company, scenarios=req.scenarios, n=1).projection()[3]["base"][0]
        except (ValueError, HTTPException):
            ntm = None
    extra = {"ntm": ntm} if eng is model else {}
    return {"name": req.company.name, "year": model.labels(req.company.dates)[-1], "price": price,
            "source": "Uploaded workbook in your browser", "metrics": eng.peer_metrics(req.company.hist, price, shares, **extra)}


@app.post("/api/portfolio/export")
def portfolio_export(req: PortfolioRequest):
    p = req.portfolio
    if not isinstance(p.get("holdings"), list) or len(p["holdings"]) > 500:
        raise HTTPException(422, "A portfolio export needs a list of holdings, at most 500.")
    try:
        content = server.portfolio_excel(p)
    except (ValueError, TypeError, KeyError, ZeroDivisionError, OverflowError):
        raise HTTPException(422, "The portfolio snapshot is incomplete or invalid; reload Portfolio before exporting.")
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="Portfolio.xlsx"'})
