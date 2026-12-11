"""Run: uv run uvicorn backend.server:app  (serves the API and the built web/dist front end)."""
import contextlib
import csv
import hashlib
import io
import json
import math
import mimetypes
import statistics
import os
import re
import tempfile
import threading
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import unquote, urlsplit

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, FiniteFloat, ValidationError, model_serializer, model_validator

from backend import ai
from backend import lender
from backend import insurer
from backend import deals
from backend import fund
from backend import lbo
from backend import merger
from backend import montecarlo
from backend import qoe
from backend import risk
from backend import feeds
from backend import funds
from backend import workbook
from backend import yahoo
from backend import scores
from backend import sotp
from backend import technicals
from backend import tables
from backend import model
from backend import sources
from backend import guidance
from backend import events
from backend import sec

try:  # optional local source of older years (not in this repo)
    from handoff import local_source
except Exception:  # noqa: BLE001  ponytail: optional; a broken one is skipped and never blocks the server starting
    local_source = None

MAX_UPLOAD = 5 * 1024 * 1024  # Excel exports are ~50 KB
MAX_SAVE = 512 * 1024  # a saved model document is ~10-20 KB
MODELS = Path(__file__).resolve().parents[1] / "models"  # the local library, gitignored
MAPPINGS = "mappings.json"  # approved XBRL tag -> std key, at the library root (list_models only reads */*.json)
FILINGS = "_filings"  # the XBRL files as uploaded, <id>.xml, re-read when a mapping is approved ("_": never a slug)
FILING_ID = re.compile(r"[0-9a-f]{12}")
REPORTS = "_reports"  # annual-report PDFs as page text, <id>.json (ai.pdf_pages); the PDF itself isn't kept
MAX_PDF = 60 * 1024 * 1024  # annual reports run 5-30 MB
MAX_ASK = 80  # unmapped tags sent to the LLM per proposal round; a results filing has ~10-50
MODEL_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*/\d{4}-\d{2}-\d{2}(?:-\d{4})?")  # <slug>/<YYYY-MM-DD>[-<HHMM> kept copy]
app = FastAPI()


@app.middleware("http")
async def _same_origin(request: Request, call_next):
    """Only this app's own pages may change the library: a page on another site can send a form or text/plain POST
    to localhost without a CORS preflight, and the browser would carry it out."""
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if request.headers.get("sec-fetch-site") == "cross-site" or (
                origin and urlsplit(origin).netloc != request.headers.get("host")):
            return JSONResponse({"detail": "Requests from other sites aren't accepted."}, status_code=403)
    # ponytail: no Host allow-list, so DNS rebinding isn't blocked; add one if the app ever listens beyond localhost
    return await call_next(request)


@app.exception_handler(RequestValidationError)
def _invalid(_, exc):
    # the default handler echoes inputs back, and a NaN among them can't be JSON-encoded
    # a whole-request check (no field) reads as its own sentence, without pydantic's "Value error, " prefix
    msgs = "; ".join(": ".join(x for x in ('.'.join(map(str, e['loc'][1:])), e['msg'].removeprefix("Value error, ")) if x)
                     for e in exc.errors())
    return JSONResponse({"detail": f"Invalid request: {msgs}"}, status_code=422)


@app.exception_handler(OSError)
def _disk(_, exc):
    # library reads and writes (full disk, read-only folder): say what failed instead of a bare 500
    return JSONResponse({"detail": f"Couldn't read or write the models folder: {exc.strerror or exc}."},
                        status_code=500)


# The import's old name in documents saved before it was named plainly; loading one shows today's words (no version
# bump). ponytail: split so the source never spells the name; only ever matched, never shown
OLD = "Scre" + "ener"
OLD_WORDS = ((f"{OLD}.in export", "Excel export"), (f"{OLD} export", "Excel export"), (f"{OLD} upload", "Excel upload"),
             (f"{OLD}'s", "the export's"), (f"{OLD}’s", "the export’s"), (OLD, "the export"))


def _unbrand(x):
    """Old wording in app-written words (source, checks, tie labels) -> today's; the old key (OLD lower-case) -> "export"."""
    if isinstance(x, str):
        if x == OLD:
            return model.EXPORT
        for a, b in OLD_WORDS:
            x = x.replace(a, b)
        return x
    if isinstance(x, list):
        return [_unbrand(v) for v in x]
    if isinstance(x, dict):
        return {("export" if k == OLD.lower() else k): _unbrand(v) for k, v in x.items()}
    return x


def _fix(x, *keys):
    """x with _unbrand applied to these keys, when x is a dict."""
    return {**x, **{k: _unbrand(x[k]) for k in keys if k in x}} if isinstance(x, dict) else x


REQUIRED = [*model.PL.values(), *model.BS.values(), "ebitda", "other_ca"]  # always numbers from parse_export


class Market(BaseModel):
    """Share price (Rs) and count (crore) from the export; null when the export left it out."""
    price: FiniteFloat | None = None
    shares: FiniteFloat | None = None
    price_hist: list[FiniteFloat | None] = []
    shares_hist: list[FiniteFloat | None] = []
    face_value: FiniteFloat | None = None  # Rs a share (META); saved before 4.4 = none, so no share-count check


class Quarters(BaseModel):
    """The export's Quarters block (model.QUARTERS keys), one value or null per quarter."""
    dates: list[datetime]
    rows: dict[str, list[FiniteFloat | None]]

    @model_validator(mode="after")
    def _lengths(self):
        if any(len(v) != len(self.dates) for v in self.rows.values()):
            raise ValueError("quarters need one value per quarter date in every row")
        return self


class AnalystForecast(BaseModel):
    """An imported workbook's own forecast years (workbook._forecast): the Analyst case. Lines in Rs crore, a line the
    workbook doesn't forecast absent."""
    dates: list[datetime] = Field(min_length=1, max_length=model.ANALYST_MAX)
    lines: list[dict[Literal[*workbook.FORECAST], FiniteFloat]]

    @model_validator(mode="after")
    def _one_per_year(self):
        if len(self.lines) != len(self.dates) or any("revenue" not in r for r in self.lines):
            raise ValueError("the analyst's forecast needs one set of lines, with revenue, per year")
        return self


class Company(BaseModel):
    name: str
    dates: list[datetime]
    hist: list[dict[str, FiniteFloat | None]]  # NaN or Infinity in any line (cfo, cogs...) would reach the JSON answer
    market: Market = Market()  # version-3 documents saved before 2.1 have none
    quarters: Quarters | None = None  # none in the export (Milky Mist), or saved before 3.5
    # older years whose filings carry a P&L but no balance sheet (model.pl_only): Statements and the revenue track
    # record only, never a default or the projection. None = none (or saved before they were read)
    pl_only: list[dict[str, FiniteFloat | str | None]] | None = None
    # fetched by ticker (5.1): {symbol, exchange, basis, fetched_at, price_at, industry, years {FY2024: "NSE filing" |
    # "Excel export"}, missing, mismatches, notes, documents}; words and dates only, no number reads it. None = an upload
    source: dict | None = None
    kind: Literal["lender"] | None = None  # 6.1: a bank or NBFC (lender.py's lines and engine); None = everyone else
    analyst: AnalystForecast | None = None  # an imported workbook's forecast years (the Analyst case); None = none
    # amounts' currency and unit: "USD" = US$ million and million shares (a US company, sec.py); None = Rs crore
    currency: Literal["USD"] | None = None

    @model_validator(mode="before")
    @classmethod
    def _old_source(cls, d):
        return {**d, "source": _unbrand(d["source"])} if isinstance(d, dict) and d.get("source") else d

    @model_serializer(mode="wrap")
    def _no_empty_pl(self, handler):
        """A company without P&L-only years saves exactly as before they were read."""
        d = handler(self)
        for k in ("pl_only", "kind", "analyst", "currency"):  # saved exactly as before unless it has them
            if d.get(k) is None:
                d.pop(k, None)
        return d

    @model_validator(mode="after")
    def _years(self):
        """Every endpoint and the library go through here, so a hand-made or damaged company is a 422."""
        if len(self.hist) < 2 or len(self.dates) != len(self.hist):
            raise ValueError("company needs at least two reported years, with one date per year")
        for i, row in enumerate(self.hist):
            bad = [k for k in (book(self).REQUIRED if self.kind else REQUIRED)
                   if not isinstance(row.get(k), float) or not math.isfinite(row[k])]
            if bad:
                raise ValueError(f"company.hist[{i}] is missing numbers for {', '.join(bad)}")
        return self


class DriverPath(BaseModel):
    start: FiniteFloat
    end: FiniteFloat | None = None  # None = flat; else a straight fade from start to end over the projection
    # one value per projected year (the Analyst case copied into a case); wins over start/end, which then hold its
    # first and last values for every view that reads them; years beyond it keep its last value
    path: list[FiniteFloat] | None = Field(None, min_length=1, max_length=model.ANALYST_MAX)

    @model_serializer(mode="wrap")
    def _no_empty_path(self, handler):
        d = handler(self)
        if d.get("path") is None:
            d.pop("path", None)  # saved exactly as before per-year paths
        return d


Scenario = Literal["base", "bull", "bear"]
V = model.VALUATION


class Valuation(BaseModel):
    """DCF inputs (model.VALUATION). kd None = base scenario's interest rate; price/shares None = market data."""
    rf: FiniteFloat = V["rf"]
    erp: FiniteFloat = V["erp"]
    beta: FiniteFloat = V["beta"]
    kd: FiniteFloat | None = V["kd"]
    g: FiniteFloat = V["g"]
    mid_year: bool = V["mid_year"]
    wacc_override: FiniteFloat | None = V["wacc_override"]
    price: FiniteFloat | None = Field(V["price"], gt=0)
    shares: FiniteFloat | None = Field(V["shares"], gt=0)


class Check(BaseModel):
    name: str
    pass_: bool | None = Field(alias="pass")  # None = nothing to compare with (a note)
    detail: str
    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class Filing(BaseModel):
    """An attached XBRL filing (model.parse_xbrl plus id and file name). Read by rules; an annual one that ties to
    the export adds payables, leases and cash-flow capex to its year (model.upgrade)."""
    id: str
    file: str
    kind: Literal["quarter", "half", "annual", "other"]
    company: str | None = None
    period_start: str | None = None
    period_end: str | None
    consolidated: bool | None = None
    facts: dict[str, FiniteFloat]
    unmapped: list[dict] = []
    checks: list[Check] = []
    model_config = ConfigDict(extra="allow")  # keep unknown keys from older saves instead of dropping them on save

    @model_validator(mode="before")
    @classmethod
    def _old_checks(cls, d):
        return _fix(d, "checks")


class Report(BaseModel):
    """An attached PDF: its page text is in models/_reports/<id>.json; `year` is the label it was attached for (FY2020).
    `kind` (4.2): an annual report (notes, flags, one-offs read only these), or a call transcript or investor
    presentation (read only to draft assumptions); saved before 4.2 = annual."""
    id: str = Field(pattern=r"^[0-9a-f]{12}$")
    file: str
    year: str
    pages: int
    kind: Literal["annual", "transcript", "presentation", "statements"] = "annual"  # statements: the model's own (statement_pages)
    model_config = ConfigDict(extra="allow")  # keep unknown keys from older saves instead of dropping them on save


class PeerRow(BaseModel):
    """One peer's comparison measures (model.peer_metrics), read from its NSE filings by rules when you compared; or
    why it couldn't be read (error)."""
    symbol: str = Field(pattern=r"^[A-Z0-9&-]{1,20}(\.(NS|BO))?$")  # NSE symbol, or a Yahoo ticker (yahoo.py)
    name: str = Field("", max_length=200)
    year: str | None = Field(None, max_length=20)  # its last reported year
    price: FiniteFloat | None = None
    at: str | None = Field(None, max_length=40)  # when its price was read
    source: str | None = Field(None, max_length=300)  # which years came from where, in words
    metrics: dict[str, FiniteFloat | None] | None = None
    error: str | None = Field(None, max_length=500)


class Peers(BaseModel):
    """5.2: the peer set. Rules list candidates, the AI's picks are a proposal (checked by rules), you tick and approve
    them (chosen, approved_at), and rules read each one's numbers (rows). Saved in the document; no version change
    (older documents simply have none)."""
    symbol: str | None = Field(None, pattern=r"^[A-Z0-9&-]{1,20}$")  # this company's NSE symbol, for the candidates
    candidates: list[dict] = Field([], max_length=40)  # words and sizes, as rules found them
    proposal: dict | None = None  # {picks [{symbol, name, reason, basis, checks, pass}], checks, basis, made_at, ai}
    chosen: list[str] = Field([], max_length=12)
    approved_at: str | None = None
    rows: list[PeerRow] = Field([], max_length=12)


NEW_DRIVERS = ("cogs_pct", "dpo")  # added in 3.4; scenarios saved before lack them


class Precedent(BaseModel):
    """A precedent transaction typed by the user (deals.precedents); amounts in Rs crore, stake and premium as fractions."""
    name: str = Field("", max_length=200)  # the deal, e.g. "Acquirer / Target"
    date: str | None = Field(None, max_length=20)
    ev: FiniteFloat | None = Field(None, gt=0)  # enterprise value paid for the stake
    revenue: FiniteFloat | None = Field(None, gt=0)
    ebitda: FiniteFloat | None = None
    stake: FiniteFloat | None = Field(None, gt=0, le=1)  # share bought; None = 100%
    premium: FiniteFloat | None = Field(None, gt=-1, le=10)  # over the undisturbed price
    source: str | None = Field(None, max_length=300)


class DealMarket(BaseModel):
    low52: FiniteFloat | None = Field(None, gt=0)
    high52: FiniteFloat | None = Field(None, gt=0)
    target_de: FiniteFloat | None = Field(None, ge=0, le=10)  # debt / equity to relever the observed beta at (risk.py)
    symbol: str | None = Field(None, max_length=30)  # the Yahoo ticker the prices came from (yahoo.py)
    as_of: str | None = Field(None, max_length=10)


def _day(d):
    """A YYYY-MM-DD string that is a real calendar day: the pattern alone lets 2024-02-30 through to the date maths."""
    try:
        datetime.strptime(d, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"{d!r} isn't a calendar date (YYYY-MM-DD)") from None
    return d


Day = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$"), AfterValidator(_day)]


class PriceSeries(BaseModel):
    """Daily closes typed in by CSV (risk.parse_csv), optionally with the index's on the same dates."""
    dates: list[Day] = Field(max_length=risk.MAX_ROWS)
    close: list[FiniteFloat] = Field(max_length=risk.MAX_ROWS)
    index: list[FiniteFloat | None] = Field(max_length=risk.MAX_ROWS)
    volume: list[FiniteFloat | None] | None = Field(None, max_length=risk.MAX_ROWS)  # shares traded a day (Yahoo); a CSV has none

    @model_validator(mode="after")
    def _same_length(self):
        if not (len(self.dates) == len(self.close) == len(self.index)) or self.volume is not None and len(self.volume) != len(self.dates):
            raise ValueError("dates, close, index and volume must be the same length")
        if any(not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) for d in self.dates) or any(c <= 0 for c in self.close):
            raise ValueError("dates must be YYYY-MM-DD and closes positive")
        return self


class Tranche(BaseModel):
    """One LBO debt tranche (lbo.DEFAULT_TRANCHES): size in x entry EBITDA, rate, yearly amortisation of the original."""
    name: str = Field(max_length=60)
    multiple: FiniteFloat = Field(gt=0, le=20)
    rate: FiniteFloat = Field(ge=0, le=1)
    amort: FiniteFloat = Field(ge=0, le=1)
    sweep: bool = True
    pik: bool = False


class LboInputs(BaseModel):
    """LBO terms (lbo.DEFAULTS); None = the default."""
    entry_multiple: FiniteFloat | None = Field(None, gt=0, le=200)
    exit_multiple: FiniteFloat | None = Field(None, gt=0, le=200)
    years: int | None = Field(None, ge=1, le=15)
    fees: FiniteFloat | None = Field(None, ge=0, le=0.2)
    financing_fees: FiniteFloat | None = Field(None, ge=0, le=0.2)
    min_cash: FiniteFloat | None = Field(None, ge=0)
    sweep: FiniteFloat | None = Field(None, ge=0, le=1)
    revolver_rate: FiniteFloat | None = Field(None, ge=0, le=1)
    max_leverage: FiniteFloat | None = Field(None, gt=0, le=50)
    min_cover: FiniteFloat | None = Field(None, gt=0, le=50)
    tranches: list[Tranche] | None = Field(None, max_length=6)


class MergerTarget(BaseModel):
    """The target's numbers captured when it was chosen (merger.target_snapshot)."""
    name: str = Field(max_length=200)
    pat: list[FiniteFloat] = Field(max_length=merger.YEARS)
    ebitda: list[FiniteFloat] = Field(max_length=merger.YEARS)
    shares: FiniteFloat | None = Field(None, gt=0)
    price: FiniteFloat | None = Field(None, gt=0)
    book: FiniteFloat
    net_debt: FiniteFloat
    ebitda_last: FiniteFloat | None = None
    basis: str | None = Field(None, max_length=200)  # where a target by ticker came from (merger_target_yahoo)


class MergerInputs(BaseModel):
    """Merger terms (merger.DEFAULTS); None = the default."""
    target: MergerTarget | None = None
    premium: FiniteFloat | None = Field(None, gt=-1, le=5)
    stake: FiniteFloat | None = Field(None, gt=0, le=1)
    stock: FiniteFloat | None = Field(None, ge=0, le=1)
    cash_used: FiniteFloat | None = Field(None, ge=0)
    debt_rate: FiniteFloat | None = Field(None, ge=0, le=1)
    cash_yield: FiniteFloat | None = Field(None, ge=0, le=1)
    synergies: FiniteFloat | None = None
    integration: FiniteFloat | None = Field(None, ge=0)
    fees: FiniteFloat | None = Field(None, ge=0, le=0.2)
    intangibles: FiniteFloat | None = Field(None, ge=0, le=1)
    amort_years: int | None = Field(None, ge=1, le=50)
    tax: FiniteFloat | None = Field(None, ge=0, lt=1)


class SotpPart(BaseModel):
    name: str = Field("", max_length=120)
    kind: Literal["segment", "listed", "other"] = "segment"
    ebitda: FiniteFloat | None = None
    multiple: FiniteFloat | None = Field(None, ge=0, le=200)
    value: FiniteFloat | None = None
    source: str | None = Field(None, max_length=300)


class Sotp(BaseModel):
    parts: list[SotpPart] = Field([], max_length=sotp.MAX_PARTS)
    holdco_discount: FiniteFloat = Field(0.2, ge=0, lt=1)


class QoeItem(BaseModel):
    label: str = Field("", max_length=200)
    amount: FiniteFloat | None = None
    source: str | None = Field(None, max_length=300)


class Qoe(BaseModel):
    adjustments: list[QoeItem] = Field([], max_length=qoe.MAX_ITEMS)
    debt_like: list[QoeItem] = Field([], max_length=qoe.MAX_ITEMS)


class Deals(BaseModel):
    """Deal inputs saved with the model (docs/DEALS_PLAN.md); optional, so older documents need no version change."""
    lbo: LboInputs | None = None
    merger: MergerInputs | None = None
    sotp: Sotp | None = None
    qoe: Qoe | None = None
    prices: PriceSeries | None = None
    precedents: list[Precedent] = Field([], max_length=deals.MAX_PRECEDENTS)
    exit_multiple: FiniteFloat | None = Field(None, gt=0, le=200)  # None = the peers' (or own historical) median
    market: DealMarket = DealMarket()


# Driver values that make the statements impossible, refused with a 422 naming the scenario and driver:
# key -> (low, high, why). A path is checked at its start and end (the years between lie on the line). Wider than
# ai.BOUNDS (what a document may plausibly say) and than every rule default.
LIMITS = model.LIMITS
LENDER_LIMITS = {"adv_growth": (-1.0, None, "advances would turn negative"), "tax_rate": LIMITS["tax_rate"], "payout": LIMITS["payout"],
                 "adv_assets": (None, 1.0, "advances are part of total assets, so other assets would turn negative")}


def book(co):
    """The template a bank, NBFC or insurer runs on (Company.kind "lender"): insurer.LIFE or insurer.GENERAL for an
    insurer's years (they carry premiums), else lender.py. Each has lender.py's names: DRIVERS, project, valuation..."""
    return insurer.engine(co["hist"] if isinstance(co, dict) else co.hist) or lender


def _limit_error(s, a, eng):
    """The first driver in scenario s's paths a ({key: DriverPath}) outside LIMITS, as an analyst-readable message.
    eng: the financial template (book) or None for the operating model."""
    labels = {k: label for k, label, _ in (eng.DRIVERS if eng else model.DRIVERS)}
    for k, (lo, hi, why) in ((LENDER_LIMITS if eng is lender else eng.LIMITS) if eng else LIMITS).items():
        p = a.get(k)
        years = [(f"forecast year {t + 1}", x) for t, x in enumerate(p.path)] if p and p.path else []
        for when, x in (("first forecast year", p and p.start), ("last forecast year", p and p.end), *years):
            if x is None or (lo is None or x >= lo) and (hi is None or x <= hi):
                continue
            where = f" in the {when}" if p.end is not None or p.path else ""
            ok = (f"between {lo:.0%} and {hi:.0%}" if lo is not None and hi is not None
                  else f"of {lo:.0%} or more" if lo is not None else f"of {hi:.0%} or less")
            name = labels[k] if labels[k][:2].isupper() else labels[k][0].lower() + labels[k][1:]  # keep "EBITDA"
            return (f"{s.capitalize()} case: {name} of {x:.1%}{where} isn't possible: {why}. "
                    f"Enter a value {ok}.")
    return None


class ModelRequest(BaseModel):
    """The model document (version 6) minus what the engine ignores (excluded_years, saved_at)."""
    company: Company
    scenarios: dict[Scenario, dict[str, DriverPath]]
    active: Scenario = "base"
    n: int = 5
    valuation: Valuation = Valuation()
    filings: list[Filing] = []
    notes: dict = {}  # "oneoff:FY2020" (3.2b, words), "ar:<topic>:FY2021" (3.3); an approved capex note feeds capex
    # what the note's words are written from besides the numbers (inputs_hash); no number reads them
    excluded_years: list[str] = []
    # where each scenario's driver came from (4.2): {scenario: {driver: accepted proposal id | "history" | "manual"}};
    # a driver missing here is the rule default or an edit made before 4.2
    assumption_sources: dict[Scenario, dict[str, str]] = {}
    # AI explanations of forensic flags (4.3), one per flag key, rebuilt by the client from the approved flag_note
    # proposals: {key, year, proposal, summary, file, page, quote, from_numbers, ai}. Words only: no number reads them
    flag_notes: list[dict] = []
    peers: Peers | None = None  # 5.2; the table is rebuilt from rows at today's inputs on every projection and export
    # 5.3, optional (no version bump): the base forecast as it stood each time new annual results came in
    # (model.forecast_record + track_record), oldest first, scored against the actuals on every projection.
    # ponytail: untyped dicts, only ever written by track_record; every reader takes them with .get
    track: list[dict] = Field([], max_length=model.MAX_TRACK)
    # deal inputs (deals.py), kept raw and validated by deal_inputs(): an out-of-range deal input then costs only the
    # deal outputs, never the whole model
    deals: dict | None = None

    def deal_inputs(self):
        """(Deals, None), or Deals without the sections that failed validation and why: each section (LBO, merger,
        precedents...) is checked on its own, so one out-of-range input leaves out only its own section."""
        if not self.deals:
            return Deals(), None
        kept, errors = {}, []
        for key, value in self.deals.items():
            if key not in Deals.model_fields:
                continue
            try:
                kept[key] = getattr(Deals.model_validate({key: value}), key)
            except ValidationError as e:
                err = e.errors()[0]
                errors.append(f"{' > '.join(str(x) for x in err.get('loc', ()))}: {err.get('msg', 'invalid').removeprefix('Value error, ')}")
        why = None if not errors else (f"A deal input is out of range ({'; '.join(errors[:3])}). Correct it on its Deals page; "
                                       "the other deal results are shown without that section.")
        return Deals(**kept), why

    @model_validator(mode="before")
    @classmethod
    def _old_words(cls, d):
        """Old wording in the proposals' checks and in tie labels (_unbrand); quotes and AI-written words stay."""
        if not isinstance(d, dict):
            return d
        d = dict(d)
        if isinstance(d.get("notes"), dict):
            d["notes"] = {k: _fix(v, "against") for k, v in d["notes"].items()}
        if isinstance(d.get("proposals"), list):
            d["proposals"] = [_fix(q, "checks") | ({"value": _fix(q["value"], "against")} if "value" in q else {})
                              if isinstance(q, dict) else q for q in d["proposals"]]
        return d

    @model_validator(mode="after")
    def _new_drivers(self):
        """Scenarios saved before 3.4 get COGS % revenue at its default (0 for them: their company has no COGS
        line, so inventory days stay on revenue) and payable days at 0: their other-liabilities % still includes
        payables, so a default would count them twice. Their numbers stay exactly as they were."""
        if self.company.kind or all(k in a for a in self.scenarios.values() for k in NEW_DRIVERS):
            return self
        d = model.default_assumptions(self.upgraded()["hist"])
        for a in self.scenarios.values():
            a.setdefault("cogs_pct", DriverPath(start=d["cogs_pct"]))
            a.setdefault("dpo", DriverPath(start=0.0))
        return self

    def upgraded(self):
        """The company with what the attached filings and approved capex notes add (model.upgrade), as the engine uses it.
        A lender's filings are its years already: only approved asset-quality notes add (lender.with_ar). A life
        insurer's years take the EV and VNB you typed or approved (insurer.with_kpis); each is a no-op for the other."""
        if self.company.kind:
            return insurer.with_kpis(lender.with_ar(self.company.model_dump(), self.notes), self.notes)
        return upgraded(self.company.model_dump(), [f.model_dump() for f in self.filings], self.notes)

    @property
    def lender(self):
        return self.company.kind == "lender"

    def args(self):
        if not 1 <= self.n <= 15:
            raise HTTPException(422, "Projection years must be between 1 and 15.")
        if len(self.scenarios) != len(model.SCENARIOS):
            raise HTTPException(422, f"Need all three scenarios: {list(model.SCENARIOS)}")
        for s, a in self.scenarios.items():
            eng = book(self.company) if self.lender else None
            missing = {k for k, _, _ in (eng.DRIVERS if eng else model.DRIVERS)} - a.keys()
            if missing:
                raise HTTPException(422, f"Missing assumptions in {s}: {sorted(missing)}")
            if why := _limit_error(s, a, eng):
                raise HTTPException(422, why)
        sc = {s: {k: v.model_dump() for k, v in a.items()} for s, a in self.scenarios.items()}
        return self.upgraded(), sc, self.n

    def projection(self):
        co, sc, n = self.args()
        run = book(co).project if self.lender else model.project
        out = {}
        for s in model.SCENARIOS:
            try:
                out[s] = run(co["hist"], model.expand(sc[s], n), n)
            except ValueError as e:  # an input the engine can't project (lender.project: advances % assets <= 0)
                raise HTTPException(422, f"{s.capitalize()} case: {e}") from None
        for s, proj in out.items():
            if any(v is not None and not math.isfinite(v) for row in proj for v in row.values()):
                raise HTTPException(422, f"Those {s} assumptions make the numbers too large to project. "
                                         "Try smaller values.")
        return co, sc, n, out

    def analyst_case(self, co, sc):
        """The Analyst case: an imported workbook's own forecast years as drivers (model.analyst_case), projected and
        valued like the three cases (same WACC, discounted from the last reported year). None without one or for a
        lender; {"error"} when its years are no longer ahead of the reported ones."""
        a = co.get("analyst")
        if self.lender or not a:
            return None
        last = co["dates"][-1]
        when = lambda d: datetime.fromisoformat(d) if isinstance(d, str) else d  # noqa: E731
        keep = [(when(d), r) for d, r in zip(a["dates"], a["lines"]) if when(d) > last]
        labels = [model.fy(d, True) for d in (when(d) for d in a["dates"])]
        if not keep or not 330 <= (keep[0][0] - last).days <= 400:
            return {"error": f"The analyst's forecast ({labels[0]}–{labels[-1]}) is for years now reported, so it isn't valued.",
                    "years": labels}
        n = len(keep)
        base = model.expand(sc["base"], n)
        case = model.analyst_case(co["hist"], {"lines": [r for _, r in keep]}, base, LIMITS)
        rows = model.project(co["hist"], case["drivers"], n)
        if any(v is not None and not math.isfinite(v) for row in rows for v in row.values()):
            return {"error": "The analyst's forecast makes the numbers too large to project.", "years": labels}
        v = model.valuation({"analyst": rows}, co["hist"], self.valuation.model_dump(), base, co["market"])
        x = v["scenarios"]["analyst"]
        years = [model.fy(d, True) for d, _ in keep]
        names = {k: label for k, label, _ in model.DRIVERS}
        return {"years": years, "drivers": case["drivers"], "source": case["source"],
                "dropped": [{"key": k, "label": names[k], "year": years[t], "value": val} for k, t, val in case["dropped"]],
                "rows": [{k: r[k] for k in ("revenue", "ebitda", "pat", "fcff", "net_block", "cash")} for r in rows],
                "theirs": [{k: r.get(k) for k in ("revenue", "pat")} for _, r in keep],
                "per_share": x["per_share"], "upside": x["upside"], "ev": x["ev"], "equity": x["equity"],
                "tv_share": x["tv_share"], "error": v["error"] or x["error"], "fix": x["fix"]}

    def peer_table(self, co, ntm=None):
        """The company against its saved peers (model.peer_table) at this model's price and share count; None
        without peers. Rules only: the peers' rows were read when you compared, nothing is fetched here."""
        if not (self.peers and self.peers.rows):
            return None
        m, v = co.get("market") or {}, self.valuation
        eng = book(co) if self.lender else model
        own = {"name": co["name"], "symbol": self.peers.symbol or (co.get("source") or {}).get("symbol"),
               "year": model.labels(co["dates"])[-1],
               "metrics": eng.peer_metrics(co["hist"], v.price or m.get("price"), v.shares or m.get("shares"), **({"ntm": ntm} if eng is model else {}))}
        return model.peer_table(own, [r.model_dump() for r in self.peers.rows], eng.PEERS)

    def dcf(self, co, sc, n, out):
        ex = {s: model.expand(sc[s], n) for s in model.SCENARIOS}
        v = (book(co).valuation(out, co["hist"], self.valuation.model_dump(), co["market"], inputs=ex, note=True)
             if self.lender else
             model.valuation(out, co["hist"], self.valuation.model_dump(), ex["base"], co["market"], inputs=ex, note=True,
                             ttm_now=model.ttm_after(co)))
        try:  # extreme but finite inputs (shares 1e-320, rates 1e308) can overflow; JSON can't carry inf/NaN
            json.dumps(v, allow_nan=False)
        except ValueError:
            raise HTTPException(422, "Those valuation inputs make the numbers too large to value. Try smaller values.")
        return v


class ModelDoc(ModelRequest):
    """The full model document as saved in the library. Version 3 (before valuation) loads with default inputs;
    versions 3 and 4 load with empty Phase 3 blocks; 3 to 5 with empty Phase 4 blocks."""
    version: Literal[3, 4, 5, 6]
    saved_at: str | None = None
    # ponytail: proposals are untyped dicts {id, kind (mapping | oneoff_note | ar_note | flag_note | assumption), field, value, unit, period,
    # source {file, page, quote, tag}, reasoning, checks [{name, pass, detail}], status (proposed | approved |
    # rejected), ai}; mapping adds "filing", oneoff_note "report"/"from_numbers", ar_note "report"/"pages"/"reply",
    # assumption (4.2) "report"/"pages"/"reply"/"from_history"/"outside" with value {base, bull, bear: {start, end}}.
    # The server re-checks every one it acts on; a pydantic Proposal model if anything but our own client writes them
    proposals: list[dict] = []
    # notes (in ModelRequest): "oneoff:FY2020": {proposal, summary, file, page, quote, from_numbers, ai} (3.2b);
    # "ar:segments:FY2021": {proposal, topic, year, file, rows, total, against, ai} (3.3)
    reports: list[Report] = []  # attached annual reports (3.2b); added within version 5, so it defaults to none
    # Phase 4 (version 6; assumption_sources and flag_notes are in ModelRequest, for the note's inputs hash).
    # ponytail: `note` is an untyped dict (ThesisNote on the client); a pydantic model if anything but our client writes it
    note: dict | None = None  # the thesis and verdict text (4.4): AI-written words with citations
    reviewed_at: str | None = None  # "Mark as reviewed" in the review bar; cleared when you change the model
    # the latest shareholding read, in brief (shareholding.snapshot), for Screens, Compare and the alerts. A fact about
    # the company, not the model: written in place when it is read (keep_holding) and carried into every later save
    holding: dict | None = None

    @model_validator(mode="after")
    def _migrate(self):
        self.version = 6  # v3 -> v4 added "valuation", v4 -> v5 the Phase 3 blocks, v5 -> v6 the Phase 4 ones
        return self


def ar_capex(notes):
    """{year label: Rs crore} from approved annual-report capex notes ("ar:capex:FY2021"); the client keeps notes
    in step with the approved proposals, and the server's rules checked each before approving it."""
    out = {}
    for k, v in (notes or {}).items():
        t = isinstance(v, dict) and v.get("total")
        if k.startswith("ar:capex:") and isinstance(t, (int, float)) and math.isfinite(t) and t >= 0:
            out[k.removeprefix("ar:capex:")] = float(t)
    return out


MOVED_REV = re.compile(r"\s*(?:revenue|turnover|sales|income from operations)", re.I)  # the label starts with it
MOVED_EBITDA = re.compile(r"\s*(?:ebitda|operating profit|profit before (?:depreciation|interest))", re.I)
# the engine takes it out of net block, so a disposal group's total assets or assets held for sale never match
MOVED_ASSETS = re.compile(r"\s*(?:net block|property, plant|fixed assets)", re.I)
MOVED_DEBT = re.compile(r"\s*(?:borrowings|debt|loans)", re.I)


def moved_out(notes, co):
    """The business that left the group, for model.upgrade: {revenue, ebitda (None = at the year's margin), reason,
    from} in Rs crore, or None. Yours ("adj:moved_out", typed with a reason) wins over an approved annual-report note
    ("ar:moved_out:<year>", AI-read, rule-checked); either only for the last reported year, the forecast's base."""
    notes, last = notes or {}, model.labels(co["dates"])[-1]
    m = notes.get("adj:moved_out")
    if isinstance(m, dict) and m.get("year") == last and str(m.get("reason") or "").strip():
        return {"revenue": m.get("revenue"), "ebitda": m.get("ebitda"), "assets": m.get("assets"), "debt": m.get("debt"),
                "reason": str(m["reason"]).strip()[:200], "from": "you"}
    n = notes.get(f"ar:moved_out:{last}")
    rows = n.get("rows") if isinstance(n, dict) else None
    if not rows:
        return None
    rev, ebitda, assets, debt = _moved_rows(rows)
    amt = lambda r: r and r.get("amount")  # noqa: E731
    return {"revenue": rev.get("amount"), "ebitda": amt(ebitda), "assets": amt(assets), "debt": amt(debt),
            "reason": f"{n.get('file') or 'the annual report'} p.{rev.get('page')}, approved", "from": "annual report"}


def _moved_rows(rows):
    """(revenue, EBITDA, assets, borrowings) rows of a business-moved-out note, by their labels (None when not
    given); the first row is the revenue when no label says so."""
    pick = lambda pat: next((r for r in rows if isinstance(r, dict) and pat.match(str(r.get("label") or ""))), None)  # noqa: E731
    return (pick(MOVED_REV) or (rows[0] if rows else None), pick(MOVED_EBITDA), pick(MOVED_ASSETS), pick(MOVED_DEBT))


def upgraded(co, filings=(), notes=None):
    """model.upgrade with what approved notes add: annual-report capex, and a business moved out of the base year."""
    return model.upgrade(co, filings, ar_capex(notes), moved_out(notes, co))


def _lender_payload(co, excluded=(), notes=None):
    """_company_payload for a bank, NBFC or insurer (lender.py, insurer.py): the same keys, its template's content.
    An insurer's says "insurer": "life" | "general"; a life insurer's years carry the EV and VNB from the notes."""
    # "company" stays as parsed (a life insurer's with its EV and VNB, for Statements); the rest reads the years with
    # approved asset-quality notes added (a lender's; nothing for an insurer)
    co = insurer.with_kpis(co, notes)
    eng = book(co)
    labels, h, q = model.labels(co["dates"]), lender.with_ar(co, notes)["hist"], co.get("quarters")
    radar = eng.forensic(h, labels, notes)
    checks = eng.data_checks(co)
    return {
        "kind": "lender", "insurer": insurer.kind_of(h),
        "company": {"name": co["name"], "kind": "lender", "dates": [d.isoformat() for d in co["dates"]], "hist": co["hist"],
                    "market": co.get("market") or Market().model_dump(),
                    "quarters": q and {"dates": [d.isoformat() for d in q["dates"]], "rows": q["rows"]},
                    "source": co.get("source"), "pl_only": None},
        # ponytail: no TTM for a lender (its ratios don't sum); the quarters' annualised NIM, credit cost, cost-to-income
        "ttm": None, "ttm_prev": None, "q_ratios": eng.quarter_ratios(co), "years": labels, "hist": h, "sources": None,
        "ratios": eng.ratios(h),
        "defaults": eng.defaults(h, exclude=set(excluded), labels_=labels), "default_ends": {},
        "default_notes": eng.default_notes(h, exclude=set(excluded), labels_=labels),
        "checks": checks, "share_gap": None, "oneoffs": eng.oneoffs(h, labels),
        "forensic": radar, "rule_checks": model.rule_checks(h, labels, [], checks, notes, radar),
        "key_numbers": eng.key_numbers(h, labels),
        "cagrs": {n: eng.cagrs(h, labels, int(n)) for n in ("3", "5")},
        "valuation": model.VALUATION, "drivers": eng.DRIVERS, "layout": eng.LAYOUT,
    }


def _analyst_json(a):
    """company["analyst"] with ISO dates (the shape AnalystForecast reads back); None when there's none."""
    if not a:
        return None
    return {"dates": [d if isinstance(d, str) else d.isoformat() for d in a["dates"]], "lines": a["lines"]}


def _company_payload(co, excluded=(), filings=(), notes=None):
    """What the dashboard derives from the company. Ratios, defaults and one-offs use the upgraded history (with the
    filings' payables, leases and cash-flow capex); "company" stays as parsed, for the document."""
    if co.get("kind") == "lender":
        return _lender_payload(co, excluded, notes)
    labels, q, up = model.labels(co["dates"]), co.get("quarters"), upgraded(co, filings, notes)
    # P&L-only years still older than the first full year (an export added later covers them instead)
    first = co["dates"][0] if isinstance(co["dates"][0], str) else co["dates"][0].date().isoformat()
    pl = [r for r in co.get("pl_only") or [] if str(r.get("end")) < first[:10]]
    return {
        "company": {"name": co["name"], "dates": [d.isoformat() for d in co["dates"]], "hist": co["hist"],
                    "market": co.get("market") or Market().model_dump(),
                    "quarters": q and {"dates": [d.isoformat() for d in q["dates"]], "rows": q["rows"]},
                    "source": co.get("source"), "pl_only": pl or None, "analyst": _analyst_json(co.get("analyst")),
                    **({"currency": co["currency"]} if co.get("currency") else {})},
        "ttm": model.ttm(q), "ttm_prev": model.ttm(q, 4),  # last four quarters, and the four before them
        "years": labels,
        "hist": up["hist"], "sources": up["sources"],
        "ratios": model.ratios(up["hist"]),
        "defaults": (d := model.default_assumptions(up["hist"], exclude=set(excluded), labels=labels)),
        "default_ends": model.default_ends(up["hist"], d),  # a fast grower's defaults fade (end values), else {}
        "checks": model.data_checks(co),
        "share_gap": model.share_gap(co),  # shares issued since the last balance sheet: Is it cheap? warns beside the value
        "oneoffs": (oneoffs := model.detect_oneoffs(up["hist"], labels)),
        # the note (4.1): rule checks, key numbers against their 3-year median, rolling revenue CAGRs; the forensic
        # radar (4.3) behind most of the rule checks
        "forensic": (radar := model.forensic(up["hist"], labels, notes)),
        "rule_checks": model.rule_checks(up["hist"], labels, oneoffs, model.data_checks(co), notes, radar),
        "key_numbers": model.key_numbers(up["hist"], labels),
        # the revenue track record also reads P&L-only years (cagrs reads revenue alone)
        "cagrs": {n: model.cagrs([*pl, *up["hist"]], [r["year"] for r in pl] + labels, int(n)) for n in ("3", "5")},
        "valuation": sec.VALUATION if co.get("currency") == "USD" else model.VALUATION,  # defaults for a new document
        "drivers": model.DRIVERS,
        "layout": model.LAYOUT,
    }


def upload_name(filename):
    """A company name from an uploaded file's name ("Relaxo Footwears model (2).xlsx" -> "Relaxo Footwears"), for a
    workbook that doesn't name the company itself."""
    stem = re.sub(r"\.(xlsx|xlsm|xls)$", "", Path(filename or "").name, flags=re.I)
    stem = re.sub(r"(\s*\(\d+\))+$|[_-]+", " ", stem)
    stem = re.sub(r"\b(financial )?(model|financials|statements|workbook|final|v\d+)\b", " ", stem, flags=re.I)
    return " ".join(stem.split())[:120] or None


def _scale(x):
    if x not in workbook.SCALES:
        raise ValueError(f"unit factor must be one of {workbook.SCALES}")
    return x


class FixRef(BaseModel):
    ref: str = Field(max_length=300)  # "Balance Sheet!A14": the row's label cell
    label: str = Field(max_length=300)


class LineFix(BaseModel):
    refs: list[FixRef] = Field(default_factory=list, max_length=20)  # [] = the workbook has no such line


class WorkbookFixes(BaseModel):
    """The user's fixes to how an analyst's workbook is read (workbook.read): a line pointed at other rows, a
    statement's unit."""
    model_config = ConfigDict(extra="forbid")
    lines: dict[Literal[*workbook.REVIEW], LineFix] = {}
    scale: dict[Literal["pl", "bs", "cf"], Annotated[float, AfterValidator(_scale)]] = {}


FIXES_MAX = 200  # layouts remembered in a browser


def workbook_fixes(overrides, saved):
    """The /api/parse form fields (JSON text) -> (overrides, saved) for model.parse_export; 422 when malformed."""
    try:
        o = None if not overrides else WorkbookFixes.model_validate_json(overrides).model_dump()
        raw = json.loads(saved) if saved else {}
        if not isinstance(raw, dict) or len(raw) > FIXES_MAX or not all(isinstance(k, str) and re.fullmatch(r"[0-9a-f]{16}", k) for k in raw):
            raise ValueError("saved fixes must map layout fingerprints to fixes")
        return o, {k: WorkbookFixes.model_validate(v).model_dump() for k, v in raw.items()}
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, f"The import fixes sent with the workbook aren't valid: {str(e)[:300]}")


@app.post("/api/parse")
async def parse(file: UploadFile, overrides: str | None = Form(None), saved: str | None = Form(None)):
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "That file is over 5 MB. An Excel export is usually under 100 KB.")
    fixes, kept = workbook_fixes(overrides, saved)
    try:
        co = model.parse_export(io.BytesIO(data), name=upload_name(file.filename), overrides=fixes, saved=kept)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception:  # corrupt / not an xlsx
        raise HTTPException(422, "Couldn't read that file as an Excel workbook. Upload a 10-year "
                                 "financials .xlsx with a 'Data Sheet' tab.")
    restated = restatements(co, MODELS)  # MODELS at call time (tests point it elsewhere)
    carry = restated and restated["carry"]
    if carry:  # the saved model's filings are read again by rules against this file: no AI call
        carry["filings"], _ = reread([Filing.model_validate(f) for f in carry["filings"]], load_mappings(MODELS), co)
    carry = carry or {}
    return _company_payload(co, (), carry.get("filings", ()), carry.get("notes")) | {"restated": restated, "import_map": co.get("import_map")}


def load_mappings(root=None, strict=False):
    """The user's approved tag mappings ({tag: std key}); none when the file is missing. A damaged file reads as none
    for parsing, but `strict` (before writing it) refuses it rather than replace the user's mappings."""
    root = root or MODELS  # read at call time, so a test that sets server.MODELS covers the routes too
    try:
        m = json.loads((root / MAPPINGS).read_bytes())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        m = None
    if not isinstance(m, dict):
        if strict:
            raise HTTPException(409, f"{MAPPINGS} in the models folder is damaged; fix or delete it, then try again.")
        return {}
    return {k: v for k, v in m.items() if isinstance(k, str) and isinstance(v, str)}


def reread(filings, m, co):
    """Each filing read again by rules from its kept raw file, with mappings `m` and ties against `co` -> (filings as
    dicts, files that weren't kept: attached before raw files were, so they need attaching again)."""
    out, missing = [], []
    for f in filings:
        raw = MODELS / FILINGS / f"{f.id}.xml"
        if not FILING_ID.fullmatch(f.id) or not raw.is_file():
            missing.append(f.file)
            out.append(f.model_dump())
            continue
        out.append({**f.model_dump(), **model.parse_xbrl(raw.read_bytes(), mappings=m, company=co)})
    return out, missing


@app.post("/api/xbrl")
async def xbrl(file: UploadFile, company: str | None = Form(None)):
    """Read an XBRL results filing by rules (tie checks against `company`, the open model's company as JSON). The
    client adds the returned filing to its document's `filings`, and autosave stores it."""
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "That file is over 5 MB. A results XBRL filing is usually under 100 KB.")
    try:
        co = Company.model_validate_json(company).model_dump() if company else None
    except ValidationError:
        raise HTTPException(422, "The open model's company data is damaged; reload the model and try again.")
    try:
        f = model.parse_xbrl(data, mappings=load_mappings(MODELS), company=co)
    except ValueError as e:
        raise HTTPException(422, str(e))
    fid = hashlib.sha1(data).hexdigest()[:12]
    _write(MODELS / FILINGS / f"{fid}.xml", data)  # kept to be re-read by rules when a mapping is approved
    return {"id": fid, "file": (file.filename or "filing.xml")[:200], **f}


# ---------- AI-proposed mappings for leftover tags: the LLM proposes, rules check, the user approves ----------

@app.get("/api/ai")
def ai_status():
    return {"available": ai.available(), "message": None if ai.available() else ai.NOT_SET,
            "pdf": ai.pdf_available(), "pdf_message": None if ai.pdf_available() else ai.PDF_MISSING}


class ProposeRequest(BaseModel):
    filing: Filing


@app.post("/api/mappings/propose")
def propose(req: ProposeRequest):
    """Ask the LLM which std key each unmapped tag is, and check every answer by rules (model.mapping_checks). The
    proposals go back to the client, which keeps them in the document; nothing is used until approved."""
    if not ai.available():
        raise HTTPException(503, ai.NOT_SET)
    f = req.filing.model_dump()
    asked = model.unmapped_rows(f)[:MAX_ASK]  # ponytail: one round of the first 80; propose again after approving some
    if not asked:
        raise HTTPException(422, "This filing has no unmapped tags.")
    try:
        items = ai.propose_mappings(asked, model.XBRL_KEYS, f)
    except ai.LLMError as e:
        raise HTTPException(502, str(e))
    seen = set()
    items = [x for x in items if not (x["tag"] in seen or seen.add(x["tag"]))]  # one answer per tag, the first
    keys = [x["std_key"] for x in items]
    out = []
    for i, x in enumerate(items):
        if x["std_key"] is None:
            continue
        value, unit, checks = model.mapping_checks(f, x["tag"], x["std_key"], keys[:i] + keys[i + 1:])
        out.append({"id": hashlib.sha1(f"{f['id']}:{x['tag']}:{x['std_key']}".encode()).hexdigest()[:12],
                    "kind": "mapping", "filing": f["id"], "field": x["std_key"][:80], "value": value, "unit": unit,
                    "period": f["period_end"], "source": {"file": f["file"], "page": None, "quote": None, "tag": x["tag"]},
                    "reasoning": str(x.get("reasoning") or "")[:500], "checks": checks, "status": "proposed", "ai": True})
    return {"proposals": out, "left": [x["tag"] for x in items if x["std_key"] is None]}


class Decision(BaseModel):
    proposal: dict
    filings: list[Filing] = []  # the document's filings, re-read with the new mappings
    company: Company | None = None  # for the tie checks on re-reading


def _decided(req, status):
    p = req.proposal
    tag, key = (p.get("source") or {}).get("tag"), p.get("field")
    if p.get("kind") != "mapping" or not isinstance(tag, str) or not isinstance(key, str):
        raise HTTPException(422, "That isn't a mapping proposal.")
    m = load_mappings(MODELS, strict=True)
    if status == "approved" and m.get(tag) != key:
        f = next((f for f in req.filings if f.id == p.get("filing")), None)
        if f is None:
            raise HTTPException(422, "The filing this proposal came from isn't attached any more.")
        _, _, checks = model.mapping_checks(f.model_dump(), tag, key)
        failed = [c for c in checks if c["pass"] is False]
        if failed:
            raise HTTPException(422, "The rules reject this mapping: " + "; ".join(c["detail"] for c in failed))
        p = dict(p, checks=checks)
        m[tag] = key
    elif status == "rejected" and m.get(tag) == key:
        del m[tag]  # an approved mapping taken back; it applies to every model in the library
    else:
        return {"proposal": dict(p, status=status), "filings": [f.model_dump() for f in req.filings], "missing": []}
    # ponytail: read-modify-write of one small file; fine for one user, a lock if two tabs approve at once
    _write(MODELS / MAPPINGS, json.dumps(m, indent=1, sort_keys=True).encode())
    out, missing = reread(req.filings, m, req.company and req.company.model_dump())
    return {"proposal": dict(p, status=status), "filings": out, "missing": missing}


@app.post("/api/mappings/approve")
def approve(req: Decision):
    """Save the tag's mapping to mappings.json (after the rules pass again) and re-read the filings by rules."""
    return _decided(req, "approved")


@app.post("/api/mappings/reject")
def reject(req: Decision):
    """Mark it rejected (kept for audit); if it was approved, its mapping leaves mappings.json and the filings are re-read."""
    return _decided(req, "rejected")


# ---------- one-off years explained in words (3.2b): rules pick the pages, the LLM explains, rules check the quote ----------

@app.post("/api/report")
async def report(file: UploadFile, year: str = Form(...), kind: str = Form("annual")):
    """Read a PDF (annual report, call transcript or investor presentation) into page text by rules (pdftotext) and
    keep the text. The client adds {id, file, year, pages, kind} to its document's `reports`."""
    if kind not in ai.KINDS:
        raise HTTPException(422, f"Unknown document kind {kind!r}; one of {', '.join(ai.KINDS)}.")
    data = await file.read(MAX_PDF + 1)
    if len(data) > MAX_PDF:
        raise HTTPException(413, "That file is over 60 MB. Annual reports are usually 5-30 MB.")
    try:  # pdftotext takes seconds: keep serving other requests
        return await run_in_threadpool(keep_report, data, file.filename or "report.pdf", year, kind)
    except ValueError as e:
        raise HTTPException(503 if str(e) == ai.PDF_MISSING else 422, str(e))


def keep_report(data, name, year, kind, date=None):
    """A PDF's page text kept in the library (rules: pdftotext) -> the document's Report entry. ValueError if unreadable.
    date: a call's date (ISO), so it is named by its quarter (doc_title)."""
    pages = ai.pdf_pages(data)
    rid = hashlib.sha1(data).hexdigest()[:12]
    _write(MODELS / REPORTS / f"{rid}.json", json.dumps({"file": name, "pages": pages}).encode())
    return {"id": rid, "file": name[:200], "year": year[:20], "pages": len(pages), "kind": kind,
            **({"date": date} if date else {})}


def doc_title(r):
    """'Q2 FY27 earnings-call transcript' for a call with a date, else 'FY2026 annual report' (r: a Report)."""
    d = getattr(r, "date", None)
    return (f"{sources.call_quarter(d)} {ai.KINDS[r.kind]}" if isinstance(d, str) and re.match(r"\d{4}-\d\d", d)
            else f"{r.year} {ai.KINDS[r.kind]}")


# ---- Attach a listed document in one click (Documents' "Attach", Today's "Add to Documents"): the PDF is fetched from
# the exchange's archive and read exactly as an upload of the same file would be ----
# The only links fetched: an annual report or a filing's attachment on NSE's archive, or a filing's attachment on BSE.
# One file name, no folders, no query, no port, https only: nothing else on those hosts (or anywhere) is ever asked for.
DOC_LINK = re.compile(r"https://(?:nsearchives\.nseindia\.(?:in|com)/(?:annual_reports|corporate)"
                      r"|www\.bseindia\.com/xml-data/corpfiling/Attach(?:Live|His))/(?:[\w.()-]|%20)+\.(?:pdf|PDF)", re.ASCII)
PART = 4 << 20  # the hosted site passes a big PDF on in parts: its functions answer at most 4.5 MB
NOT_A_DOC = ("Only a PDF on NSE’s archive (nsearchives.nseindia.in) or a BSE filing attachment is attached this way. "
             "Download the file and attach it instead.")


def doc_link(url):
    """Is this an exchange-listed document's PDF that Attach may fetch (DOC_LINK)?"""
    return isinstance(url, str) and DOC_LINK.fullmatch(url) is not None


def _doc_client(url):
    return bse() if urlsplit(url).hostname == "www.bseindia.com" else nse()


class ReportLink(BaseModel):
    url: str = Field(max_length=500)
    year: str = Field(min_length=1, max_length=20)
    kind: str = "annual"
    date: str | None = Field(None, pattern=r"^\d{4}-\d\d-\d\d$")  # a call's date, so it is named by its quarter


@app.post("/api/report/link")
def report_link(req: ReportLink):
    """The local app: an exchange-listed PDF fetched politely (kept in the cache like the add-by-ticker documents),
    then kept by keep_report under its file name, as attaching the downloaded file would."""
    if req.kind not in ai.KINDS:
        raise HTTPException(422, f"Unknown document kind {req.kind!r}; one of {', '.join(ai.KINDS)}.")
    if not doc_link(req.url):
        raise HTTPException(422, NOT_A_DOC)
    c = _doc_client(req.url)
    try:
        data, _ = c.get(req.url, None, MAX_PDF, check=lambda b: b.startswith(b"%PDF-"), stale=False)
    except sources.Offline as e:
        raise HTTPException(502, str(e))
    try:
        return keep_report(data, unquote(req.url.rsplit("/", 1)[1]), req.year, req.kind, req.date)
    except ValueError as e:
        c.path(req.url).unlink(missing_ok=True)  # an unreadable file is fetched again next time
        raise HTTPException(503 if str(e) == ai.PDF_MISSING else 422, str(e))


class ReportPart(BaseModel):
    url: str = Field(max_length=500)
    part: int = Field(0, ge=0, lt=MAX_PDF // PART)


def report_part(req: ReportPart):
    """The hosted site: one PART of an exchange-listed PDF for the browser to put together and read as an upload.
    Fetched from the exchange with a ranged request when asked, passed on, never kept. X-File-Size is the whole size."""
    if not doc_link(req.url):
        raise HTTPException(422, NOT_A_DOC)
    start, meta = req.part * PART, {}
    try:
        data = _doc_client(req.url).fetch(req.url, PART, headers={"Range": f"bytes={start}-{start + PART - 1}"}, meta=meta)
    except sources.Offline as e:
        raise HTTPException(502, str(e))
    if not doc_link(meta.get("url")):
        raise HTTPException(502, "The exchange sent the request elsewhere; not followed.")
    r = re.fullmatch(r"bytes (\d+)-\d+/(\d+)", meta.get("range") or "")
    # no Content-Range: the site sent the whole file, which is fine only for the first part of a small one
    first, size = (int(r[1]), int(r[2])) if r else (0, len(data)) if start == 0 else (None, None)
    if first != start:
        raise HTTPException(502, "The exchange didn’t send that part of the file. Try again.")
    if start == 0 and not data.startswith(b"%PDF-"):
        raise HTTPException(502, "The exchange sent a page instead of the PDF. Open the link and attach the file instead.")
    if size > MAX_PDF:
        raise HTTPException(413, "That file is over 60 MB. Annual reports are usually 5-30 MB.")
    return Response(data, media_type="application/pdf", headers={"X-File-Size": str(size), "Cache-Control": "no-store"})


NOT_FOR_LENDERS = ("Not for banks and NBFCs yet: this reads the non-financial model's lines. The lender template's "
                   "numbers, valuation and checks are all by rules.")
INSURER_AI = ("AI drafts and written notes aren't set up for insurers yet. Their numbers, valuation and checks are all "
              "by rules; EV and VNB can be read from the investor presentation on Documents.")


def _no_lender(co, what=None):
    """422 for an AI step that reads the non-financial model's lines (drafted assumptions, the written note,
    explaining flags and one-offs); a lender's numbers, valuation and checks are rules only (6.1)."""
    if co.kind == "lender":
        raise HTTPException(422, what or NOT_FOR_LENDERS)


class ExplainRequest(BaseModel):
    company: Company
    filings: list[Filing] = []
    notes: dict = {}  # approved capex notes change the history the flags come from, as on the dashboard
    year: str
    report: Report | None = None  # None: explain from the numbers only


def report_pages(r, annual=False):
    """An attached report's page text [(reading order, layout)] as kept by /api/report; `annual`: only an annual report
    will do (the notes, one-off and flag readers check the year and quote its notes)."""
    if annual and r.kind != "annual":
        raise HTTPException(422, f"{r.file} is a {ai.KINDS[r.kind]}; attach the annual report for this.")
    raw = MODELS / REPORTS / f"{r.id}.json"
    if not raw.is_file():
        raise HTTPException(422, f"The text of {r.file} isn't on this machine any more; attach it again.")
    return [tuple(p) for p in json.loads(raw.read_bytes())["pages"]]


NOTE_LINES = (("revenue", "Revenue"), ("ebitda", "EBITDA"), ("other_income", "Other income"), ("pbt", "PBT"),
              ("tax", "Tax"), ("pat", "Net profit"), ("capex", "Capex"), ("net_block", "Net block"),
              ("borrowings", "Borrowings"))


def _numbers(rows, lines):
    """The reported figures an explanation may use, one line per item, Indian grouping as the rest of the app."""
    return "\n".join(f"{name}: " + ", ".join(f"{y} {model._inr(h[k])}" if h.get(k) is not None else f"{y} n/a" for y, h in rows)
                     for k, name in lines)


@app.post("/api/oneoffs/explain")
def explain(req: ExplainRequest):
    _no_lender(req.company)
    """A words-only proposal (kind oneoff_note) for a year detect_oneoffs flags. With a report, rules pick the pages
    and check that the quote is on the cited page (a quote that isn't comes back rejected); without, it is marked
    as read from the numbers only. Approving it only pins the words: no number uses it."""
    if not ai.available():
        raise HTTPException(503, ai.NOT_SET)
    co = req.company.model_dump()
    labels, up = model.labels(co["dates"]), upgraded(co, [f.model_dump() for f in req.filings], req.notes)
    flags = [o for o in model.detect_oneoffs(up["hist"], labels) if o["year"] == req.year]
    if not flags:
        raise HTTPException(422, f"{req.year} isn't flagged as an unusual year.")
    i = labels.index(req.year)
    end = co["dates"][i].date()
    numbers = _numbers([(labels[j], up["hist"][j]) for j in range(max(0, i - 2), min(len(labels), i + 2))], NOTE_LINES)
    r = req.report
    try:
        if r is None:
            reply = ai.explain_oneoff(req.year, flags, numbers)
            checks = [{"name": "Source", "pass": None, "detail": "From the numbers only, no filing read."}]
            source = {"file": None, "page": None, "quote": None, "tag": None}
        else:
            pages = report_pages(r, annual=True)
            sent = ai.pick_pages(pages, {o["metric"] for o in flags}, end)
            if not sent:
                raise HTTPException(422, f"No page of {r.file} mentions exceptional items or the flagged lines. "
                                         "Explain from the numbers only instead.")
            reply = ai.explain_oneoff(req.year, flags, numbers, [(n, pages[n - 1][0]) for n in sent])
            checks = ai.quote_checks(reply, pages, sent, end)
            source = {"file": r.file, "page": reply["page"], "quote": reply["quote"].strip()[:600], "tag": None}
    except ai.LLMError as e:
        raise HTTPException(502, str(e))
    summary = reply["summary"].strip()
    checks.append(ai.wording_check(summary))
    ok = all(c["pass"] is not False for c in checks)
    # the citation is part of the id: the same summary with another quote is another record (a rejected one stays)
    key = f"oneoff:{req.year}:{r and r.id}:{summary}:{source['page']}:{source['quote']}"
    return {"id": hashlib.sha1(key.encode()).hexdigest()[:12],
            "kind": "oneoff_note", "field": "oneoff", "value": summary, "unit": None, "period": req.year,
            "source": source, "report": r and r.id, "from_numbers": r is None,
            "reasoning": "; ".join(f["note"] for f in flags), "checks": checks,
            "status": "proposed" if ok else "rejected", "ai": True}


# ---------- forensic flags explained in words (4.3): rules found the flag, the LLM says why, rules check the words ----------

class FlagRequest(BaseModel):
    company: Company
    filings: list[Filing] = []
    notes: dict = {}
    key: str
    report: Report | None = None  # None: from the numbers only

FLAG_LINES = NOTE_LINES + (("cfo", "Cash from operations"), ("receivables", "Receivables"), ("inventory", "Inventory"),
                           ("cwip", "Capital WIP"), ("cash", "Cash"), ("investments", "Investments"))


@app.post("/api/flags/explain")
def explain_flag(req: FlagRequest):
    _no_lender(req.company)
    """A words-only proposal (kind flag_note) for a lit forensic flag. Rules re-run the radar (a flag that isn't lit is a
    422), pick the report's pages and check the quote is on the cited page and that every number in the words is one
    the app computed or one in the quote; a failure comes back rejected. Approving pins the words; no number reads them."""
    if not ai.available():
        raise HTTPException(503, ai.NOT_SET)
    co = req.company.model_dump()
    labels, up = model.labels(co["dates"]), upgraded(co, [f.model_dump() for f in req.filings], req.notes)
    flag = next((f for f in model.forensic(up["hist"], labels, req.notes) if f["key"] == req.key), None)
    if flag is None or flag["severity"] not in SEVERITY_WORD:
        raise HTTPException(422, f"{flag['title'] if flag else req.key} isn't flagged.")
    numbers = _numbers(list(zip(labels, up["hist"]))[-5:], FLAG_LINES)
    given = f"{flag['title']} {flag['fact']} {flag['detail']} {flag['rule']}\n{numbers}"
    r = req.report
    try:
        if r is None:
            reply = ai.explain_flag(flag, numbers)
            checks = [{"name": "Source", "pass": None, "detail": "From the numbers only, no filing read."}]
            source = {"file": None, "page": None, "quote": None, "tag": None}
        else:
            if r.year not in labels:
                raise HTTPException(422, f"{r.year} isn't one of the reported years in this model.")
            end, pages = co["dates"][labels.index(r.year)].date(), report_pages(r, annual=True)
            sent = ai.pick_flag_pages(pages, req.key, end)
            if not sent:
                raise HTTPException(422, f"No page of {r.file} mentions {flag['title'].lower()}. Explain from the numbers only instead.")
            reply = ai.explain_flag(flag, numbers, [(n, ai.page_text(pages[n - 1])) for n in sent])  # tables: rows kept whole
            checks = ai.quote_checks(reply, pages, sent, end)
            source = {"file": r.file, "page": reply["page"], "quote": reply["quote"].strip()[:900], "tag": None}
    except ai.LLMError as e:
        raise HTTPException(502, str(e))
    summary = reply["summary"].strip()
    checks += [ai.numbers_check(summary, given, source["quote"]), ai.wording_check(summary)]
    ok = all(c["pass"] is not False for c in checks)
    key = f"flag:{req.key}:{r and r.id}:{summary}:{source['page']}:{source['quote']}"
    return {"id": hashlib.sha1(key.encode()).hexdigest()[:12],
            "kind": "flag_note", "field": req.key, "value": summary, "unit": None, "period": labels[-1],
            "source": source, "report": r and r.id, "from_numbers": r is None,
            "reasoning": flag["detail"], "checks": checks, "status": "proposed" if ok else "rejected", "ai": True}


# ---------- drafting assumptions (4.2): rules pick the pages, the LLM proposes every driver, rules check each ----------

SHIFT = {"growth": 0.03, "ebitda_margin": 0.015}  # bull / bear around base, as seed() in web/src/lib.ts does
DRAFT_YEARS = 10  # "inside its history" = the range over the last 10 reported years


class DraftRequest(BaseModel):
    company: Company
    excluded_years: list[str] = []
    filings: list[Filing] = []
    notes: dict = {}
    reports: list[Report] = []
    n: int = Field(5, ge=1, le=15)
    scenarios: dict[Scenario, dict[str, DriverPath]] = {}  # check: the scenarios the accepted values go into
    proposals: list[dict] = []  # check: the proposals to accept, re-checked by rules


def _draft_ctx(req):
    """What the rules know before reading anything: the upgraded history, its ratios and ranges, the rule defaults,
    the drivers worth asking about (COGS % only on a COGS basis, payable days only once payables exist)."""
    co = req.company.model_dump()
    bank = co.get("kind") == "lender"
    if insurer.kind_of(co["hist"]):
        raise HTTPException(422, INSURER_AI)
    eng = lender if bank else model
    labels = model.labels(co["dates"])
    up = co if bank else upgraded(co, [f.model_dump() for f in req.filings], req.notes)
    hist, r = up["hist"], eng.ratios(up["hist"])
    try:
        d = (lender.defaults(hist, exclude=set(req.excluded_years), labels_=labels) if bank else
             model.default_assumptions(hist, exclude=set(req.excluded_years), labels=labels))
    except ValueError as e:
        raise HTTPException(422, str(e))
    kinds = {k: kind for k, _, kind in eng.DRIVERS}
    asked = list(kinds) if bank else [k for k, _, _ in model.DRIVERS if not (k == "cogs_pct" and not model.on_cogs(hist))
             and not (k == "dpo" and not up["sources"]["used"]["payables"])]
    ranges = {}
    for k in kinds:
        xs = [x[k] for x in r[-DRAFT_YEARS:] if x[k] is not None and math.isfinite(x[k])]
        ranges[k] = (min(xs), max(xs)) if xs else None
    unit = lambda k, v: v * 100 if kinds[k] == "pct" else v  # noqa: E731  the reply's units: percent for pct drivers
    rows = [{"key": k, "label": lb, "kind": kinds[k], "default": unit(k, d[k]),
             "hist": [(y, unit(k, x[k])) for y, x in list(zip(labels, r))[-6:] if x[k] is not None]}
            for k, lb, _ in eng.DRIVERS if k in asked]
    dates = model.projected_dates(co, req.n)
    last = hist[-1]
    return {"lender": bank, "hist": hist, "defaults": d, "ends": {} if bank else model.default_ends(hist, d),
            "shifts": lender.SHIFT if bank else SHIFT, "kinds": kinds, "asked": asked, "ranges": ranges, "rows": rows,
            "years": (model.fy(dates[0], True), model.fy(dates[-1], True)), "n": req.n,
            "size": last["total_assets"] if bank else max(last["revenue"], model._debt(last)),
            "revenue": last.get("revenue", 0.0),
            "given": "\n".join(f"{x['key']} " + " ".join(f"{v:.1f}" for _, v in x["hist"]) + f" {x['default']:.1f}" for x in rows)}


def _history(k, ctx, pid=None):
    """A driver from history: the rule default (default_assumptions) for base, bull and bear seeded around it."""
    v, s, e = ctx["defaults"][k], ctx["shifts"].get(k, 0.0), ctx["ends"].get(k)
    value = {c: {"start": v + d, "end": None if e is None else e + d} for c, d in (("base", 0.0), ("bull", s), ("bear", -s))}
    return {"id": pid or hashlib.sha1(f"assume:{k}:history:{v!r}".encode()).hexdigest()[:12], "kind": "assumption",
            "field": k, "value": value, "unit": ctx["kinds"][k], "period": "–".join(ctx["years"]),
            "source": {"file": None, "page": None, "quote": None, "tag": None}, "report": None, "from_history": True,
            "reasoning": "The documents say nothing about it, so the rule default from the reported years stays.",
            "checks": [{"name": "From history", "pass": None, "detail": "The rule default from the reported years; no AI number."}],
            "status": "proposed", "ai": False}


def _parse(x, kind):
    """The reply's base / bull / bear {start, end} in the engine's units, and the ones that don't parse."""
    value, bad = {}, []
    for s in ("base", "bull", "bear"):
        raw = x.get(s) if isinstance(x.get(s), dict) else {}
        out = {}
        for e in ("start", "end"):
            v = None if raw.get(e) is None else ai.amount(raw[e])
            if v is None and (e == "start" or raw.get(e) is not None):
                bad.append(f"{s} {e}")
            out[e] = None if v is None else v / 100 if kind == "pct" else v
        value[s] = out
    return value, bad


def _drafted(x, r, sent, pages, value, bad, ctx, proj):
    """One AI-drafted driver as a proposal, checked by rules (ai.assumption_checks); a failed check = rejected."""
    k, kind = x["key"], ctx["kinds"][x["key"]]
    reasoning, outside = str(x.get("reasoning") or "").strip()[:700], str(x.get("outside_history") or "").strip()[:400] or None
    given = ctx["given"] + " " + json.dumps({s: x.get(s) for s in ("base", "bull", "bear")})
    checks = ai.assumption_checks(k, kind, value, bad, {"page": x["page"], "quote": x["quote"], "pages": pages, "sent": sent,
                                                         "file": r.file}, outside, reasoning,
                                  dict(ctx, range=ctx["ranges"][k], given=given, project=proj))
    ok = all(c["pass"] is not False for c in checks)
    return {"id": hashlib.sha1(f"assume:{k}:{r.id}:{json.dumps(x, sort_keys=True)}".encode()).hexdigest()[:12],
            "kind": "assumption", "field": k, "value": value, "unit": kind, "period": "–".join(ctx["years"]),
            "source": {"file": r.file, "page": x["page"], "quote": x["quote"].strip()[:600], "tag": None},
            "report": r.id, "pages": sent, "reply": x, "from_history": False, "reasoning": reasoning, "outside": outside,
            "checks": checks, "status": "proposed" if ok else "rejected", "ai": True}


def _consistency(ctx, base):
    """The base set projected by the engine (first projected year label, rows), for the capex and payout checks."""
    a = {k: base.get(k, {"start": v, "end": None}) for k, v in ctx["defaults"].items()}
    try:
        eng = lender if ctx.get("lender") else model
        return ctx["years"][0], eng.project(ctx["hist"], model.expand(a, ctx["n"]), ctx["n"])
    except (ArithmeticError, ValueError):
        return None


def _checked(items, ctx, base):
    """[(reply item, report, sent pages, page texts)] -> proposals; the base set takes every value that parsed."""
    parsed = [(x, r, sent, pages, *_parse(x, ctx["kinds"][x["key"]])) for x, r, sent, pages in items]
    preflight = ([_drafted(x, r, sent, pages, value, bad, dict(ctx, consistency_pending=True), None)
                  for x, r, sent, pages, value, bad in parsed] if ctx.get("lender") else None)
    for i, (x, _, _, _, value, bad) in enumerate(parsed):
        if not bad and (preflight is None or preflight[i]["status"] == "proposed"):
            base = dict(base, **{x["key"]: value["base"]})
    proj = _consistency(ctx, base)
    return [_drafted(x, r, sent, pages, value, bad, ctx, proj) for x, r, sent, pages, value, bad in parsed]


@app.post("/api/assumptions/draft")
def draft(req: DraftRequest):
    """Every driver for base, bull and bear: from the attached documents where the LLM finds them, each with a page and
    quote and checked by rules, else the rule default ("from history"). Without LLM_CMD or documents, all from
    history with a message. The client shows them against the current values; nothing changes until accepted."""
    ctx = _draft_ctx(req)
    keys = list(ctx["kinds"])
    hist = lambda why: {"proposals": [_history(k, ctx) for k in keys], "message": why, "pages": []}  # noqa: E731
    if not req.reports:
        return hist("No documents attached, so every driver comes from history (the rule defaults). Attach an annual "
                    "report, an earnings-call transcript or an investor presentation to draft from management's words.")
    if not ai.available():
        return hist("LLM_CMD isn't set, so every driver comes from history (the rule defaults). " + ai.NOT_SET)
    docs = {f"D{i + 1}": (r, report_pages(r)) for i, r in enumerate(req.reports)}
    picks = ai.pick_assume_pages([(lb, pages) for lb, (_, pages) in docs.items()])
    if not picks:
        return hist("No page of the attached documents talks about the years ahead (guidance, outlook, capacity, "
                    "margins, demand), so every driver comes from history.")
    sent = {lb: [n for b, n in picks if b == lb] for lb in docs}
    pages = [(lb, f"{doc_title(docs[lb][0])}, {docs[lb][0].file}", n, docs[lb][1][n - 1][0])
             for lb, n in picks]
    try:
        reply = ai.draft_assumptions(req.company.name, ctx["years"], ctx["rows"], pages)
    except ai.LLMError as e:
        raise HTTPException(502, str(e))
    first = {}
    for x in reply["drivers"]:
        first.setdefault(x["key"], x)
    items = [(x, docs[x["doc"]][0], sent[x["doc"]], docs[x["doc"]][1]) if x["doc"] in docs
             else (x, Report(id="0" * 12, file=f"unknown document {x['doc'][:20]}", year="", pages=0), [], [])
             for x in first.values() if x["from"] == "documents" and x["key"] in ctx["asked"]]
    drafted = {p["field"]: p for p in _checked(items, ctx, {})}
    n_doc = len(drafted)
    return {"proposals": [drafted.get(k) or _history(k, ctx) for k in keys],
            "message": f"Read {len(picks)} pages from {len(docs)} document{'s' * (len(docs) > 1)}: {n_doc} driver"
                       f"{'s' * (n_doc != 1)} from the documents, {len(keys) - n_doc} from history.",
            "pages": [{"file": docs[lb][0].file, "kind": docs[lb][0].kind, "page": n} for lb, n in picks]}


@app.post("/api/assumptions/check")
def assumptions_check(req: DraftRequest):
    """Before accepting: the rules again on each proposal, from its saved reply and the stored page text (no LLM call),
    with the consistency checks run on the base case the accepted values would make. History ones come back with
    today's rule default."""
    ctx = _draft_ctx(req)
    base = {k: v.model_dump() for k, v in req.scenarios.get("base", {}).items()}
    items, ids, out = [], [], {}
    for p in req.proposals:
        k = p.get("field")
        if p.get("kind") != "assumption" or k not in ctx["kinds"]:
            raise HTTPException(422, "That isn't an assumption proposal.")
        if p.get("from_history"):
            out[p.get("id")] = _history(k, ctx, p.get("id"))
            continue
        r = next((r for r in req.reports if r.id == p.get("report")), None)
        x = p.get("reply")
        if r is None or not isinstance(x, dict) or ai._assume_shape([k])({"drivers": [x]}):
            raise HTTPException(422, f"The document {k} was drafted from isn't attached any more, or the proposal is damaged.")
        items.append((x, r, [n for n in p.get("pages") or [] if isinstance(n, int)], report_pages(r)))
        ids.append(p.get("id"))
    for pid, q in zip(ids, _checked(items, ctx, base)):
        out[pid] = dict(q, id=pid)
    return {"proposals": [out[p.get("id")] for p in req.proposals]}


# ---------- asking the filings (6.4): rules find the pages, the LLM answers from them only, rules check every answer ----------

ANSWERS = "_answers"  # library root: <slug>.json {"answers": [...newest first]} ("_": never a slug)
ANSWERS_MAX = 200  # ponytail: oldest dropped past this; nobody scrolls 200 questions
ANSWERS_LOCK = threading.Lock()  # one read-modify-write of an answers file at a time
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class GuidanceRequest(DraftRequest):
    item: dict


@app.post("/api/guidance/check")
def guidance_check(req: GuidanceRequest):
    return guidance.check(req.item, [r.model_dump() for r in req.reports],
                          lambda r: report_pages(Report.model_validate(r)), company=req.company.model_dump())


@app.post("/api/guidance/evaluate")
def guidance_evaluate(req: DraftRequest):
    co = req.company.model_dump()
    return {"items": guidance.evaluate(co, req.notes), "metrics": guidance.metrics(co)}


class AskRequest(DraftRequest):
    """A question about the attached documents, with what _draft_ctx needs to turn a guided figure into a proposal."""
    slug: str = Field(pattern=f"^{SLUG.pattern}$", max_length=80)
    question: str = Field(min_length=3, max_length=400)
    search_only: bool = False  # keyword search over the pages, no LLM call


def answers_file(s, root=None):
    if not SLUG.fullmatch(s or ""):
        raise HTTPException(422, "That isn't a company address.")
    return (root or MODELS) / ANSWERS / f"{s}.json"


def load_answers(s, root=None):
    try:
        v = json.loads(answers_file(s, root).read_bytes()).get("answers")
        return v if isinstance(v, list) else []
    except (OSError, ValueError, AttributeError):
        return []


def keep_answer(s, entry, root=None):
    with ANSWERS_LOCK:
        xs = [entry, *(x for x in load_answers(s, root) if x.get("id") != entry["id"])][:ANSWERS_MAX]
        _write(answers_file(s, root), json.dumps({"answers": xs}, allow_nan=False).encode())


def _ask_proposal(req, reply, docs, sent):
    """The answer's guided figure for a driver as an ordinary assumption proposal (checked by the drafting rules, plus
    the figure must be printed in its quote), or None. Bull and bear sit around it as the rule default's do."""
    d = reply.get("driver")
    cites = reply.get("citations") or []
    if not d or not 0 <= d["citation"] < len(cites):
        return None
    ctx = _draft_ctx(req)
    k, c = d["key"], cites[d["citation"]]
    if k not in ctx["asked"] or k == "debt_change" or c["doc"] not in docs:
        return None
    kind, s = ctx["kinds"][k], ctx["shifts"].get(k, 0.0) * (100 if ctx["kinds"][k] == "pct" else 1)
    x = {"key": k, "from": "documents", **{case: {"start": d["value"] + sh, "end": None} for case, sh in
                                           (("base", 0.0), ("bull", s), ("bear", -s))},
         "reasoning": "Management's figure, from an answer on Ask the filings; the quote prints it.",
         "doc": c["doc"], "page": c["page"], "quote": c["quote"],
         "outside_history": "Management states this figure in the cited quote."}
    r, pages = docs[c["doc"]]
    p = _checked([(x, r, sent[c["doc"]], pages)], ctx, {})[0]
    holds = ai.quote_holds(c["quote"], [p["value"]["base"]["start"]], kind)
    p["checks"].append({"name": "Figure is in the quote", "pass": holds,
                        "detail": "The quote prints the guided figure." if holds
                        else "The quote doesn't print this figure, so it can't become an input."})
    if not holds:
        p["status"] = "rejected"
    return p


def answer_pages(name, question, docs, picks, hits, drivers=(), across=False):
    """The model answers from the picked pages only; rules check every quote and number, with one retry fed what
    failed (a retry the service refuses keeps the first answer and its failed checks). docs {label: (Report, pages)},
    pages[n - 1] page n's texts; picks [(score, label, page)]. across (Search filings): each Report carries its
    `company`, named on its pages and on each citation. (entry without a proposal, reply, sent, ok)."""
    picks = picks[:ai.ASK_AI_PAGES]
    share = ai.ASK_CHARS // max(1, len(picks))
    sent = {lb: sorted(n for _, b, n in picks if b == lb) for lb in docs}
    title = lambda r: f"{r.company}: {doc_title(r)}" if across else doc_title(r)  # noqa: E731
    pages = [(lb, title(docs[lb][0]), n, ai.window(docs[lb][1][n - 1][0], question, share)) for _, lb, n in picks]
    page_of = {lb: pages_ for lb, (_, pages_) in docs.items()}
    why, checks, rounds, reply = None, [], 0, None
    for rounds in (1, 2):
        try:
            got = ai.ask_filings(ai.ask_prompt(name, question, pages, drivers, why, across))
        except ai.LLMError as e:
            if reply is None:
                raise HTTPException(502, str(e))
            rounds = 1
            break
        reply = got
        if not (reply.get("answer") or "").strip():
            break
        checks = ai.ask_checks(reply, page_of, sent)
        failed = [c for c in checks if c["pass"] is False]
        if not failed:
            break
        why = "\n".join(f"- {c['name']}: {c['detail']}" for c in failed)
    answered = bool((reply.get("answer") or "").strip())
    ok = answered and all(c["pass"] is not False for c in checks)
    cites = [{"report": docs[c["doc"]][0].id, "file": docs[c["doc"]][0].file, "year": docs[c["doc"]][0].year,
              "kind": docs[c["doc"]][0].kind, "date": getattr(docs[c["doc"]][0], "date", None), "page": c["page"],
              "quote": c["quote"].strip()[:600], **({"company": docs[c["doc"]][0].company} if across else {})}
             for c in reply.get("citations") or [] if c["doc"] in docs]
    now = datetime.now().isoformat(timespec="seconds")
    entry = {"id": os.urandom(6).hex(), "question": question,
             # complete false: the pages answer part of it (the AI says so); shown, not counted as answered
             "status": ("answered" if reply.get("complete", True) is not False else "partial") if ok
             else "failed" if answered else "not_found",
             "answer": reply["answer"].strip()[:ai.ASK_LEN * 2] if answered else None,
             "citations": cites if answered else [], "checks": checks, "rounds": rounds, "asked_at": now,
             "pages": [{k: h.get(k) for k in ("report", "file", "year", "kind", "date", "page", *("company",) * across)} for h in hits],
             "proposal": None, "ai": True}
    return entry, reply, sent, ok


# ---------- the model's own statements as a document Ask the filings can read ----------

STATEMENT_LINES = (
    ("Profit and loss", (("revenue", "Revenue"), ("cogs", "Cost of goods sold"), ("ebitda", "EBITDA"), ("other_income", "Other income"),
                         ("dep", "Depreciation"), ("interest", "Interest"), ("pbt", "Profit before tax"), ("tax", "Tax"),
                         ("pat", "Net profit"), ("dividend", "Dividend"))),
    ("Balance sheet", (("share_cap", "Share capital"), ("reserves", "Reserves"), ("borrowings", "Borrowings"), ("lease", "Lease liabilities"),
                       ("payables", "Trade payables"), ("other_liab", "Other liabilities"), ("total_liab", "Total liabilities"),
                       ("net_block", "Net block"), ("cwip", "Capital work in progress"), ("investments", "Investments"),
                       ("receivables", "Receivables"), ("inventory", "Inventory"), ("other_ca", "Other assets"), ("cash", "Cash and bank"),
                       ("total_assets", "Total assets"))),
    ("Cash flow", (("cfo", "Cash from operating activities"), ("cfi", "Cash from investing activities"),
                   ("cff", "Cash from financing activities"), ("capex", "Capital expenditure"))),
)
STATEMENTS_FILE = "Financial statements in the model"


def _num(v):
    return "n/a" if v is None else model._inr(v, 0 if abs(v) >= 100 or float(v).is_integer() else 2)


def _pct(v):
    return "n/a" if v is None else f"{v * 100:.1f}%"


def statement_pages(co, filings=(), notes=None):
    """The company's reported statements as plain-text pages, one line item a page (revenue, borrowings, ROE, a quarter's
    sales...) with one short sentence per year, newest first. Search then picks just the items asked about, each fits
    whole in what is sent, and any quote the AI copies is a line of its page."""
    bank = co.get("kind") == "lender"
    hist = co["hist"] if bank else upgraded(co, filings, notes)["hist"]
    ys = model.labels(co["dates"])
    name, pages = co["name"], []

    def page(section, label, vals, f=_num, when=None):
        lines = [f"{label} was {f(v)} in {y}." for y, v in reversed(list(zip(when or ys, vals))) if v is not None]
        if lines:
            unit = "" if f is not _num else ", Rs crore"
            pages.append("\n".join([f"{section}: {label}. {name}{unit}."] + lines))

    if bank:  # lender lines differ by template: every numeric line under its own key
        for k in [k for k in hist[-1] if isinstance(hist[-1][k], (int, float)) and not isinstance(hist[-1][k], bool)]:
            page("Statements", k.replace("_", " ").capitalize(), [h.get(k) for h in hist])
    else:
        for title, lines in STATEMENT_LINES:
            for k, lb in lines:
                page(title, lb, [h.get(k) for h in hist])
        m = co.get("market") or {}
        each = list(m.get("shares_hist") or []) + [None] * len(hist)  # each year's share count, else today's
        counts = [each[i] or m.get("shares") for i in range(len(hist))]
        page("Profit and loss", "Earnings per share (EPS)", [h["pat"] / n if n else None for h, n in zip(hist, counts)], lambda v: f"Rs {v:.2f}")
        r = model.ratios(hist)
        ret = [model.returns(h, hist[i - 1] if i else None) for i, h in enumerate(hist)]
        x = lambda v: "n/a" if v is None else f"{v:.2f}x"  # noqa: E731
        for lb, vals, f in (("Revenue growth", [v["growth"] for v in r], _pct), ("EBITDA margin", [v["ebitda_margin"] for v in r], _pct),
                            ("Net profit margin", [model._div(h["pat"], h["revenue"]) for h in hist], _pct),
                            ("Tax rate", [v["tax_rate"] for v in r], _pct), ("Dividend payout", [v["payout"] for v in r], _pct),
                            ("Receivable days", [v["dso"] for v in r], lambda v: f"{v:.0f} days"),
                            ("Inventory days", [v["dio"] for v in r], lambda v: f"{v:.0f} days"),
                            ("Return on equity (ROE)", [v["roe"] for v in ret], _pct),
                            ("Return on capital employed (ROCE)", [v["roce"] for v in ret], _pct),
                            ("Net debt / EBITDA", [v["nd_ebitda"] for v in ret], x), ("Interest cover", [v["int_cover"] for v in ret], x)):
            page("Ratios", lb, vals, f)
    q = co.get("quarters")
    if q and q.get("dates"):
        qs = [f"the quarter ended {d:%b %Y}" if hasattr(d, "strftime") else f"the quarter ended {str(d)[:7]}" for d in q["dates"]]
        names = ({k: label for label, k, _ in lender.Q_LAYOUT} if co.get("kind") == "lender"
                 else {v: k for k, v in model.QUARTERS.items()})
        for k, vals in q["rows"].items():
            page("Quarterly results", names.get(k, k), vals, when=qs)
    return pages


def statements_report(co, filings=(), notes=None):
    """statement_pages() as a Report: its id is a hash of the text, so the same statements are one document."""
    pages = statement_pages(co, filings, notes)
    rid = hashlib.sha1("\n\f".join(pages).encode()).hexdigest()[:12]
    return Report(id=rid, file=STATEMENTS_FILE, year=model.labels(co["dates"])[-1], pages=len(pages), kind="statements"), pages


class StatementsRequest(BaseModel):
    company: Company
    filings: list[Filing] = []
    notes: dict = {}


def ask_statements(req: StatementsRequest):
    """The hosted site's browser keeps its own documents; it asks for the statements' pages here and searches them
    with its PDFs."""
    r, pages = statements_report(req.company.model_dump(), [f.model_dump() for f in req.filings], req.notes)
    return {"report": r.model_dump(), "pages": pages}


app.post("/api/ask/statements")(ask_statements)


@app.post("/api/ask")
def ask(req: AskRequest):
    """Rules pick the pages that best match the question (ai.search_pages over every attached document); with LLM_CMD
    the model answers from those pages only, and rules check every quote and number (one retry with what failed).
    The answer is saved under the company (models/_answers) and never changes a number; a guided driver figure comes
    back as a proposal for the Forecast review. Without LLM_CMD, or search_only: the matching pages only."""
    question = " ".join(req.question.split())
    docs, gone = {}, []
    # the model's own statements are always a source, saved like an attached report so citations open their page
    st, st_pages = statements_report(req.company.model_dump(), [f.model_dump() for f in req.filings], req.notes)
    (MODELS / REPORTS).mkdir(parents=True, exist_ok=True)
    _write(MODELS / REPORTS / f"{st.id}.json", json.dumps({"file": st.file, "pages": [[t, t] for t in st_pages]}).encode())
    for i, r in enumerate([*req.reports, st]):
        try:
            docs[f"D{i + 1}"] = (r, report_pages(r))
        except HTTPException:  # its text isn't on this machine any more: ask the rest
            gone.append(r.file)
    if not docs:
        raise HTTPException(422, "The text of the attached documents isn't on this machine any more; attach them again.")
    picks = ai.search_pages([(lb, pages) for lb, (_, pages) in docs.items()], question)
    hits = [{"report": docs[lb][0].id, "file": docs[lb][0].file, "year": docs[lb][0].year, "kind": docs[lb][0].kind,
             "date": getattr(docs[lb][0], "date", None),
             "page": n, "score": s, "snippet": ai.snippet(docs[lb][1][n - 1][0], question)} for s, lb, n in picks]
    if req.search_only or not ai.available() or not picks:
        why = ("No page of the attached documents uses the question's words. Try other terms (order book, capex, margin)."
               if not picks else "" if req.search_only else "AI is off, so these are the pages that match your words. " + ai.NOT_SET)
        return {"hits": hits, "answer": None, "message": why, "missing": gone}
    drivers = [] if insurer.kind_of(req.company.hist) else [  # an insurer's answers propose no inputs yet (INSURER_AI)
        (k, lb, kind) for k, lb, kind in (lender.DRIVERS if req.company.kind else model.DRIVERS) if k != "debt_change"]
    entry, reply, sent, ok = answer_pages(req.company.name, question, docs, picks, hits, drivers)
    entry["proposal"] = _ask_proposal(req, reply, docs, sent) if ok and drivers else None
    keep_answer(req.slug, entry)
    return {"hits": hits, "answer": entry, "message": "", "missing": gone}


@app.get("/api/answers/{s}")
def answers_list(s: str):
    return {"answers": load_answers(s)}


@app.delete("/api/answers/{s}/{aid}")
def answers_delete(s: str, aid: str):
    with ANSWERS_LOCK:
        xs = load_answers(s)
        _write(answers_file(s), json.dumps({"answers": [x for x in xs if x.get("id") != aid]}, allow_nan=False).encode())
    return {"ok": True}


@app.get("/api/reports/{rid}/{page}")
def report_page(rid: str, page: int):
    """One page's text as kept by /api/report (reading order), for a citation or a search hit."""
    if not FILING_ID.fullmatch(rid):
        raise HTTPException(422, "That isn't a document id.")
    raw = MODELS / REPORTS / f"{rid}.json"
    if not raw.is_file():
        raise HTTPException(404, "That document's text isn't on this machine any more; attach it again.")
    d = json.loads(raw.read_bytes())
    if not 1 <= page <= len(d["pages"]):
        raise HTTPException(404, f"{d['file']} has {len(d['pages'])} pages.")
    return {"file": d["file"], "page": page, "pages": len(d["pages"]), "text": d["pages"][page - 1][0]}


# ---- What changed (Sources): two attached documents of one kind compared by rules (changes.py), AI summary optional ----
import gzip  # noqa: E402
from backend import changes  # noqa: E402  kept with its endpoints

CHANGES_PAGES, CHANGES_TEXT = 1500, 8 << 20  # pages and characters of text a document may bring (an annual report: ~2 MB)


class ChangesRequest(BaseModel):
    old: Report
    new: Report
    company: str = Field("the company", max_length=200)
    summary: bool = False  # also ask the AI for a short summary of the differences


def changes_run(req, old_pages, new_pages, ai_on):
    """The rules' comparison of two documents' page texts, with the AI summary when asked for and AI is on."""
    if req.old.kind != req.new.kind or req.old.kind == "statements":
        raise HTTPException(422, "Pick two documents of the same kind: two annual reports, two call transcripts or two presentations.")
    if req.old.id == req.new.id:
        raise HTTPException(422, "Pick two different documents.")
    out = changes.compare(old_pages, new_pages, req.new.kind)
    out["summary"], out["message"] = None, ""
    if req.summary and not ai_on:
        out["message"] = "AI is off, so there is no summary; the list below is the full comparison."
    elif req.summary:
        try:
            out["summary"] = changes.summarize(req.company, out, doc_title(req.old), doc_title(req.new), old_pages, new_pages)
        except ai.LLMError as e:
            out["message"] = f"No AI summary this time: {e}"
    return out


@app.post("/api/changes")
def changes_compare(req: ChangesRequest):
    """What changed between two attached documents (their text kept by /api/report on this machine)."""
    return changes_run(req, *([p[0] for p in report_pages(r)] for r in (req.old, req.new)), ai.available())


async def changes_text(f: UploadFile):
    """One document's pages, sent gzipped as a JSON list of strings (the hosted browser's own copy, never kept)."""
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(await f.read(CHANGES_TEXT))) as z:
            raw = z.read(CHANGES_TEXT + 1)
        pages = json.loads(raw) if len(raw) <= CHANGES_TEXT else None
    except (OSError, EOFError, ValueError):
        pages = None
    if not isinstance(pages, list) or not 0 < len(pages) <= CHANGES_PAGES or not all(isinstance(p, str) for p in pages):
        raise HTTPException(422, "A document's text didn't arrive whole, or it is too large to compare. Attach it again.")
    return pages


# ---------- Search filings: one question over every company's documents (search.py); rules rank, AI optional ----------
from backend import search as filings  # noqa: E402


class SearchRequest(BaseModel):
    query: str = Field("", max_length=400)
    kind: Literal["annual", "transcript", "presentation"] | None = None
    year: str | None = Field(None, max_length=20)
    slugs: list[str] | None = Field(None, max_length=1000)  # companies to search (the page's company and sector filters); None: all
    answer: bool = False  # with LLM_CMD: an answer from the best pages across companies, checked as Ask's


def answer_across(question, hits):
    """search.picks of the hits answered by the model as Ask the filings answers (answer_pages, across): each claim
    cites a company's page with a quote, and rules check every quote and number on the cited pages. Not saved."""
    chosen, docs, labels = filings.picks(hits), {}, {}
    for h in chosen:
        if (h["slug"], h["report"]) not in labels:
            lb = labels[(h["slug"], h["report"])] = f"D{len(labels) + 1}"
            r = Report(id=h["report"], file=h["file"], year=h["year"], pages=1, kind=h["kind"], date=h["date"], company=h["company"])
            docs[lb] = (r, report_pages(r))
    picks = [(h["score"], labels[(h["slug"], h["report"])], h["page"]) for h in chosen]
    return answer_pages("", question, docs, picks, chosen, across=True)[0]


@app.post("/api/search")
def search_filings(req: SearchRequest):
    """Every company's attached documents searched at once (search.search), best pages grouped by company. A call
    without words lists what the filters offer and starts reading the documents' words in the background. answer:
    the model answers from the best pages across companies when LLM_CMD is set; else, or when it fails, results only."""
    question = " ".join(req.query.split())
    out = filings.search(MODELS, question, req.kind, req.year, None if req.slugs is None else set(req.slugs))
    if not question:
        filings.warm(MODELS)
    elif req.answer and out["hits"]:
        if not ai.available():
            out["message"] = "AI is off, so these are the pages that use your words. " + ai.NOT_SET
        else:
            try:
                out["answer"] = answer_across(question, out["hits"])
            except HTTPException as e:  # the service failed or a cited document's text is gone: the results stand
                out["message"] = f"No AI answer this time: {e.detail}"
    return out


# ---------- annual-report notes (3.3): rules pick pages per topic, the LLM extracts, rules check, the user approves ----------

class NotesRequest(BaseModel):
    company: Company
    filings: list[Filing] = []
    report: Report
    topic: str | None = None  # extract: one of ai.TOPICS

    def year(self):
        """(row index, year end) of the report's year in the company's reported years."""
        co = self.company
        labels = model.labels(co.dates)
        if self.report.year not in labels:
            raise HTTPException(422, f"{self.report.year} isn't one of the reported years in this model.")
        i = labels.index(self.report.year)
        return i, co.dates[i].date()

    def pages(self):
        return report_pages(self.report, annual=True)


def _against(req, topic, i):
    """What a topic's sum must tie to, [(label, Rs crore)], from the export and the filings (rules)."""
    y = req.report.year
    if req.company.kind:  # ponytail: a lender's notes tie to nothing yet; the quote checks are their guard
        return None
    h, up = req.company.hist[i], model.upgrade(req.company.model_dump(), [f.model_dump() for f in req.filings])
    u = up["hist"][i]
    if topic == "segments":
        return [(f"the export's {y} revenue", h["revenue"])]
    if topic == "maturity":
        return [(f"the export's {y} borrowings (incl. leases)", h["borrowings"])] + (
            [(f"{y} borrowings without leases (XBRL)", u["borrowings"])] if u.get("lease") else [])
    if topic == "capex":
        return [(f"the XBRL cash-flow capex for {y}", u["capex_cf"])] if y in up["sources"]["used"]["capex"] else []
    return None


def _ar_note(req, topic, reply, sent, pages):
    """The ar_note proposal for one topic's reply: values converted to Rs crore and checked by rules (ai.note_checks).
    A failed check comes back rejected (kept for audit)."""
    i, end = req.year()
    h, r = req.company.hist[i], req.report
    if req.company.kind and topic in ("moved_out", "capex"):
        raise HTTPException(422, f"{ai.TOPICS[topic][0]} isn't read for banks and NBFCs.")
    ag = _against(req, topic, i)
    rows, total, checks = ai.note_checks(topic, reply, pages, sent, end, ag)
    if topic == "moved_out":
        checks += _moved_checks(rows, h, r.year, model.labels(req.company.dates)[-1])
    top = ("Net total income", h["total_income"]) if req.company.kind else ("Revenue", h["revenue"])
    ref = {"contingent": ("Net worth", h["share_cap"] + h["reserves"]), "related": top, "moved_out": top}.get(topic)
    against = (ag or [None])[0] or ref
    first = rows[0]
    ok = all(c["pass"] is not False for c in checks)
    value = {"rows": rows, "total": total, "against": against and {"label": against[0], "value": against[1]}}
    if topic == "auditor":  # words, checked against the quotes: the firm, the opinion, whether it changed
        value.update(auditor=reply["auditor"].strip()[:120], opinion=reply["opinion"], changed=reply["changed"])
    return {"id": hashlib.sha1(f"ar:{topic}:{r.id}:{json.dumps(reply, sort_keys=True)}".encode()).hexdigest()[:12],
            "kind": "ar_note", "field": topic, "value": value,
            "unit": {"pledge": "% of promoter shares", "auditor": None, "kpis": None}.get(topic, "Rs crore"), "period": r.year,
            "source": {"file": r.file, "page": first["page"], "quote": first["quote"], "tag": None},
            "report": r.id, "pages": sent, "reply": reply,
            "reasoning": f"{ai.TOPICS[topic][0]} read from PDF page{'s' if len(sent) > 1 else ''} "
                         f"{', '.join(map(str, sent))}" + (f"; printed in {reply['unit']}." if reply.get("unit") else "."),
            "checks": checks, "status": "proposed" if ok else "rejected", "ai": True}


def _moved_checks(rows, h, year, last):
    """Rules on a business moved out (beyond the quotes): model.move_out's (revenue above zero and below the year's,
    EBITDA no larger than that revenue), and whether the note is for the forecast's base year (only then is it used)."""
    rev, ebitda, assets, debt = _moved_rows(rows)
    amt = lambda r: r and r.get("amount")  # noqa: E731
    m = model.move_out(h, {"revenue": amt(rev), "ebitda": amt(ebitda), "assets": amt(assets), "debt": amt(debt)})
    bs = "".join(f"; {what} Rs {model._inr(m[k])} cr leave the base balance sheet" for k, what in
                 (("assets_out", "net block"), ("debt_out", "borrowings")) if not isinstance(m, str) and m.get(k))
    return [{"name": "Fits the year", "pass": not isinstance(m, str),
             "detail": m if isinstance(m, str) else f"Revenue moved out Rs {model._inr(m['revenue_out'])} cr of the year's "
             f"Rs {model._inr(h['revenue'])} cr; EBITDA Rs {model._inr(m['ebitda_out'])} cr"
             + ("" if ebitda else " (not printed: taken at the year's own margin)") + bs + "."},
            {"name": "Base year", "pass": True if year == last else None,
             "detail": f"{year} is the last reported year, so approving it takes the business out of the forecast's base."
             if year == last else f"Only a note for {last}, the forecast's base, changes the forecast; this one is kept "
             "for the record."}]


def _topic(t):
    if t not in ai.TOPICS:
        raise HTTPException(422, f"Unknown topic {t!r}; one of {', '.join(ai.TOPICS)}.")
    return t


@app.post("/api/notes/plan")
def notes_plan(req: NotesRequest):
    """Before anything is sent: the pages rules pick per topic and the exact prompt size, so the cost shows first."""
    _, end = req.year()
    pages, out = req.pages(), {}
    for t, (title, _, _) in ai.TOPICS.items():
        sent = ai.pick_topic_pages(pages, t, end)
        chars = len(ai.note_prompt(t, req.report.year, end, [(n, ai.page_text(pages[n - 1], t)) for n in sent])) if sent else 0
        out[t] = {"title": title, "pages": sent, "chars": chars}
    return {"topics": out, "chars": sum(x["chars"] for x in out.values())}


@app.post("/api/notes/extract")
def notes_extract(req: NotesRequest):
    """One topic: rules pick the pages, the LLM extracts values with page and quote, rules check every value."""
    if not ai.available():
        raise HTTPException(503, ai.NOT_SET)
    topic, (_, end) = _topic(req.topic), req.year()
    pages = req.pages()
    sent = ai.pick_topic_pages(pages, topic, end)
    title = ai.TOPICS[topic][0].lower()
    if not sent:
        raise HTTPException(422, f"No page of {req.report.file} looks like the {title} note.")
    try:
        reply = ai.extract_note(topic, req.report.year, end, [(n, ai.page_text(pages[n - 1], topic)) for n in sent])
    except ai.LLMError as e:
        raise HTTPException(502, str(e))
    if reply.get("found") is False:
        raise HTTPException(422, f"The model found no {title} on PDF pages {', '.join(map(str, sent))}.")
    return _ar_note(req, topic, reply, sent, pages)


@app.post("/api/notes/asset_quality")
def notes_asset_quality(req: NotesRequest):
    """A bank's or NBFC's GNPA %, NNPA %, PCR and CRAR at the report's year end, read by rules from its annual report
    (lender.read_asset_quality; no AI). An ar_note proposal with each figure's page and quote; approving it fills the
    year where the results filing has none (an NBFC's). Nothing is used until you approve it."""
    return _aq_note(req)


def _aq_note(req):
    """read_asset_quality's proposal for the report's year, with the rule checks: the cited pages show the year end and
    the standalone notes (the model's basis), the figures make sense, and how GNPA % and PCR are worked out."""
    if req.company.kind != "lender" or insurer.kind_of(req.company.hist):
        raise HTTPException(422, "Asset quality and capital are read for banks and NBFCs only.")
    i, end = req.year()
    r, pages = req.report, req.pages()
    got = lender.read_asset_quality(pages, end.year)
    if got is None:
        raise HTTPException(422, f"No page of {r.file} prints net NPAs to net advances (%) or CRAR (%), the RBI disclosures "
                                 "this reads. Is it the company's annual report?")
    rows, f = got["rows"], got["figures"]
    cited = sorted({x["page"] for x in rows})
    text = {n: ai.norm(pages[n - 1][0] + " " + pages[n - 1][1]) for n in cited}
    yr = ai.year_re(end)
    cons = [n for n in cited if "standalone" not in text[n] and "consolidated" in text[n]]
    amt = {x["key"]: x["amount"] for x in rows}
    filed = [k for k in lender.AQ_KEYS if req.company.hist[i].get(k) is not None]
    pc = "{:.2%}".format
    checks = [
        {"name": "Year", "pass": all(yr.search(text[n]) for n in cited),
         "detail": f"PDF page{'s' if len(cited) > 1 else ''} {', '.join(map(str, cited))} "
                   + ("show" if all(yr.search(text[n]) for n in cited) else "don’t all show") + f" the year to {end:%d %b %Y}."},
        {"name": "Standalone", "pass": False if cons else True if all("standalone" in text[n] for n in cited) else None,
         "detail": f"Page {', '.join(map(str, cons))} is in the consolidated notes; the model is standalone." if cons
         else "The cited pages are the standalone notes, the model’s basis." if all("standalone" in text[n] for n in cited)
         else "The pages don’t say standalone or consolidated; the standalone notes come first in an annual report."},
        {"name": "Makes sense", "pass": (f["crar"] is None or 0.05 <= f["crar"] <= 1) and ("gross" not in amt or "net" not in amt
                                                                                           or 0 <= amt["net"] <= amt["gross"]),
         "detail": "CRAR between 5% and 100%; net NPAs no more than gross NPAs."},
        {"name": "Worked out", "pass": None,
         "detail": "GNPA % = gross NPAs / gross advances, where gross advances = net NPAs / NNPA % + gross NPAs − net NPAs "
                   "(the provisions held against them); PCR = 1 − net / gross NPAs. These follow RBI’s NPA rules, so they can "
                   "differ from the Stage 3 figures a company headlines." if f["gnpa_pct"] is not None
         else "GNPA % and PCR need the closing gross and net NPAs, which weren’t found beside the ratio."},
    ]
    if filed:
        checks.append({"name": "Filed already", "pass": None, "detail": f"The {r.year} results filing gives "
                       f"{', '.join(filed)}; the filed figures stay and only the missing ones are taken from here."})
    shown = ", ".join(f"{w} {pc(f[k])}" for k, w in (("gnpa_pct", "GNPA"), ("nnpa_pct", "NNPA"), ("pcr", "PCR"),
                                                     ("crar", "CRAR")) if f[k] is not None)
    key = f"ar:asset_quality:{r.id}:{json.dumps(f, sort_keys=True)}"
    return {"id": hashlib.sha1(key.encode()).hexdigest()[:12], "kind": "ar_note", "field": "asset_quality",
            "value": {"rows": rows, "total": 0.0, "against": None, "figures": f},  # total: not a sum (ArValue's shape)
            "unit": "%", "period": r.year, "source": {"file": r.file, "page": rows[0]["page"], "quote": rows[0]["quote"], "tag": None},
            "report": r.id, "pages": cited,
            "reasoning": f"{shown}, read by rules from the RBI disclosures on PDF page{'s' if len(cited) > 1 else ''} "
                         f"{', '.join(map(str, cited))}.",
            "checks": checks, "status": "proposed" if all(c["pass"] is not False for c in checks) else "rejected", "ai": False}


class NoteDecision(NotesRequest):
    report: Report | None = None
    proposal: dict


@app.post("/api/notes/approve")
def notes_approve(req: NoteDecision):
    """Re-run the rules on the saved reply against the stored page text (no LLM call); approve only if all pass."""
    p = req.proposal
    rep = req.report if req.report and req.report.id == p.get("report") else None
    if p.get("kind") == "ar_note" and p.get("field") == "asset_quality" and rep is not None:  # rules only: read it again
        req.report = rep
        again = _aq_note(req)
        if again["value"]["figures"] != (p.get("value") or {}).get("figures"):
            raise HTTPException(422, f"{rep.file} reads differently now; read its asset quality and capital again.")
        failed = [c["detail"] for c in again["checks"] if c["pass"] is False]
        if failed:
            raise HTTPException(422, "The rules reject this note: " + " ".join(failed))
        return dict(again, id=p.get("id", again["id"]), status="approved")
    if (p.get("kind") != "ar_note" or rep is None or not isinstance(p.get("reply"), dict) or p.get("field") not in ai.TOPICS
            or ai.note_shape(p["reply"], p["field"])):
        raise HTTPException(422, "That isn't an annual-report note proposal, or its report isn't attached.")
    req.report = rep
    sent = [n for n in p.get("pages") or [] if isinstance(n, int)]
    again = _ar_note(req, _topic(p.get("field")), p["reply"], sent, req.pages())
    failed = [c["detail"] for c in again["checks"] if c["pass"] is False]
    if failed:
        raise HTTPException(422, "The rules reject this note: " + " ".join(failed))
    return dict(again, id=p.get("id", again["id"]), status="approved")


# ---------- the research note's words (4.4): AI writes from the app's numbers, rules check every number ----------

def inputs_hash(req: ModelRequest):
    """What the note is written from: the company, every scenario's inputs, the horizon, the valuation inputs, what the
    filings add, and the words and sources behind its facts and citations (approved notes, flag notes, input sources,
    excluded years). A saved note with another hash was written for earlier inputs."""
    co = req.company.model_dump(mode="json")
    if co.get("source"):  # the price counts, not when it was read ("2 min ago" moves on every open)
        co["source"] = {k: v for k, v in co["source"].items() if k != "price_at"}
    key = {"company": co, "n": req.n, "valuation": req.valuation.model_dump(),
           "scenarios": {s: {k: v.model_dump() for k, v in a.items()} for s, a in req.scenarios.items()},
           "filings": [[f.id, f.facts] for f in req.filings], "notes": req.notes, "flag_notes": req.flag_notes,
           "sources": req.assumption_sources, "excluded": sorted(req.excluded_years)}
    return hashlib.sha1(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _rs(x):
    """Rs a share as the note shows it: whole rupees from 100 up (Indian grouping), paise below."""
    return f"Rs {model._inr(x)}" if abs(x) >= 100 else f"Rs {model._inr(x, 2)}"


_pc = "{:.1%}".format
SEVERITY_WORD = {"high": "High", "medium": "Medium", "low": "Low"}
CASE = {"base": "base", "bear": "bear", "bull": "bull"}  # the scenario names every page uses
IN_FACTS = ("growth", "ebitda_margin", "tax_rate", "capex_pct", "oi_pct")  # always stated, with where each came from
MAX_CITES = 24  # ponytail: quotes only, never whole pages; the approved quotes already say what the pages hold


def _guidance_note_context(doc, co, facts, cite):
    """Keep guidance distinct from reported facts, including unavailable/pending comparisons."""
    for item in guidance.evaluate(co, doc.notes)[:12]:
        if item.get("checked") is not True or not item.get("id"):
            continue
        bounds = " to ".join(str(item[k]) for k in ("lower", "upper") if item.get(k) is not None)
        text = (f"Management guidance for {item.get('label')} {item.get('year')} ({item.get('basis')}): "
                f"{item.get('criterion')} {bounds} {item.get('unit')}; status {item['status']}. {item['reason']}")
        if item.get("actual") is not None:
            text += f" Reported actual: {item['actual']} {item.get('unit')}."
        cid = cite(text, item, item.get("report"))
        facts[f"guidance_{item['id']}"] = text + (f" Source {cid}." if cid else "")


def _lender_thesis_facts(doc):
    """Lender facts and approved sources; never reuse industrial FCFF or working-capital facts."""
    if insurer.kind_of(doc.company.hist):
        raise HTTPException(422, INSURER_AI)
    pct = "{:.2%}".format
    co, sc, n, out = doc.projection()
    hist, labels = co["hist"], model.labels(co["dates"])
    v = doc.dcf(co, sc, n, out)
    years = [model.fy(d, True) for d in model.projected_dates(co, n)]
    sv = v["scenarios"]
    f = {"lender_model": "Standalone bank/NBFC model; residual-income valuation on book equity. Subsidiaries are not valued separately.",
         "nim_basis": "NIM is NII divided by average total assets, not interest-earning assets; credit cost is provisions divided by average advances.",
         "capital_basis": "The CET1 projection uses net worth divided by proxy RWA; equity is issued at year end when the chosen capital floor requires it."}
    if v["price"]:
        f["price"] = f"CMP: {_rs(v['price'])}"
    for case in model.SCENARIOS:
        x = sv[case]
        if (x["per_share"] or 0) > 0:
            f[f"value_{case}"] = f"{case.capitalize()}-case residual-income fair value: {_rs(x['per_share'])} a share"
        else:
            f[f"value_{case}"] = f"{case.capitalize()} case has no fair value: {x['error'] or v['error'] or 'missing share count or nonpositive value'}"
    if v["price"] and (sv["base"]["per_share"] or 0) > 0:
        gap = sv["base"]["per_share"] / v["price"] - 1
        f["upside"] = f"{'Upside' if gap >= 0 else 'Downside'} from CMP to base fair value: {pct(abs(gap))}"
    if not v["error"]:
        f["ke"] = f"Cost of equity (Ke): {pct(v['ke'])}; terminal growth {pct(v['g'])}. Risk-free rate, beta and equity risk premium are model inputs, not estimated market facts."
    for key, label, kind in (("implied_roe", "Market-implied steady-state RoE", "pct"), ("pb", "P/B at CMP", "x"),
                             ("pabv", "P/ABV at CMP", "x"), ("pe", "P/E at CMP", "x"),
                             ("bvps", "Book value per share", "money")):
        if v.get(key) is not None:
            text = pct(v[key]) if kind == "pct" else _rs(v[key]) if kind == "money" else f"{v[key]:.2f}x"
            f[key] = f"{label}: {text}"
    base = sv["base"]
    if base["roe_t"] is not None:
        f["roe_t"] = f"Base steady-state RoE (final PAT / opening book): {pct(base['roe_t'])}"
    if base["justified_pb"] is not None:
        f["justified_pb"] = f"Base justified P/B: {base['justified_pb']:.2f}x"
    ratios = lender.ratios(hist)
    for k, label in lender.TRACK_LINES:
        if hist[-1].get(k) is not None:
            f[f"{k}_last"] = f"{label} {labels[-1]}: {model._cr(hist[-1][k])}"
        f[f"{k}_next"] = f"{label} {years[0]}, base forecast: {model._cr(out['base'][0][k])}"
    for k in ("roa", "roe", "gnpa_pct", "nnpa_pct", "cet1"):
        value = ratios[-1].get(k) if k in ("roa", "roe") else hist[-1].get(k)
        if value is not None:
            f[f"reported_{k}"] = f"Reported {k} {labels[-1]}: {pct(value)}"
    props = {p.get("id"): p for p in doc.proposals}
    reports = {r.id: r for r in doc.reports}
    cites = {}
    def cite(what, src, rid=None):
        file = src.get("file") or (reports[rid].file if rid in reports else None)
        if file and src.get("quote") and isinstance(src.get("page"), int) and len(cites) < MAX_CITES:
            cid = f"C{len(cites) + 1}"
            cites[cid] = {"what": what, "file": file, "page": src["page"], "quote": src["quote"], "report": rid}
            return cid
        return None
    try:
        defaults = lender.defaults(hist, exclude=set(doc.excluded_years), labels_=labels)
    except ValueError:
        defaults = {}
    sources = doc.assumption_sources.get("base") or {}
    for k, label, _ in lender.DRIVERS:
        path = sc["base"][k]
        prop = props.get(sources.get(k)) or {}
        cid = cite(f"Approved source behind {label}: {prop.get('reasoning', '')[:200]}", prop.get("source") or {}, prop.get("report")) if not prop.get("from_history") else None
        why = f"approved document proposal, see {cid}" if cid else "rule default from history" if k in defaults and abs(path["start"] - defaults[k]) < 1e-9 and path.get("end") is None else "set by you"
        f[f"in_{k}"] = f"Base input {label}: {pct(path['start'])}" + (f" fading to {pct(path['end'])}" if path.get("end") is not None else "") + f" ({why})"
    raised = sum(r["raised"] for r in out["base"])
    f["capital_raised"] = f"Base forecast equity issuance across {years[0]}–{years[-1]}: {model._cr(raised)}"
    for impact in (v.get("note") or {}).get("impact", []):
        if impact["down"] is not None and impact["up"] is not None:
            f[f"impact_{impact['key']}"] = (f"{impact['label']} {pct(impact['step'])} down/up from base inputs: "
                                            f"fair value {_rs(impact['down'])} / {_rs(impact['up'])} a share, other drivers unchanged")
    for flag in lender.forensic(hist, labels, doc.notes):
        if flag["severity"] in SEVERITY_WORD:
            f[f"flag_{flag['key']}"] = f"{SEVERITY_WORD[flag['severity']]}-severity rule check, {flag['title']}: {flag['fact']}. {flag['detail']}"
    for key, note in doc.notes.items():
        if not key.startswith("ar:") or not isinstance(note, dict):
            continue
        rid = (props.get(note.get("proposal")) or {}).get("report")
        for row in (note.get("rows") or [])[:4]:
            cite(f"Approved {note.get('topic')} {note.get('year')}: {row.get('label')}", dict(row, file=note.get("file")), rid)
    f.update(_track_facts(doc, co, v))
    _guidance_note_context(doc, co, f, cite)
    return co["name"], f, cites


def _thesis_facts(doc: "ModelDoc"):
    """({key: text}, {id: citation}) the note may use: the verdict numbers, what moves value, break-evens, key numbers,
    the margin's own range, rule checks (lit ones, and leverage even when it passed), inputs with their sources, and the
    quotes behind approved inputs and notes. Rules only."""
    if doc.lender:
        return _lender_thesis_facts(doc)
    co, sc, n, out = doc.projection()
    v, hist, labels = doc.dcf(co, sc, n, out), co["hist"], model.labels(co["dates"])
    years, last = [model.fy(d, True) for d in model.projected_dates(co, n)], labels[-1]
    ex, sv = model.expand(sc["base"], n), v["scenarios"]
    avg = lambda k: sum(ex[k]) / n  # noqa: E731
    pos = lambda x: x if x is not None and x > 0 else None  # noqa: E731  (zero or below is no value)
    price, value, bear, bull = v["price"], *(pos(sv[s]["per_share"]) for s in ("base", "bear", "bull"))
    f = {}
    if price:
        f["price"] = f"CMP: {_rs(price)}"
    for s in ("base", "bear", "bull"):
        if pos(sv[s]["per_share"]) is not None:
            f[f"value_{s}"] = f"{CASE[s].capitalize()}-case fair value: {_rs(sv[s]['per_share'])} a share"
        elif sv[s]["error"] or v["error"]:
            f[f"value_{s}"] = f"{CASE[s].capitalize()} case has no fair value: {sv[s]['error'] or v['error']}"
    if value is not None and price:
        f["upside"] = f"{'Upside' if value > price else 'Downside'} from CMP to base-case fair value: {_pc(abs(value / price - 1))}"
        f["gap"] = f"CMP {'above' if price > value else 'below'} base-case fair value by {_rs(abs(price - value))} a share"
        if bull is not None and price > bull:
            f["over_bull"] = f"CMP above bull-case fair value by {_rs(price - bull)} ({_pc(price / bull - 1)})"
        if bear is not None and price < bear:
            f["under_bear"] = f"CMP below bear-case fair value by {_rs(bear - price)} ({_pc(1 - price / bear)})"
    f["growth"] = f"Base-case revenue growth, average {years[0]}–{years[-1]}: {_pc(avg('growth'))} a year"
    f["margin"] = f"Base-case EBITDA margin, average {years[0]}–{years[-1]}: {_pc(avg('ebitda_margin'))}"
    if sv["base"].get("implied_growth") is not None:
        f["implied_growth"] = (f"Reverse DCF: flat revenue growth implied by CMP for {n} years, other drivers at base: "
                               f"{_pc(sv['base']['implied_growth'])} a year")
    elif price and value is not None:
        f["implied_growth"] = "Reverse DCF: no flat revenue growth between -30% and +80% a year reconciles base-case fair value to CMP"
    if not v["error"]:
        val, dv = doc.valuation, model.VALUATION
        f["wacc"] = f"WACC: {_pc(v['wacc'])}; terminal growth {_pc(v['g'])}"
        if val.wacc_override is not None:
            f["wacc"] += " (WACC override typed by you)"
        else:  # the cost of equity's parts, and which of them nobody chose for this company
            names = {"rf": "the risk-free rate", "erp": "the equity risk premium", "beta": "beta"}
            dflt = [names[k] for k in names if getattr(val, k) == dv[k]]
            f["wacc"] += (f"; cost of equity {_pc(v['ke'])} = {_pc(val.rf)} risk-free + beta {val.beta:g} x {_pc(val.erp)} "
                          "premium" + (f" ({', '.join(dflt)}: the app default, not estimated for this company)" if dflt else
                                       " (set by you)"))
    if sv["base"]["tv_share"] is not None:
        f["tv_share"] = f"Terminal value share of base-case EV: {_pc(sv['base']['tv_share'])}"
    # growth history at the price's own horizon (n years), else the longest run the data has; plus the recent pace
    hz = min(n, len(hist) - 1)
    cs = model.cagrs(hist, labels, hz)
    if cs:
        b = max(cs, key=lambda c: c["value"])
        f[f"best{hz}"] = (f"Best {hz}-year revenue CAGR since {labels[0]}"
                          + (f" (the longest run in the data, shorter than the {n}-year reverse-DCF horizon)" if hz < n else "")
                          + f": {_pc(b['value'])} a year ({b['from']}–{b['to']})")
    for y in sorted({3, hz}):
        cs = model.cagrs(hist, labels, y)
        if cs:
            f[f"last{y}"] = f"Revenue CAGR over the last {y} years ({cs[-1]['from']}–{cs[-1]['to']}): {_pc(cs[-1]['value'])}"
    p0 = out["base"][0]
    for k, name in (("revenue", "Revenue"), ("ebitda", "EBITDA"), ("pat", "PAT")):
        if hist[-1].get(k) is not None:
            f[f"{k}_last"] = f"{name} {last}: {model._cr(hist[-1][k])}"
        f[f"{k}_next"] = f"{name} {years[0]}, base-case forecast: {model._cr(p0[k])}"
    show = {"pct": _pc, "x": "{:.2f}x".format, "days": "{:.0f} days".format}
    for k in model.key_numbers(hist, labels):
        if k["last"] is not None:
            f[f"kn_{k['key']}"] = (f"{k['label']} {k['year']}: {show[k['kind']](k['last'])}"
                                   + (f" (median of the 3 years before: {show[k['kind']](k['typical'])})" if k["typical"] is not None else ""))
    # the margin over the whole history: a cyclical's 3-year median is the wrong window
    ms = [(y, x["ebitda_margin"]) for y, x in zip(labels, model.ratios(hist)) if x["ebitda_margin"] is not None]
    if len(ms) >= 4:
        lo, hi = min(ms, key=lambda t: t[1]), max(ms, key=lambda t: t[1])
        f["range_margin"] = (f"EBITDA margin {labels[0]}–{last}: low {_pc(lo[1])} ({lo[0]}), median "
                             f"{_pc(statistics.median(m for _, m in ms))}, high {_pc(hi[1])} ({hi[0]})")
    if (c := hist[-1]["cash"]) > 2 * max(hist[-2]["cash"], 0.0) and c - hist[-2]["cash"] > 0.05 * hist[-1]["revenue"]:
        f["cash_jump"] = f"Cash {last}: {model._cr(c)}, up from {model._cr(hist[-2]['cash'])} in {labels[-2]}"
    if g := model.share_gap(co):
        f["shares"] = f"Share count: {g['text']}"
    if mo := co["sources"].get("moved_out"):
        f["moved_out"] = (f"Our {last} base leaves out {model._cr(mo['revenue_out'])} of revenue and {model._cr(mo['ebitda_out'])} "
                          f"of EBITDA of a business that was deconsolidated ({mo['reason']}); growth applies to the rest"
                          + "".join(f"; its {w} of {model._cr(mo[k])} leave the opening balance sheet" for k, w in
                                    (("assets_out", "assets"), ("debt_out", "borrowings")) if mo.get(k)))
    nb = v.get("note") or {}
    unit = lambda key, x: f"{x:.0f} days" if key in ("dso", "dio", "dpo") else _pc(x)  # noqa: E731
    ours = lambda key: v["wacc"] if key == "wacc" else v["g"] if key == "g" else avg(key)  # noqa: E731
    for d in nb.get("impact", [])[:5]:
        ends = " and ".join(_rs(x) for x in (d["down"], d["up"]) if x is not None)
        step = f"{d['step']:.0f} days" if d["key"] in ("dso", "dio", "dpo") else f"{d['step'] * 100:g} pp"
        f[f"impact_{d['key']}"] = (f"{d['label']} {step} down and up from base {unit(d['key'], ours(d['key']))}: "
                                   f"base-case fair value {ends} a share")
    for k, b in (nb.get("breakevens") or {}).items():
        name = {"growth": "Flat revenue growth", "ebitda_margin": "EBITDA margin", "wacc": "WACC", "g": "Terminal growth"}[k]
        if b["value"] is None:
            f[f"be_{k}"] = f"No {name if k == 'wacc' else name.lower()} in the range searched reconciles base-case fair value to CMP"
            continue
        f[f"be_{k}"] = (f"Break-even {name if k == 'wacc' else name.lower()} (base-case fair value = CMP): {_pc(b['value'])}"
                        + (" (the base case has no fair value, so this is far outside it)" if value is None
                           else f" (more than twice the base {_pc(ours(k))}: far outside the base case)"
                           if ours(k) > 0 and b["value"] > 2 * ours(k) else ""))
        if k == "ebitda_margin" and len(ms) >= 4 and b["value"] > avg("ebitda_margin"):
            seen = [(y, m) for y, m in ms if m >= b["value"]]
            f["be_margin_seen"] = (f"Years since {labels[0]} with EBITDA margin at or above the {_pc(b['value'])} "
                                   "break-even: " + (", ".join(f"{y} ({_pc(m)})" for y, m in seen) or "none"))
    radar = model.forensic(hist, labels, doc.notes)
    for x in sorted(radar, key=lambda x: model.SEVERITY.index(x["severity"])):  # red first, as the risks rank
        if x["severity"] in SEVERITY_WORD:
            f[f"flag_{x['key']}"] = f"{SEVERITY_WORD[x['severity']]}-severity rule check, {x['title']}: {x['fact']}. {x['detail']}"
        elif x["key"] in ("debt", "cover") and x["severity"] == "ok":  # leverage is a point for every note
            f[f"lev_{x['key']}"] = f"Passed rule check, {x['title']}: {x['fact']}. {x['detail']}"
    oneoffs = model.detect_oneoffs(hist, labels)
    for o in oneoffs:
        if o["year"] in labels[-3:]:
            f[f"oneoff_{o['metric']}_{o['year']}"] = f"Outlier year: {o['note']}"
    f.update(_track_facts(doc, co, v))

    props = {p.get("id"): p for p in doc.proposals}
    reports = {r.id: r for r in doc.reports}
    cites = {}

    def cite(what, src, report):
        file = src.get("file") or (reports[report].file if report in reports else None)
        if file and src.get("quote") and isinstance(src.get("page"), int) and len(cites) < MAX_CITES:
            cites[f"C{len(cites) + 1}"] = {"what": what, "file": file, "page": src["page"], "quote": src["quote"], "report": report}
            return f"C{len(cites)}"
    label = {k: lab for k, lab, _ in model.DRIVERS}
    srcs = doc.assumption_sources.get("base") or {}
    try:
        dflt = model.default_assumptions(hist, exclude=set(doc.excluded_years), labels=labels)
    except ValueError:
        dflt = {}
    fades = model.default_ends(hist, dflt) if dflt else {}
    window = [y for y in labels if y not in doc.excluded_years][-3:]  # the default's 3-year window
    for k in [*srcs, *(k for k in IN_FACTS if k not in srcs)]:
        a, pid = sc["base"].get(k), srcs.get(k)
        if a is None or k not in label:
            continue
        p = props.get(pid) or {}
        c = cite(f"Behind the approved input {label[k]} ({p.get('reasoning', '')[:200]}):", p.get("source") or {}, p.get("report")) \
            if p.get("kind") == "assumption" and not p.get("from_history") else None
        show_k = (lambda x: f"{x:,.0f} days") if k in ("dso", "dio", "dpo") else model._cr if k == "debt_change" else _pc
        path = (", ".join(show_k(x) for x in a["path"]) + " year by year" if a.get("path") else
                show_k(a["start"]) + (f" fading to {show_k(a['end'])}" if a.get("end") is not None else ""))
        rule = pid == "history" or p.get("from_history") or pid is None and k in dflt and abs(a["start"] - dflt[k]) < 1e-9 \
            and (a.get("end") is None if k not in fades else a.get("end") is not None and abs(a["end"] - fades[k]) < 1e-9)
        why = (f"drafted from a document and approved, see {c}" if c else "the analyst's own forecast, from the imported workbook"
               if pid == "analyst" else "the rule default from history" if rule else "set by you")
        if rule and not c:  # a flagged year inside the default's window: say it, and what leaving it out gives
            for o in oneoffs:
                if o["metric"] == k and o["year"] in window and k in model.SKIP_ODD:  # the rule already leaves it out
                    why += f"; leaves out {o['year']}'s flagged {_pc(o['value'])}"
                elif o["metric"] == k and o["year"] in window and o.get("unreliable"):  # no number to cite: it isn't spending
                    why += f"; includes {o['year']}, whose capex from the net-block change is unreliable"
                elif o["metric"] == k and o["year"] in window:
                    why += f"; includes {o['year']}'s flagged {_pc(o['value'])}"
                    with contextlib.suppress(ValueError):
                        why += (f"; {_pc(model.default_assumptions(hist, exclude={*doc.excluded_years, o['year']}, labels=labels)[k])}"
                                f" with {o['year']} left out")
        f[f"in_{k}"] = f"Base input {label[k]}: {path} ({why})"
    for x in doc.flag_notes:
        cite(f"Approved explanation of the {x.get('key')} flag (AI-written): {x.get('summary', '')[:300]}", x,
             (props.get(x.get("proposal")) or {}).get("report"))
    for key, x in doc.notes.items():
        if not isinstance(x, dict):
            continue
        rep = (props.get(x.get("proposal")) or {}).get("report")
        if key.startswith("oneoff:"):
            cite(f"Approved explanation of {key[7:]} (AI-written): {x.get('summary', '')[:300]}", x, rep)
        elif key.startswith("ar:auditor:") and x.get("opinion", "unmodified") == "unmodified" and not x.get("changed"):
            continue  # a clean opinion from the same firm isn't a point; the rule check already says it passed
        elif key.startswith("ar:"):
            for row in (x.get("rows") or [])[:4]:
                amt = f": {model._cr(row['amount'])}" if isinstance(row.get("amount"), (int, float)) else ""
                cite(f"Annual-report note, {x.get('topic')} {x.get('year')}, {row.get('label')}{amt}.",
                     dict(row, file=x.get("file")), rep)
    _guidance_note_context(doc, co, f, cite)
    return co["name"], f, cites


def _track_facts(doc, co, v):
    """What the latest results changed, for the note (5.3): each line and missed driver against the forecast made
    before them, the value range and the growth the price needed then, warning signs lit or cleared since. {} until
    a forecast has been scored against reported years."""
    t = tracking(doc, co, v)
    s = next((r for r in reversed(t["records"]) if r["years"]), None) if t else None
    if not s:
        return {}
    y, was, now, f = s["years"][-1], t["was"], t["now"], {}
    yr, made = y["year"], (s["made_at"] or "")[:10]
    since = f" (forecast saved {made})" if made else ""
    for x in y["lines"]:
        if x["err"] is not None:
            f[f"trk_{x['key']}"] = (f"{x['label']} {yr}: {model._cr(x['actual'])} reported vs the earlier forecast of "
                                    f"{model._cr(x['forecast'])}{since}, {_pc(abs(x['err']))} {'above' if x['err'] > 0 else 'below'} it")
    show = lambda k, x: f"{x:.0f} days" if k in ("dso", "dio", "dpo") else _pc(x)  # noqa: E731
    for x in y["drivers"]:
        if not x["hit"] or x["key"] in ("growth", "ebitda_margin"):
            f[f"trk_in_{x['key']}"] = (f"{x['label']} {yr}: {show(x['key'], x['actual'])} reported vs the "
                                       f"{show(x['key'], x['forecast'])} forecast ({'inside' if x['hit'] else 'outside'} our tolerance)")
    for k, x in (was.get("values") or {}).items():
        if x is not None:
            f[f"was_value_{k}"] = f"{k.capitalize()}-case fair value before the {yr} results: {_rs(x)} a share"
    if was.get("implied") is not None:
        f["was_implied"] = (f"Market-implied RoE before the {yr} results: {_pc(was['implied'])}" if doc.lender else
                            f"Reverse-DCF implied revenue growth before the {yr} results: {_pc(was['implied'])} a year")
    if was.get("price"):
        f["was_price"] = f"CMP when the forecast before the {yr} results was saved: {_rs(was['price'])}"
    ids = lambda xs: {x.get("id"): x.get("name") for x in xs or [] if isinstance(x, dict)}  # noqa: E731
    old, cur = ids(was.get("flags")), ids(now["flags"])
    if lit := [n for k, n in cur.items() if k not in old]:
        f["trk_flags_new"] = f"Red flags raised since the {yr} results: {', '.join(lit)}"
    if gone := [n for k, n in old.items() if k not in cur]:
        f["trk_flags_gone"] = f"Red flags cleared with the {yr} results: {', '.join(gone)}"
    return f


@app.post("/api/note/write")
def write_note(req: ModelDoc):
    """The note's words. The LLM gets only the computed facts and the approved quotes (_thesis_facts); rules check
    every number, reference and quote and the wording (ai.thesis_checks); a failure is sent back once with the reasons,
    then returned as rejected with what failed. Only this endpoint calls the LLM for the note; nothing reads the
    words back into a number. The note carries the inputs hash so the client can tell when it goes stale."""
    if not ai.available():
        raise HTTPException(503, ai.NOT_SET)
    name, facts, cites = _thesis_facts(req)
    cache = {}

    def texts(file, page):
        """The page's texts in every attached document of that name; [] if none is attached, None if none has its text."""
        found = None
        for r in (r for r in req.reports if r.file == file):
            if r.id not in cache:
                try:
                    cache[r.id] = report_pages(r)
                except HTTPException:  # the page text isn't on this machine any more
                    cache[r.id] = None
            if cache[r.id] is not None:
                found = (found or []) + (list(cache[r.id][page - 1]) if 1 <= page <= len(cache[r.id]) else [])
        return found if any(r.file == file for r in req.reports) else []

    prompt, why = ai.thesis_prompt(name, facts, cites), None
    try:
        for rounds in (1, 2):
            reply = ai.merge_repeats(ai.write_thesis(prompt, why))
            checks = ai.thesis_checks(reply, facts, cites, texts)
            if req.lender:
                wrong = any(re.search(r"\b(?:FCFF|WACC|EV/EBITDA|reverse.?DCF|implied revenue growth)\b", text, re.I)
                            for _, text, _, _ in ai.thesis_items(reply))
                checks.append({"name": "Lender valuation terminology", "pass": not wrong,
                               "detail": "The note uses the lender's residual-income model." if not wrong else
                               "Use residual income, Ke and implied RoE; industrial FCFF/WACC or revenue reverse DCF do not describe this model."})
            failed = [c for c in checks if c["pass"] is False]
            if not failed:
                break
            why = "\n".join(f"- {c['name']}: {c['detail']}" for c in failed)
    except ai.LLMError as e:
        raise HTTPException(502, str(e))
    keep = ("headline", "thesis", "priced_in", "risks", "bull_trigger", "bear_trigger", "what_to_watch")
    return {**{k: reply[k] for k in keep}, "facts": facts, "cites": cites, "checks": checks, "rounds": rounds,
            "status": "rejected" if failed else "written", "inputs_hash": inputs_hash(req),
            "written_at": datetime.now().isoformat(timespec="seconds"), "ai": True}


@app.get("/api/sample")
def sample():
    from backend.sample import fake_export  # ponytail: synthetic demo company, swap for a real export later
    buf = io.BytesIO()
    fake_export(buf)
    buf.seek(0)
    return _company_payload(model.parse_export(buf))


class DefaultsRequest(BaseModel):
    company: Company
    excluded_years: list[str] = []
    filings: list[Filing] = []
    notes: dict = {}

    def payload(self):
        try:
            return _company_payload(self.company.model_dump(), self.excluded_years,
                                    [f.model_dump() for f in self.filings], self.notes)
        except ValueError as e:
            raise HTTPException(422, str(e))


@app.post("/api/defaults")
def defaults(req: DefaultsRequest):
    """Defaults with the user's excluded (one-off) years left out, on the history the filings upgrade."""
    return req.payload()["defaults"]


class RestatedRequest(DefaultsRequest):
    year: str = Field(pattern=r"^FY\d{4}$")
    use: bool = True


@app.post("/api/restated")
def restated(req: RestatedRequest):
    _no_lender(req.company, "A lender's years aren't compared for restatement yet.")
    """One click: a year a later filing restated, switched to the restated numbers (or back), by rules from the two
    rows the merge kept (model.use_restated). The dashboard payload for the new company; the client saves it."""
    try:
        co = model.use_restated(req.company.model_dump(), req.year, req.use)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return _company_payload(co, req.excluded_years, [f.model_dump() for f in req.filings], req.notes)


@app.post("/api/company")
def refresh(req: DefaultsRequest):
    """Everything the dashboard derives from the company, again: after a filing is attached or removed."""
    return req.payload()


@app.post("/api/project")
def project(req: ModelRequest):
    co, sc, n, out = req.projection()
    v = req.dcf(co, sc, n, out)
    peers = req.peer_table(co, out["base"][0])
    d_in, d_err = req.deal_inputs()
    return {"years": [model.fy(d, True) for d in model.projected_dates(co, n)], "scenarios": out, "deal_input_error": d_err,
            "valuation": v, "inputs_hash": inputs_hash(req), "peers": peers,
            "deals": None if req.lender else deals.analyse(v, peers, co["hist"][-1], out["base"][0],
                                                           {s: rows[-1]["ebitda"] for s, rows in out.items()},
                                                           d_in.model_dump(), v["period"],
                                                           lbo.operating_case(out["base"], model.expand(sc["base"], n)["tax_rate"]),
                                                           out["base"], co["hist"], model.labels(co["dates"])),
            "risk": stock_risk(req, v, d_in),
            "technicals": technicals.summary(d_in.prices.model_dump()) if d_in.prices else None,
            "quality": None if req.lender else scores.analyse(co["hist"], model.labels(co["dates"]),
                                                              v["price"] * v["shares"] if v["price"] and v["shares"] else None, v["wacc"]),
            "tracking": tracking(req, co, v),
            "analyst": req.analyst_case(co, sc),
            "quarter": (book(co) if req.lender else model).quarter_track(co, out["base"])}


class MergerTargetRequest(BaseModel):
    company: Company
    scenarios: dict[Scenario, dict[str, DriverPath]]
    valuation: Valuation = Valuation()


def stock_risk(req, v, d_in):
    """risk.stock on the prices stored with the model; the observed beta is relevered at the target debt/equity for an
    operating company (a bank's deposits make debt/equity meaningless there)."""
    prices = d_in.prices
    if not prices:
        return None
    target = d_in.market.target_de
    levered = None if req.lender or not v.get("e") else {"tax": v["tax"], "d_e_now": v["d"] / v["e"], "d_e_target": target if target is not None else v["d"] / v["e"]}
    return risk.stock(prices.model_dump(), rf=req.valuation.rf, levered=levered)


def merger_target(req: MergerTargetRequest):
    """The target's numbers for the merger model (merger.target_snapshot): its base case's next three years, price,
    shares, book equity and net debt, as the target's own model has them. An operating company only."""
    if req.company.kind == "lender":
        raise HTTPException(422, "The merger model takes an operating company as the target, not a bank or NBFC.")
    m = ModelRequest(company=req.company, scenarios=req.scenarios, n=merger.YEARS, valuation=req.valuation)
    co, _, _, out = m.projection()
    last, market = model.base_row(co["hist"][-1]), co.get("market") or {}
    return merger.target_snapshot(co["name"], out["base"], req.valuation.shares or market.get("shares"),
                                  req.valuation.price or market.get("price"), last["share_cap"] + last["reserves"],
                                  model._debt(last) - last["cash"] - last["investments"],
                                  last["ebitda"] - (last.get("ebitda_out") or 0.0))


app.post("/api/merger/target")(merger_target)


class TickerRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=30)


def merger_target_yahoo(req: TickerRequest):
    """A target by ticker from Yahoo Finance: no forecast exists, so its last reported year is held flat for the
    merger's three years (a run-rate check); price, shares, book equity and net debt as reported."""
    sym = yahoo.symbol(req.symbol)
    if not sym:
        raise HTTPException(422, "That isn't a ticker: type an NSE symbol (TCS) or a Yahoo ticker (TCS.NS).")
    try:
        q, rows = yahoo.quote(sym), yahoo.fundamentals(sym)
    except yahoo.Unavailable as e:
        raise HTTPException(422, str(e)) from None
    last = rows[-1]
    if not last["shares"]:  # there is no Valuation page to type it on for a target by ticker
        raise HTTPException(422, f"Yahoo has no share count for {sym}: add its statements and choose it from your library.")
    year = model.labels([datetime.fromisoformat(r["year_end"]) for r in rows])[-1]
    snap = merger.target_snapshot(q["name"], [{"pat": last["pat"], "ebitda": last["ebitda"]}] * merger.YEARS, last["shares"], q["price"],
                                  last["reserves"], last["borrowings"] + last["lease"] - last["cash"] - last["investments"], last["ebitda"])
    return {**snap, "basis": f"Yahoo Finance, {sym}: {year} held flat for three years (no forecast); price at {q['as_of']}"}


app.post("/api/merger/target/yahoo")(merger_target_yahoo)


class CsvRequest(BaseModel):
    csv: str = Field(max_length=2_000_000)


def risk_parse(req: CsvRequest):
    """A price CSV as a series, or why it couldn't be read (risk.parse_csv); the client stores the series."""
    return risk.parse_csv(req.csv)


class MarketFetchRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=30)
    range: Literal["1y", "2y", "5y"] = "5y"


def market_fetch(req: MarketFetchRequest):
    """Daily prices with the Nifty, the last price and 52-week range from Yahoo Finance (yahoo.py), or why not."""
    sym = yahoo.symbol(req.symbol)
    if not sym:
        return {"error": "That isn't a ticker: type an NSE symbol (TCS), a BSE code (500325) or a Yahoo ticker (TCS.NS)."}
    try:
        return {**yahoo.history(sym, req.range), "error": None}
    except yahoo.Unavailable as e:
        return {"symbol": sym, "error": str(e)}


class MarketSearchRequest(BaseModel):
    q: str = Field(min_length=1, max_length=60)


def market_search(req: MarketSearchRequest):
    try:
        return {"results": yahoo.search(req.q), "error": None}
    except yahoo.Unavailable as e:
        return {"results": [], "error": str(e)}


QUOTES_MAX = 50  # one coverage page's tickers in one call


class QuotesRequest(BaseModel):
    symbols: list[Annotated[str, Field(pattern=r"^[A-Z0-9&-]{1,20}(\.(NS|BO))?$")]] = Field(min_length=1, max_length=QUOTES_MAX)


def _yahoo_quote(raw):
    try:
        q = yahoo.quote(yahoo.symbol(raw))
        return {"symbol": raw, "price": q["price"], "as_of": q["as_of"], "error": None}
    except Exception as e:  # noqa: BLE001  one odd answer never fails the batch
        why = str(e) if isinstance(e, yahoo.Unavailable) else "Yahoo's answer for this ticker couldn't be read."
        return {"symbol": raw, "price": None, "as_of": None, "error": why}


def market_quotes(req: QuotesRequest):
    """The last price of each ticker from Yahoo Finance (yahoo.quote), for the coverage list's CMPs. A ticker Yahoo
    can't price carries its own error; the rest still come back. `at` is when this check ran."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(_yahoo_quote, dict.fromkeys(req.symbols)))
    return {"quotes": rows, "at": datetime.now().astimezone().isoformat(timespec="seconds")}


class TickerPeersRequest(BaseModel):
    symbols: list[str] = Field(min_length=1, max_length=12)


YAHOO_SOURCE = "Yahoo Finance: reported annual figures; EBITDA = operating income + depreciation (other income left out)"


def _yahoo_peer(raw):
    sym = yahoo.symbol(raw)
    if not sym:
        return {"symbol": raw[:30], "name": raw[:30], "error": "Not a ticker."}
    try:
        q, rows = yahoo.quote(sym), yahoo.fundamentals(sym)
    except yahoo.Unavailable as e:
        return {"symbol": sym, "name": sym, "error": str(e)}
    shares = rows[-1]["shares"]
    dates = [datetime.fromisoformat(r["year_end"]) for r in rows]
    return {"symbol": sym, "name": q["name"], "year": model.labels(dates)[-1], "price": q["price"], "at": q["as_of"],
            "source": YAHOO_SOURCE, "metrics": model.peer_metrics(rows, q["price"], shares)}


def peers_yahoo(req: TickerPeersRequest):
    """Peers by ticker from Yahoo Finance (yahoo.py): each one's last reported years and price as model.peer_metrics
    reads them, or why not. Lenders aren't read this way: their lines (deposits, advances) aren't in Yahoo's set."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as pool:
        return {"rows": list(pool.map(_yahoo_peer, req.symbols))}


class SimilarRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=30)


def peers_similar(req: SimilarRequest):
    sym = yahoo.symbol(req.symbol)
    try:
        return {"symbols": yahoo.similar(sym) if sym else [], "error": None}
    except yahoo.Unavailable as e:
        return {"symbols": [], "error": str(e)}


class RiskHolding(BaseModel):
    name: str = Field(max_length=200)
    weight: FiniteFloat = Field(gt=0)
    series: PriceSeries


class RiskPortfolioRequest(BaseModel):
    holdings: list[RiskHolding] = Field(max_length=60)
    value: FiniteFloat | None = Field(None, ge=0)


def risk_portfolio(req: RiskPortfolioRequest):
    return risk.portfolio([h.model_dump() for h in req.holdings], req.value or 0.0)


class FundFlow(BaseModel):
    date: Day
    amount: FiniteFloat = Field(ge=-1e15, le=1e15)  # beyond this the sums overflow to inf, which JSON can't carry
    index: FiniteFloat | None = Field(None, gt=0)


class FundRequest(BaseModel):
    flows: list[FundFlow] = Field(max_length=fund.MAX_FLOWS)
    nav: FiniteFloat | None = Field(None, ge=0, le=1e15)
    nav_date: Day | None = None
    index: FiniteFloat | None = Field(None, gt=0)


def fund_returns(req: FundRequest):
    return fund.run([f.model_dump() for f in req.flows], req.nav, req.nav_date, req.index)


class MonteCarloRequest(ModelRequest):
    mc: dict | None = None  # montecarlo.DEFAULTS overrides: paths, growth_sd, margin_sd, wacc_sd, g_sd, exit_sd, ebitda_sd, hurdle


def monte_carlo(req: MonteCarloRequest):
    """Fair value per share and the LBO's IRR as distributions (montecarlo.py), on request: about a second of
    re-projection, so it isn't part of every recalculation. Operating companies only."""
    if req.lender:
        raise HTTPException(422, "The Monte Carlo runs on the DCF and the LBO, which don't apply to a bank or NBFC.")
    opts = {k: v for k, v in (req.mc or {}).items() if k in montecarlo.DEFAULTS and isinstance(v, (int, float)) and math.isfinite(v)}
    bounds = {"paths": (100, 5000), "growth_sd": (0, 0.2), "margin_sd": (0, 0.2), "wacc_sd": (0, 0.05), "g_sd": (0, 0.03),
              "exit_sd": (0, 10), "ebitda_sd": (0, 0.5), "hurdle": (-0.5, 1)}
    opts = {k: min(max(v, bounds[k][0]), bounds[k][1]) for k, v in opts.items()}
    co, sc, n, out = req.projection()
    v = req.dcf(co, sc, n, out)
    if v.get("error"):
        raise HTTPException(422, v["error"])
    base = model.expand(sc["base"], n)
    d_in, _ = req.deal_inputs()
    peers = req.peer_table(co, out["base"][0])
    d = deals.analyse(v, peers, co["hist"][-1], out["base"][0], {s: rows[-1]["ebitda"] for s, rows in out.items()}, d_in.model_dump(),
                      v["period"], lbo.operating_case(out["base"], base["tax_rate"]))
    bridge = d["bridge"]
    res = {"dcf": montecarlo.dcf(co["hist"], base, v["period"], v["wacc"], v["g"], bridge, v["price"], opts), "lbo": None}
    if d["lbo"] and not d["lbo"].get("error"):
        res["lbo"] = montecarlo.lbo_irr(d["lbo"]["ebitda0"], lbo.operating_case(out["base"], base["tax_rate"]), d["lbo"]["inputs"], opts)
        res["lbo"]["base_irr"] = d["lbo"]["returns"]["irr"]
    res["base_value"] = v["scenarios"]["base"]["per_share"]
    return res


app.post("/api/montecarlo")(monte_carlo)
app.post("/api/risk/parse")(risk_parse)
app.post("/api/market/fetch")(market_fetch)
app.post("/api/market/search")(market_search)
app.post("/api/market/quotes")(market_quotes)
app.post("/api/peers/yahoo")(peers_yahoo)
app.post("/api/peers/similar")(peers_similar)
app.post("/api/risk/portfolio")(risk_portfolio)
app.post("/api/fund")(fund_returns)


@app.post("/api/export")
def export(req: ModelRequest):
    co, sc, n, out = req.projection()
    safe = re.sub(r"[^\w\- ]+", "", co["name"], flags=re.ASCII).strip() or "company"  # headers are latin-1
    return Response((book(co) if req.lender else model).to_excel(co, sc, n, req.active, req.valuation.model_dump(),
                                                                 req.peer_table(co, out["base"][0]),
                                                                 **({} if req.lender else {"deals_in": req.deal_inputs()[0].model_dump()})),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe} model.xlsx"'})


# ---------- add a company by ticker (5.1): exchange filings by rules, no AI ----------

CACHE = "_cache"  # what the exchange sent, models/_cache/<site>/ ("_": never a slug); prices 15 min, lists 6 h, files kept
FETCH_YEARS, FETCH_QUARTERS = 10, 8  # annual and quarterly results filings read per company
BSE_FILINGS = 24  # BSE's results files read per company (its list doesn't say which are annual, so all are read)


def _bse_pick(got, years, quarters):
    """BSE's parsed results files -> (annual, quarter, basis): the newest annual's basis (consolidated when it has one),
    one file per period, newest first (BSE lists the latest filing first, so a revised one wins)."""
    ann = [x for x in got if x["kind"] == "annual" and x["period_end"]]
    last = max((x["period_end"] for x in ann), default=None)
    cons = any(x["consolidated"] for x in ann if x["period_end"] == last)
    seen, pick = set(), {"annual": [], "quarter": []}
    for x in sorted(got, key=lambda x: x["period_end"] or "", reverse=True):
        k = (x["kind"], x["period_end"])
        if x["kind"] in pick and x["period_end"] and x["consolidated"] == cons and k not in seen:
            seen.add(k)
            pick[x["kind"]].append(x)
    return pick["annual"][:years], pick["quarter"][:quarters], "consolidated" if cons else "standalone"
_clients, _clients_lock = {}, threading.Lock()
# where the exchange and regulator clients keep their cache: the library folder locally; the hosted site sets its own
# temporary folder (demo_server), so a visitor's request never writes where a library would live
CACHE_HOME = None


def _cache(root, name):
    """A client's cache folder: under the library locally; on the hosted site under CACHE_HOME, one folder per library
    root (so two libraries never share a cache), never inside the library itself."""
    if CACHE_HOME is None:
        return root / CACHE / name
    return CACHE_HOME / hashlib.sha1(str(root).encode()).hexdigest()[:12] / name


def nse(root=None):
    """One polite client per library folder (one request a second, shared by every request)."""
    root = root or MODELS
    with _clients_lock:  # two first requests at once must not make two clients (and twice the request rate)
        if root not in _clients:
            _clients[root] = sources.Client(_cache(root, "nse"))
        return _clients[root]


def bse(root=None):
    """BSE's polite client, like nse(): its own cache folder, BSE's hosts only."""
    root = root or MODELS
    with _clients_lock:
        key = (root, "bse")
        if key not in _clients:
            _clients[key] = sources.Client(_cache(root, "bse"), sources.BSE_HOSTS, sources.BSE_HOME, name="BSE",
                                           api=sources.BSE_HEADERS)
        return _clients[key]


def regulators(root=None):
    """SEBI's and RBI's press-release feeds: a polite client of their own, no home page first."""
    root = root or MODELS
    with _clients_lock:
        key = (root, "regulators")
        if key not in _clients:
            _clients[key] = sources.Client(_cache(root, "regulators"), feeds.REG_HOSTS, None, name="SEBI and RBI",
                                           api={"Accept": "application/rss+xml, application/xml, text/xml, */*"})
        return _clients[key]


def quote_of(sym, root=None, **kw):
    """sources.quote from NSE, or from BSE for a scrip code (a company listed only there)."""
    return sources.bse_quote(bse(root), sym, **kw) if sources.is_code(sym) else sources.quote(nse(root), sym, **kw)


def _sym(s):
    try:
        return sources.symbol(s)
    except ValueError as e:
        raise HTTPException(422, str(e))


class SearchRequest(BaseModel):
    q: str = Field(max_length=100)


class SymbolRequest(BaseModel):
    symbol: str = Field(max_length=40)


class FetchRequest(SymbolRequest):
    company: Company | None = None  # Refresh: the open model's company; its years the filings don't cover are kept
    documents: bool = True  # the latest annual report and call transcript too
    fresh: bool = False  # Refresh: "anything new?" needs NSE's answer, not a list kept from before
    separate: bool = False  # "Keep separate": don't fill years from an earlier Excel upload of the same company


@app.post("/api/nse/search")
def nse_search(req: SearchRequest):
    """Companies on NSE matching a name or symbol (POST: only this app's pages can make the server go online)."""
    code = sources.is_code(req.q.strip())
    try:
        found, error = ([] if code else sources.search(nse(), req.q)), None
    except sources.Offline as e:
        found, error = [], str(e)
    if not found:  # nothing on NSE (or NSE refused): BSE, where a scrip code or a BSE-only company is found
        try:
            found = sources.bse_search(bse(), req.q)
        except sources.Offline as e:  # said even when NSE was skipped or had no match: else "NSE has no such share"
            error = f"{error} BSE didn’t answer either ({e})" if error else ("" if code else "No match on NSE. ") + str(e)
        else:
            error = None if found else error
    return {"results": found, "error": error}


@app.post("/api/nse/price")
def nse_price(req: SymbolRequest):
    """Today's price and share count (cached 15 minutes). stale: NSE didn't answer and this is the last one kept."""
    try:
        q = quote_of(_sym(req.symbol))
    except sources.Offline as e:
        raise HTTPException(503, str(e))
    return {"price": q["price"], "shares": q["shares"], "face_value": q["face_value"], "as_of": q["as_of"],
            "at": _ago(q["age"]), "stale": q["age"] >= sources.PRICE_AGE}


def _ago(age):
    # cut to the second: a cached copy's time is stamped in whole seconds (sources.Client.get), so every read of it,
    # however far apart, gives the same second
    return datetime.fromtimestamp(int(datetime.now().timestamp() - (age or 0))).isoformat(timespec="seconds")


def _norm(name):
    """A company name for matching an export to the exchange's: 'Tata Consultancy Services Ltd.' = '... Limited'."""
    return re.sub(r"\b(limited|ltd|the|india|co|company)\b|[^a-z0-9]", "", (name or "").lower())


def _saved_company(name, root=None):
    """The newest saved Excel upload whose name matches, as a dict, or None. A version that was itself added by
    ticker isn't one: its filed years would be compared with themselves."""
    root, want = root or MODELS, _norm(name)
    for m in list_models(root):  # newest first, every version
        if _norm(m["company"]) == want:
            with contextlib.suppress(HTTPException):
                co = load_model(m["id"], root).company
                if not (co.source or {}).get("symbol"):
                    return co.model_dump()
    return None


# NSE's basic industries (or industries) of lenders and insurers, which this model doesn't fit. ponytail: by NSE's
# names; not the "Financial Services" sector, which also holds exchanges, depositories, AMCs and brokers that fit.
LENDER = re.compile(r"\bbanks?\b|non banking|housing finance|microfinance|\b(life|general) insurance\b|financial institution", re.I)
INSURER = re.compile(r"\b(life|general) insurance\b", re.I)  # insurer.py, not lender.py


def _spans(years):
    """[(FY2019, why), (FY2020, why)...] -> "FY2019 to FY2022: why" lines, consecutive years with one reason joined."""
    out = []
    for y, why in sorted(years):
        if out and out[-1][2] == why and int(y[2:]) == int(out[-1][1][2:]) + 1:
            out[-1][1] = y
        else:
            out.append([y, y, why])
    return [f"{a}{'' if a == b else f' to {b}'}: {why}" for a, b, why in out]


def fetch_company(sym, old=None, documents=True, today=None, years=FETCH_YEARS, quarters=FETCH_QUARTERS, fresh=False,
                  separate=False):
    """Build a company from NSE's filings, step by step: yields {"step"} (plain words), {"company": payload} once the
    numbers are ready, {"report"} per document kept, {"note"} for what failed, then {"done"}. Every number comes from the
    filings by rules (model.from_filings); an export company (the open model's, an earlier upload of the same company,
    or the optional local source) fills only the years the filings lack. fresh: Offline unless NSE itself answered
    the filings list (Refresh and "Check all" ask what's new). A bank, NBFC or insurer stops at the quote (model.Lender).
    separate: an earlier Excel upload of the same company is left alone ("Keep separate"), and the new model is named
    "<name> (NSE)" so the library keeps the two apart."""
    c, today, exch, code, nq = nse(), today or datetime.now(), "NSE", None, quarters
    if sources.is_code(sym):  # a BSE scrip code: a company listed only there (or typed by its code)
        c, exch, code = bse(), "BSE", sym
        yield {"step": f"Finding scrip code {sym} on BSE…"}
        q = sources.bse_quote(c, sym)
    else:
        yield {"step": f"Finding {sym} on NSE…"}
        try:
            q = sources.quote(c, sym)
        except sources.Offline as e:  # NSE has no such symbol or refuses: BSE, by the same ticker, same polite rules
            try:
                code = sources.bse_code(bse(), sym)
            except sources.Offline:
                code = None
            if not code:
                raise e
            yield {"step": f"{e} Reading BSE instead: {sym} is scrip code {code} there…"}
            c, exch = bse(), "BSE"
            q = sources.bse_quote(c, code)
    name = q["name"]
    kind = q.get("basic_industry") or q.get("industry") or ""
    # 6.1: a bank, NBFC or housing financier takes the lender template, read standalone (banks file asset quality and
    # CET1 only there, and a consolidated bank carries its insurance arm's policyholder funds), quarters too. An
    # insurer takes insurer.py's, from its standalone annual filings (from FY2025); its quarters aren't read yet
    bank, ins = bool(LENDER.search(kind)), bool(INSURER.search(kind))
    yield {"step": f"Listing {name}’s results filings{' on BSE' if exch == 'BSE' else ''}…"}
    if exch == "BSE":  # BSE's list doesn't say the period or basis: each file is read for them below
        fs, ann, qtr, basis = sources.bse_filings(c, code, fresh, today)[:BSE_FILINGS], [], [], ""
    else:
        fs = sources.filings(c, sym, fresh)
        annual = [f for f in fs if f["kind"] == "annual"]
        cons = bool(annual) and any(f["consolidated"] for f in annual if f["end"] == annual[0]["end"])
        if bank and any(not f["consolidated"] for f in annual if f["end"] == annual[0]["end"]):
            cons = False
        basis = "consolidated" if cons else "standalone"
        ann = [f for f in annual if f["consolidated"] == cons][:years]
        qtr = [] if ins else [f for f in fs if f["kind"] == "quarter" and f["consolidated"] == cons][:quarters]
    notes, read, mappings = [], [], load_mappings(MODELS)

    def grab(f, label):
        try:
            data, _ = c.get(f["url"], None, sources.MAX_XBRL)  # a filed document never changes: cached for good
            x = model.parse_xbrl(data, mappings=mappings)
        except (sources.Offline, ValueError) as e:
            c.path(f["url"]).unlink(missing_ok=True)  # a block page or a bad file: fetched again next time
            notes.append(f"{label} results couldn’t be read: {e}")
            return None
        fid = hashlib.sha1(data).hexdigest()[:12]
        _write(MODELS / FILINGS / f"{fid}.xml", data)  # re-read by rules when a mapping is approved, like an upload
        return {"id": fid, "file": f"{exch} {code or sym} {label} {basis}.xml", **x}

    if ann:
        yield {"step": f"Reading {len(ann)} annual results ({model.fy(ann[-1]['end'])} to {model.fy(ann[0]['end'])})…"}
    for i, f in enumerate(ann):
        yield {"detail": f"{model.fy(f['end'])} ({i + 1} of {len(ann)})"}
        if (x := grab(f, model.fy(f["end"]))) and x["kind"] == "annual":
            read.append(x)
    quarters = []
    if qtr:
        yield {"step": f"Reading the latest {len(qtr)} quarterly results…"}
    for i, f in enumerate(qtr):
        yield {"detail": f"{f['end']:%b %Y} ({i + 1} of {len(qtr)})"}
        if (x := grab(f, f"{f['end']:%b %Y} quarter")) and x["kind"] == "quarter":
            quarters.append(x)
    if exch == "BSE":
        got = []
        if fs:
            yield {"step": f"Reading {len(fs)} results filings from BSE…"}
        for i, f in enumerate(fs):
            yield {"detail": f"filed {f['filed']:%d %b %Y} ({i + 1} of {len(fs)})"}
            if x := grab(f, f"filed {f['filed']:%Y-%m-%d}"):
                got.append(x)
        read, quarters, basis = _bse_pick(got, years, nq)
        for x in read + quarters:
            x["file"] = f"BSE {code} {model.fy(model._iso(x['period_end']))} {x['kind']} {basis}.xml"

    prev = (old or {}).get("source") or {}  # a refreshed model that was fetched before keeps saying where years came from
    twin = None if old or ins else _saved_company(name)  # an insurer's export is refused, so it has no upload
    if twin and (twin.get("kind") == "lender") != bank:  # an upload read as the other kind of company: not its years
        twin = None
    other, whose = (old, "this model") if old else (None if separate else twin, "your earlier Excel upload")
    local = False
    if other is None and local_source is not None and not ins:
        label = getattr(local_source, "LABEL", "a local source")
        yield {"step": f"Reading older years from {label}…"}
        try:
            other, whose, local = (local_source.company(sym, MODELS / CACHE, standalone=True) if bank
                                   else local_source.company(sym, MODELS / CACHE)), label, True
            if (other.get("kind") == "lender") != bank:
                notes.append(f"{label[:1].upper()}{label[1:]} reads as {'a non-lender' if bank else 'a lender'}, "
                             "so its years weren’t used.")
                other = None
        except Exception as e:  # noqa: BLE001  ponytail: optional local source; any failure only means no older years
            notes.append(f"{label[:1].upper()}{label[1:]} couldn’t be read: "
                         f"{e if isinstance(e, (sources.Offline, ValueError)) else f'its layout looks different ({type(e).__name__})'}")
    try:
        filed, skipped = (insurer.from_filings(name, read, q, least=1 if other else 2) if ins else
                          lender.from_filings(name, read, q, least=1 if other else 2, quarters=quarters) if bank else
                          model.from_filings(name, read, quarters + read, q, least=1 if other else 2))
        why = None
    except model.Lender:
        raise
    except ValueError as e:
        filed, skipped, why = None, [], str(e)
    listed = sources._date((q.get("listed") or "")[:11])
    yield {"step": "Putting the history together…"}
    filled, mism, merged = [], [], []
    if filed and other and ins:
        co, filled, mism = insurer.merge(filed, other)
    elif filed and other and bank:
        co, filled, mism = lender.merge(filed, other)
        if filled:
            first = model.fy(filed["dates"][0])
            merged.append(f"{lender.EXPORT_NOTE} ({first}); export years {filled[0]}–{filled[-1]}.")
            if fs := filed.get("fee_split"):
                merged.append(lender.FEE_NOTE.format(span=f"{filled[0]}–{filled[-1]}", year=fs["year"],
                                                     k=model._pct(fs["k"])) + ".")
        if not local:
            co["name"] = other["name"]
    elif filed and other:
        co, filled, mism, merged = model.merge(filed, other, model.tagged_leases(read))
        if not local:
            co["name"] = other["name"]  # the saved model keeps its name, so the library keeps one row for the company
    elif filed:
        co = filed
    elif other:
        co = {**other, "market": {**(other.get("market") or {}), **{k: q[k] for k in ("price", "shares", "face_value") if q[k]}},
              "quarters": None if ins else (lender if bank else model).filing_quarters(quarters + read) or other.get("quarters")}
    else:
        more = [why]
        if listed and listed.year >= today.year - 2:
            more.append(f"{name} listed on NSE in {listed:%b %Y}, so few results are filed yet.")
        if notes:
            more.append("Some filings couldn’t be read, so trying again may help.")
        raise ValueError(" ".join([*more, "An insurer’s Excel export isn’t read, so this waits for its next annual "
                                          "results." if ins else "Upload an Excel export instead."]))
    notes += merged
    # older filings with a P&L but no balance sheet fill the P&L history where nothing else has those years
    co["pl_only"] = None if bank else model.pl_only(read, co["dates"]) or None
    labels = model.labels(co["dates"])
    have = set(labels)
    no_bs = {s["year"] for s in skipped}
    pl_years = {r["year"] for r in co["pl_only"] or ()}
    last = int(labels[-1][2:])
    gaps = [(f"FY{y}", "P&L only: NSE’s results filings for these years carry no balance sheet in XBRL, so the "
             "balance sheet and cash flow are blank" if f"FY{y}" in pl_years else
             "NSE’s results filings for these years carry no balance sheet in XBRL"
             if f"FY{y}" in no_bs else f"listed on NSE in {listed:%b %Y}, so no results before that"
             if listed and listed.year >= y else "no results filing in XBRL on NSE (it starts in 2018-19)")
            for y in range(last - FETCH_YEARS + 1, last + 1) if f"FY{y}" not in have]
    if prev:  # what an earlier fetch found still holds (merge never compares a filed year with itself)
        new = {(m["year"], m["line"]) for m in mism}
        mism = [m for m in prev.get("mismatches") or [] if (m["year"], m["line"]) not in new] + mism
    source = {"symbol": sym, "exchange": exch, **({"bse_code": code} if code else {}), "basis": basis, "industry": q.get("industry"),
              "fetched_at": today.isoformat(timespec="seconds"), "price_at": _ago(q["age"]),
              "years": {y: (prev.get("years") or {}).get(y, model.EXPORT) if y in filled or not filed
                        or (prev.get("years") or {}).get(y) == model.RESTATED_USE else f"{exch} filing" for y in labels},
              "missing": _spans(gaps), "from": (prev.get("from") if old and prev else whose)
              if filled or (not filed and other) else None,
              "mismatches": [{**m, "filing": round(m["filing"], 2), "export": round(m["export"], 2)} for m in mism],
              "notes": notes, "documents": [],
              # restated years with both rows (model.use_restated); an earlier fetch's stay until compared again
              "restated": (new_r := co.pop("restated", None) or []) + [
                  r for r in prev.get("restated") or [] if r.get("year") not in {x["year"] for x in new_r}]}
    co["source"] = source
    # "keep both, separately": a second company, whether the one saved came from an upload or was itself added by
    # ticker (same name would save over it). ponytail: a third copy would meet "<name> (NSE)"; number it if that happens
    if separate and (twin or any(_norm(m["company"]) == _norm(co["name"]) for m in latest_models(MODELS))):
        co["name"] = f"{co['name']} (NSE)"
    payload = _company_payload(co, (), read)
    restated = None if bank else restatements(co, MODELS)
    payload["restated"], payload["fetched"] = restated, {"filings": read}
    yield {"company": payload}
    if not documents:
        yield {"done": True}
        return

    yield {"step": "Looking for the annual report and the latest call transcript…"}
    try:
        # ponytail: from BSE only transcripts and presentations (its announcements); annual reports are attached by hand
        ars = [] if exch == "BSE" else sources.annual_reports(c, sym)
        docs = sources.bse_documents(c, code, today) if exch == "BSE" else sources.documents(c, sym, today)
    except sources.Offline as e:
        yield {"note": f"The documents list couldn’t be read: {e}"}
        ars, docs = [], []
    source["documents"] = [{"date": d["date"].date().isoformat(), "kind": d["kind"], "title": d["title"], "url": d["url"]}
                           for d in docs[:8]] + [{"date": None, "kind": "annual", "title": f"Annual report {a['year']}",
                                                 "url": a["url"]} for a in ars[:3]]
    yield {"documents": source["documents"]}
    want = []
    if ars and ars[0]["pdf"]:
        want.append((ars[0]["url"], f"the {ars[0]['year']} annual report", ars[0]["year"], "annual",
                     f"NSE {sym} annual report {ars[0]['year']}.pdf", None))
    elif ars:
        yield {"note": f"The {ars[0]['year']} annual report on NSE is a zip file; download it from NSE and attach it "
                       "on the Checks page."}
    else:
        yield {"note": "Annual reports aren’t read from BSE; download the PDF from BSE and attach it on Documents."
               if exch == "BSE" else "NSE has no annual report for this company yet (it may have listed this year)."}
    t = next((d for d in docs if d["kind"] == "transcript"), None)
    if t:
        want.append((t["url"], f"the {t['date']:%d %b %Y} call transcript", sources.fy_of(t["date"]), "transcript",
                     f"NSE {sym} call transcript {t['date']:%Y-%m-%d}.pdf", f"{t['date']:%Y-%m-%d}"))
    else:
        yield {"note": "No earnings-call transcript filed on NSE in the last two years."}
    for url, what, year, kind, file, date in want:
        yield {"step": f"Downloading {what}…"}
        try:
            data, _ = c.get(url, None, MAX_PDF)
            yield {"detail": f"reading {len(data) / 1048576:.1f} MB of pages"}
            yield {"report": keep_report(data, file, year, kind, date)}
        except (sources.Offline, ValueError) as e:
            c.path(url).unlink(missing_ok=True)  # an unreadable or cut-off file: fetched again next time
            yield {"note": f"Couldn’t keep {what}: {e}"}
    yield {"done": True}


@app.post("/api/nse/fetch")
def nse_fetch(req: FetchRequest):
    """fetch_company as a stream of JSON lines, so the page can show each step and stop it (closing the request stops
    it at the next step; what was downloaded stays cached, so trying again is quick)."""
    sym = _sym(req.symbol)
    return _stream(fetch_company(sym, req.company.model_dump() if req.company else None, req.documents, fresh=req.fresh,
                                 separate=req.separate),
                   f"building {sym}", "upload an Excel export instead")


def _stream(events, doing, instead):
    """A generator of events as JSON lines; a failure ends the stream with {"error"} (the status line is already sent),
    "final" when trying again won't change it (no such symbol, too few years) and "lender" for a bank or insurer."""
    def lines():
        try:
            for ev in events:
                yield json.dumps(jsonable_encoder(ev), allow_nan=False) + "\n"
        except (sources.Offline, ValueError) as e:
            yield json.dumps({"error": str(e), "final": isinstance(e, (ValueError, sources.NotFound)),
                              "lender": isinstance(e, model.Lender)}) + "\n"
        except HTTPException as e:
            yield json.dumps({"error": str(e.detail)}) + "\n"
        except Exception as e:  # noqa: BLE001
            yield json.dumps({"error": f"Something went wrong {doing}: {type(e).__name__}. Try again, or {instead}."}) + "\n"
    return StreamingResponse(lines(), media_type="application/x-ndjson")


# ---------- US companies by ticker: the SEC's free public data (sec.py), prices from Yahoo ----------

def sec_client(root=None):
    """The SEC's polite client, like bse(): its own cache folder, the SEC's hosts only, SEC_USER_AGENT as its name."""
    root = root or MODELS
    with _clients_lock:
        key = (root, "sec")
        if key not in _clients:
            _clients[key] = sec.Client(_cache(root, "sec"))
        return _clients[key]


def _us(t):
    try:
        return sec.ticker(t)
    except ValueError as e:
        raise HTTPException(422, str(e))


def fetch_us(t, old=None, today=None, fresh=False):
    """A US company from its 10-K and 10-Q figures at the SEC, by rules (sec.filings, then model.from_filings as for
    an Indian company's filings), with Yahoo's price in US$: yields {step}, {company: payload}, {done}, like
    fetch_company. A bank, lender or insurer is refused (ValueError). fresh: the SEC itself must answer (Refresh)."""
    c, today, age = sec_client(), today or datetime.now(), 0 if fresh else sec.FACTS_AGE
    yield {"step": f"Finding {t} at the SEC…"}
    cik, tick = sec.cik_of(c, t)
    sub, _ = c.json(sec.SUBMISSIONS.format(cik), age, stale=not fresh)
    name, tick = sub.get("name") or t, tick or next(iter(sub.get("tickers") or ()), None)
    if sec.lender_sic(sub.get("sic")):
        raise ValueError(f"{name} is a bank, lender or insurer ({sub.get('sicDescription') or 'SIC ' + str(sub.get('sic'))}). "
                         + sec.NOT_LENDERS)
    yield {"step": f"Reading {name}’s 10-K and 10-Q figures…"}
    try:
        facts = json.loads(c.get(sec.FACTS.format(cik), age, sec.MAX_FACTS, check=sources._is_json, stale=not fresh)[0])
    except sources.NotFound:
        raise ValueError(f"{name} has no XBRL figures at the SEC (it may be too new to have filed any).") from None
    annual, quarter = sec.filings(facts)
    if not annual:
        raise ValueError(f"{name} has no 10-K figures in US-GAAP at the SEC: a foreign company filing under IFRS "
                         "(Form 20-F) isn't read, and a new listing may have no 10-K yet.")
    notes = ["Amounts are in US$ million and shares in millions. Each year is as last filed: a later 10-K’s "
             "restated figure wins. Other income is everything between operating income and profit before tax "
             "except interest, so EBITDA is operating income plus depreciation and amortisation."]
    shares, as_of, how = sec.shares(facts)
    if shares:
        notes.append(f"Shares outstanding: {shares:,.1f} million on {as_of}, from the {how}.")
    price = None
    if tick:
        yield {"step": f"Today’s price for {tick} from Yahoo Finance…"}
        try:
            price = yahoo.quote(tick, "USD")["price"]
        except yahoo.Unavailable as e:
            notes.append(f"No price yet: {e} Type it on DCF valuation.")
    co, skipped = model.from_filings(name, annual, quarter + annual, {"price": price, "shares": shares})
    co["currency"] = "USD"
    if old:
        co["name"] = old["name"]  # Refresh: the saved model keeps its name, so the library keeps one row
    co["pl_only"] = model.pl_only(annual, co["dates"]) or None
    labels, by_end = model.labels(co["dates"]), {x["period_end"]: x for x in annual}
    co["source"] = {
        "symbol": "", "ticker": tick, "cik": cik, "exchange": "SEC", "basis": "consolidated",
        "industry": sub.get("sicDescription"), "fetched_at": today.isoformat(timespec="seconds"),
        "price_at": _ago(0) if price else None,
        "years": {y: f"SEC 10-K (year to {by_end[d.date().isoformat()]['date']})" for y, d in zip(labels, co["dates"])},
        "missing": [f"{s['year']}: {s['why']}" for s in skipped], "from": None, "mismatches": [], "notes": notes,
        "documents": [{"date": x["filed"], "kind": "annual", "title": f"10-K for {model.fy(model._iso(x['period_end']))}",
                       "url": sec.filing_link(cik, x["accn"])} for x in annual if x["accn"]]}
    read = sec.attached(cik, annual)
    payload = _company_payload(co, (), read)
    payload["restated"], payload["fetched"] = restatements(co, MODELS), {"filings": read}
    yield {"company": payload}
    yield {"done": True}


class UsRequest(BaseModel):
    symbol: str = Field(max_length=20)  # a US ticker or the SEC's CIK number
    company: Company | None = None  # Refresh: the open model's company (its name is kept)
    fresh: bool = False


@app.post("/api/us/fetch")
def us_fetch(req: UsRequest):
    """fetch_us as a stream of JSON lines, as /api/nse/fetch."""
    t = _us(req.symbol)
    return _stream(fetch_us(t, req.company.model_dump() if req.company else None, fresh=req.fresh),
                   f"building {t}", "try again in a minute")


@app.post("/api/us/price")
def us_price(req: UsRequest):
    """Today's price in US$ from Yahoo Finance (the share count comes with the filings)."""
    try:
        q = yahoo.quote(_us(req.symbol), "USD")
    except yahoo.Unavailable as e:
        raise HTTPException(503, str(e))
    return {"price": q["price"], "shares": None, "face_value": None, "as_of": q["as_of"], "at": _ago(0), "stale": False}


# ---------- tracking new results (5.3): rules only, no AI ----------

def _lit(req, co):
    """The warning signs lit now (red and amber rule checks): [{id, name}]."""
    labels = model.labels(co["dates"])
    if req.lender:
        checks = model.rule_checks(co["hist"], labels, [], book(co).data_checks(co), req.notes,
                                   book(co).forensic(co["hist"], labels, req.notes))
        return [{"id": c["id"], "name": c["name"]} for c in checks if c["status"] in ("red", "amber")]
    checks = model.rule_checks(co["hist"], labels, model.detect_oneoffs(co["hist"], labels),
                               model.data_checks(req.company.model_dump()), req.notes)
    return [{"id": c["id"], "name": c["name"]} for c in checks if c["status"] in ("red", "amber")]


def track_record(doc: "ModelDoc", new_years=(), now=None):
    """The base forecast as it stands, before new results replace the company: model.forecast_record plus the value
    range, the growth the price needs, the lit warning signs and whether a note was written."""
    co, sc, n, out = doc.projection()
    ex = {s: model.expand(sc[s], n) for s in model.SCENARIOS}
    cover = _coverage(out, co, ex, doc.valuation.model_dump())
    eng = book(co) if doc.lender else model
    return {**eng.forecast_record(co, ex["base"], out["base"]), "made_at": doc.saved_at,
            "recorded_at": (now or datetime.now()).isoformat(timespec="seconds"), "new_years": list(new_years),
            "values": cover["values"], "price": cover["price"], "implied": cover["implied"], "growth": cover["growth"],
            "flags": _lit(doc, co), "note": bool(doc.note), "kept": []}


def with_results(doc: "ModelDoc", company, filings=(), now=None):
    """The document with a refreshed company when it brings new reported years or a later quarter, else None. New
    years first record the forecast they replace (track_record); the assumptions never change here. Returns (doc or
    None, new year labels, the new last quarter end or None)."""
    new = Company.model_validate(company)
    have = {str(d)[:7] for d in doc.company.dates}
    years = [y for y, d in zip(model.labels(new.dates), new.dates) if str(d)[:7] not in have and d > doc.company.dates[-1]]
    q_end = lambda c: c.quarters.dates[-1] if c.quarters and c.quarters.dates else None  # noqa: E731
    q = q_end(new) if q_end(new) and (not q_end(doc.company) or q_end(new) > q_end(doc.company)) else None
    if not years and not q:
        return None, [], None
    d = doc.model_copy(deep=True)
    if years and not any(r.get("last") == model.labels(doc.company.dates)[-1] for r in d.track):
        d.track = [*d.track, track_record(doc, years, now)][-model.MAX_TRACK:]
    d.company = new.model_copy(update={"name": doc.company.name})  # the library keeps one row per company
    if q and not years:  # a new quarter alone: when it came in, so the list can say "new results" until you review
        d.company.source = {**(d.company.source or {}), "quarter_added": {"end": q.date().isoformat(),
                                                                          "at": (now or datetime.now()).isoformat(timespec="seconds")}}
    d.reviewed_at = None  # new numbers: back to draft, as any change of filings does in the app
    ids = {f.id for f in d.filings}
    d.filings = [*d.filings, *(Filing.model_validate(f) for f in filings if f["id"] not in ids)]
    return d, years, q


def tracking(req, co, v):
    """The saved forecasts scored against the years now reported (model.track), the rules proposals the latest results
    raise (model.track_proposals, against today's rule defaults) and what changed since: value range, the growth the
    price needs, warning signs. None until a forecast has been recorded."""
    if not req.track:
        return None
    if req.lender:
        rec, sv = req.track[-1], v["scenarios"]
        return {**book(co).track(req.track, co), "proposals": [],
                "was": {k: rec.get(k) for k in ("last", "made_at", "recorded_at", "new_years", "values", "price", "implied", "flags", "note")},
                "now": {"values": {s: sv[s]["per_share"] if (sv[s]["per_share"] or 0) > 0 else None
                                   for s in model.SCENARIOS}, "price": v["price"],
                        "implied": v["implied_roe"], "flags": _lit(req, co)}}
    labels = model.labels(co["dates"])
    try:
        d = model.default_assumptions(co["hist"], exclude=set(req.excluded_years), labels=labels)
    except ValueError:
        d = {}
    scored = model.track(req.track, co)
    base = {k: p.model_dump() for k, p in req.scenarios["base"].items()}
    rec, sv = req.track[-1], v["scenarios"]
    odd = {(o["metric"], o["year"]) for o in model.detect_oneoffs(co["hist"], labels)}
    return {**scored, "proposals": model.track_proposals(scored, req.track, base, d, odd),
            "was": {k: rec.get(k) for k in ("last", "made_at", "recorded_at", "new_years", "values", "price", "implied", "flags", "note")},
            "now": {"values": {s: sv[s]["per_share"] for s in model.SCENARIOS}, "price": v["price"],
                    "implied": sv["base"].get("implied_growth"), "flags": _lit(req, co)}}


class ApplyRequest(BaseModel):
    doc: ModelDoc
    company: Company
    filings: list[Filing] = []


@app.post("/api/track/apply")
def track_apply(req: ApplyRequest):
    """Refresh found results: the document with the new company, its filings and (for new years) the forecast they
    replace, recorded. Nothing is fetched and no assumption changes; the client saves it as usual."""
    d, years, q = with_results(req.doc, req.company.model_dump(mode="json"), [f.model_dump() for f in req.filings])
    return {"doc": d and d.model_dump(mode="json"), "years": years, "quarter": q and q.isoformat()[:10]}


def check_all(today=None):
    """Every company added by ticker, newest version each: fetch its results (fetch_company, no documents), and when
    there are new ones save today's version with them (with_results). Yields {step}, {result: {id, company, status
    new | none | skipped | failed, text}}, {done}. Stopping keeps what was saved so far."""
    todo = latest_models(MODELS)
    for i, m in enumerate(todo):
        row = {"id": m["id"], "company": m["company"]}
        try:
            doc = load_model(m["id"])
        except HTTPException:
            continue
        sym = (doc.company.source.get("symbol") if doc.company.source else None)
        us = (doc.company.source or {}).get("exchange") == "SEC" and doc.company.source.get("ticker")  # a US company
        if not sym and not us:
            yield {"result": {**row, "status": "skipped", "text": "From an Excel export, so there is no NSE symbol to check."}}
            continue
        yield {"step": f"Checking {m['company']} ({i + 1} of {len(todo)})…"}
        try:
            p = next(e["company"] for e in (fetch_us(us, doc.company.model_dump(), today, fresh=True) if us else
                                             fetch_company(_sym(sym), doc.company.model_dump(), False, today, fresh=True))
                     if "company" in e)
            d, years, q = with_results(doc, p["company"], p["fetched"]["filings"], today)
            if d is not None:
                mid, at = save_model(d, now=today)
        except Exception as e:  # noqa: BLE001  an odd filing or a failed save skips this company, not the rest
            # what the list still shows for it: the results as last read from NSE
            why = getattr(e, "detail", None) or (e if isinstance(e, (sources.Offline, ValueError)) else
                                                 f"an unexpected error ({type(e).__name__})")
            yield {"result": {**row, "status": "failed", "text": f"Couldn’t check: {why}",
                              "kept": doc.company.source.get("fetched_at") or doc.saved_at}}
            continue
        if d is None:
            yield {"result": {**row, "status": "none", "text": "No new results."}}
            continue
        what = f"{', '.join(years)} results" if years else f"the quarter to {q:%b %Y}"
        yield {"result": {**row, "id": mid, "saved_at": at, "status": "new",
                          "text": f"Added {what}. Your assumptions haven’t changed."}}
    yield {"done": True}


CHECKING = threading.Lock()  # one check of every company at a time: yours (Check all) or the scheduled one


def _one_check(events):
    """events (check_all) while holding CHECKING, or one error event when a check is already running."""
    if not CHECKING.acquire(blocking=False):
        raise ValueError("A scheduled check is running now; its results appear in the list when it finishes.")
    try:
        yield from events
    finally:
        CHECKING.release()


@app.post("/api/track/check")
def track_check():
    """check_all as JSON lines; closing the request stops it after the company in hand."""
    return _stream(_one_check(check_all()), "checking for new results", "use Refresh on each company")


# ---------- scheduled checks: prices and new results in the background, rules only ----------

AUTO = "auto.json"  # library root: {"enabled": bool, "last": {started_at, done_at, prices, new: [{id, company, saved_at, text}], failed}}
AUTO_EVERY = 24 * 3600  # seconds between scheduled runs while the app runs
AUTO_START = 3600  # on start, a run only when the last one is older than this, so restarts don't poll NSE again
AUTO_TICK = 300  # seconds between looks at the clock and the setting
# ponytail: a fixed day from the last run, not a market-hours schedule; results land within a day of filing


def auto_state(root=None):
    """The scheduled-check setting and the last run's summary; on (and never run) when there's no file yet."""
    try:
        a = json.loads(((root or MODELS) / AUTO).read_bytes())
        if isinstance(a, dict):
            return {"enabled": a.get("enabled") is not False, "last": a.get("last") if isinstance(a.get("last"), dict) else None}
    except (OSError, ValueError):
        pass
    return {"enabled": True, "last": None}


def auto_due(state, now, start=False):
    """Whether a scheduled run is due: on, and the last finished run is older than a day (an hour at app start)."""
    if not state["enabled"]:
        return False
    done = (state["last"] or {}).get("done_at")
    try:
        age = (now - datetime.fromisoformat(done)).total_seconds() if done else None
    except ValueError:
        age = None
    return age is None or age >= (AUTO_START if start else AUTO_EVERY)


def auto_run(root=None, now=None):
    """One scheduled run: today's prices (refresh_prices), then new results for every company added by ticker
    (check_all, which saves a version only when there are new ones; assumptions never change). Rules only, the same
    polite client and cache as the buttons. Returns the summary kept in auto.json, or None when a check was running."""
    root = root or MODELS
    if not CHECKING.acquire(blocking=False):
        return None
    try:
        started = (now or datetime.now()).isoformat(timespec="seconds")
        prices, new, failed, fired, held = {}, [], 0, 0, 0
        try:
            prices = next((e for e in refresh_prices(root, now) if "done" in e), {})
            for e in check_all(now):
                r = e.get("result") or {}
                if r.get("status") == "new":
                    new.append({k: r.get(k) for k in ("id", "company", "saved_at", "text")})
                failed += r.get("status") == "failed"
            held = holding_scheduled(root, now)  # shareholding, at most once a quarter per company
            fired = alerts_scheduled(root)  # your alerts, on the fresh prices, results and shareholding
        except Exception:  # noqa: BLE001  a run that died is still a run: it waits a day like a finished one
            failed = -1
        last = {"started_at": started, "done_at": datetime.now().isoformat(timespec="seconds"),
                "prices": {k: prices.get(k) for k in ("checked", "missed", "stopped")}, "new": new, "failed": failed,
                "alerts": fired, "holding": held}
        _write(root / AUTO, json.dumps({**auto_state(root), "last": last}).encode())
        return last
    finally:
        CHECKING.release()


def _auto_loop(stop, root=None):
    start, tried = True, None
    while not stop.is_set():
        try:
            now = datetime.now()
            # tried: a run that died before writing auto.json (a full disk) still waits its day, not the next tick
            if auto_due(auto_state(root), now, start) and (
                    tried is None or (now - tried).total_seconds() >= (AUTO_START if start else AUTO_EVERY)):
                tried = now
                auto_run(root)
        except Exception:  # noqa: BLE001  ponytail: a failed run waits for the next tick; the list shows the last good one
            pass
        start = False
        stop.wait(AUTO_TICK)


_AUTO_STOP = threading.Event()


@app.on_event("startup")
def _auto_start():
    """The scheduled checks run in a background thread while the app runs (AUTO_CHECKS=0 never starts it)."""
    if os.environ.get("AUTO_CHECKS") != "0":
        threading.Thread(target=_auto_loop, args=(_AUTO_STOP,), name="scheduled-checks", daemon=True).start()


@app.on_event("shutdown")
def _auto_end():
    _AUTO_STOP.set()


class AutoSetting(BaseModel):
    enabled: bool


@app.get("/api/auto")
def auto_get():
    """The setting, whether a run is going on now, the last run and when the next is due."""
    a = auto_state()
    done = (a["last"] or {}).get("done_at")
    nxt = None
    if a["enabled"] and done:
        with contextlib.suppress(ValueError):
            nxt = datetime.fromtimestamp(datetime.fromisoformat(done).timestamp() + AUTO_EVERY).isoformat(timespec="seconds")
    return {**a, "running": CHECKING.locked(), "next_at": nxt}


@app.post("/api/auto")
def auto_set(s: AutoSetting):
    a = auto_state()
    _write(MODELS / AUTO, json.dumps({**a, "enabled": s.enabled}).encode())
    return auto_get()


# ---------- watchlist (5.4): the coverage page's prices and history, rules only ----------

WATCH = "watch.json"  # library root (list_models reads only */*.json): {"symbols": [...], "history": {slug: [...]}}
WATCH_MAX = 100  # tickers watched without a model
HISTORY_MAX = 750  # ponytail: one point a day per company (about three years), oldest dropped; a file per company past that
TRIES = 2  # failed price checks in a row before the rest are left for later (NSE down or refusing)


def _watch(root=None, strict=False):
    """The watch file, or an empty one. strict: a damaged file is a 409, so a write never replaces it."""
    p = (root or MODELS) / WATCH
    try:
        w = json.loads(p.read_bytes())
        if isinstance(w, dict) and isinstance(w.get("symbols"), list) and isinstance(w.get("history"), dict):
            return w
    except FileNotFoundError:
        return {"symbols": [], "history": {}}
    except (OSError, ValueError):
        pass
    if strict:
        raise HTTPException(409, f"{WATCH} in the models folder is damaged; move it away and try again.")
    return {"symbols": [], "history": {}}


def _live(root, sym):
    """The last NSE quote kept for a symbol, however old, without going online; None when there's none or no price."""
    if not sym:
        return None
    try:
        q = quote_of(sources.symbol(sym), root, cached=True)
    except (sources.Offline, ValueError):
        return None
    return q if q["price"] else None


def _live_price(doc, root):
    """The cached quote a saved ticker model shows instead of its saved CMP (None when the price is typed or none)."""
    return None if doc.valuation.price is not None else _live(root, (doc.company.source or {}).get("symbol"))


def watchlist(root=None):
    """Watched tickers with their cached price, and the daily price-against-value history per company."""
    root = root or MODELS
    w = _watch(root)
    out = []
    for x in w["symbols"]:
        q = _live(root, x.get("symbol"))
        out.append({"symbol": x.get("symbol"), "name": x.get("name"), "added_at": x.get("added_at"),
                    "price": q and q["price"], "at": q and _ago(q["age"]), "industry": q and q["industry"]})
    return {"watch": out, "history": w["history"]}


def watch_add(sym, root=None, now=None):
    root = root or MODELS
    w = _watch(root, strict=True)
    if any(x.get("symbol") == sym for x in w["symbols"]):
        return w
    if len(w["symbols"]) >= WATCH_MAX:
        raise HTTPException(422, f"The watchlist holds {WATCH_MAX} tickers; remove one first.")
    q = quote_of(sym, root)  # the name, and proof the symbol trades
    w["symbols"].append({"symbol": sym, "name": q["name"], "added_at": (now or datetime.now()).isoformat(timespec="seconds")})
    _write(root / WATCH, json.dumps(w).encode())
    return w


def snapshot(rows, root=None, now=None):
    """Today's point (price, bear, base, bull per share) for each company's newest version; replaces an earlier one
    from today, so a company has at most one point a day."""
    root = root or MODELS
    w, day = _watch(root, strict=True), (now or datetime.now()).date().isoformat()
    for m in rows:
        v = m.get("values") or {}
        if m.get("price") is None or v.get("base") is None:
            continue
        r = lambda x: None if x is None else round(x, 2)  # noqa: E731
        pts = [p for p in w["history"].get(slug_of(m["id"]), []) if p[0] != day]
        w["history"][slug_of(m["id"])] = (pts + [[day, r(m["price"]), r(v.get("bear")), r(v["base"]), r(v.get("bull"))]])[-HISTORY_MAX:]
    _write(root / WATCH, json.dumps(w).encode())


def slug_of(model_id):
    return model_id.split("/")[0]


def latest_models(root=None):
    """list_models, newest version of each company only."""
    seen, out = set(), []
    for m in list_models(root):
        if slug_of(m["id"]) not in seen:
            seen.add(slug_of(m["id"]))
            out.append(m)
    return out


def refresh_prices(root=None, now=None):
    """Today's NSE price for every company added by ticker and every watched ticker whose cached quote is over 15
    minutes old (one request a second), then today's history point. Yields {step}, {failed: {symbol, text}}, then
    {done, checked, missed, stopped, left}. Nothing here calls the LLM or changes a saved model."""
    root = root or MODELS
    syms = list(dict.fromkeys([m["symbol"] for m in latest_models(root) if m.get("symbol")] +
                              [x.get("symbol") for x in _watch(root)["symbols"] if x.get("symbol")] +
                              [x["symbol"] for x in _holdings(root)[0]]))
    c, checked, failed, run, stopped = nse(root), 0, 0, 0, False
    todo = [s for s in syms if not ((q := _live(root, s)) and q["age"] < sources.PRICE_AGE)]
    for i, s in enumerate(todo):
        yield {"step": f"Fetching prices from NSE: {s} ({i + 1} of {len(todo)})…"}
        try:
            if quote_of(sources.symbol(s), root)["age"] >= sources.PRICE_AGE:  # the site failed; the cache answered
                raise sources.Offline(f"{'BSE' if sources.is_code(s) else 'NSE'} didn’t answer, so the price shown is the last one kept.")
            checked, run = checked + 1, 0
        except (sources.Offline, ValueError) as e:
            failed, run = failed + 1, run + 1
            yield {"failed": {"symbol": s, "text": str(e)}}
            if run >= TRIES:
                stopped = True
                break
    snapshot(latest_models(root), root, now)
    yield {"done": True, "checked": checked, "missed": failed, "stopped": stopped, "left": len(todo) - checked - failed}


@app.get("/api/watch")
def watch_list():
    return watchlist()


@app.post("/api/watch")
def watch_post(req: SymbolRequest):
    """Watch a ticker without modelling it (its name and price come from NSE once, now)."""
    try:
        watch_add(_sym(req.symbol))
    except sources.Offline as e:
        raise HTTPException(503, str(e))
    return watchlist()


@app.delete("/api/watch/{symbol}")
def watch_delete(symbol: str):
    sym, w = _sym(symbol), _watch(strict=True)
    w["symbols"] = [x for x in w["symbols"] if x.get("symbol") != sym]
    _write(MODELS / WATCH, json.dumps(w).encode())
    return watchlist()


@app.post("/api/watch/prices")
def watch_prices():
    """refresh_prices as JSON lines; closing the request stops it after the price in hand."""
    return _stream(refresh_prices(), "checking prices", "the prices shown are the last ones kept")


# ---------- portfolio (6.3): your holdings against the models, rules only, offline from the cache ----------

PORTFOLIO = "portfolio.json"  # library root (list_models reads only */*.json): {"version": 2, "holdings": [{symbol, qty,
# cost}] (opening positions, no date), "transactions": [Txn]}; a file from before transactions has holdings only
HOLDINGS_MAX = 300
TXNS_MAX = 3000
import functools  # noqa: E402  kept with the portfolio
from datetime import date as _day, timedelta  # noqa: E402
from backend import ledger  # noqa: E402


class Holding(BaseModel):
    symbol: str = Field(max_length=40)
    qty: FiniteFloat = Field(gt=0, le=1e12)
    cost: FiniteFloat = Field(ge=0, le=1e9)  # average cost per share, Rs


class Txn(BaseModel):
    """One transaction (backend/ledger.py): qty and price for a buy, sell or dividend (price = dividend a share,
    charges = tax deducted from it); ratio [new, held] for a bonus (1:1 = one free share for each held) or a split
    (5:1 = each share becomes five)."""
    date: _day
    symbol: Annotated[str, AfterValidator(lambda s: sources.symbol(s))] = Field(max_length=40)
    type: Literal["buy", "sell", "dividend", "bonus", "split"]
    qty: FiniteFloat = Field(0, ge=0, le=1e12)
    price: FiniteFloat = Field(0, ge=0, le=1e9)
    charges: FiniteFloat = Field(0, ge=0, le=1e12)
    ratio: tuple[Annotated[float, Field(gt=0, le=1e6)], Annotated[float, Field(gt=0, le=1e6)]] | None = None

    @model_validator(mode="after")
    def _complete(self):
        if self.type in ("bonus", "split") and not self.ratio:
            raise ValueError(f"a {self.type} needs a ratio, like 1:1")
        if self.type not in ("bonus", "split") and not (self.qty > 0 and (self.price > 0 or self.type == "buy")):
            raise ValueError(f"a {self.type} needs a quantity above 0 and a price")
        if self.type in ("buy", "sell", "dividend") and self.date > datetime.now(events.IST).date():
            raise ValueError(f"a {self.type} dated {self.date} is in the future: check the year")
        return self


class Holdings(BaseModel):
    holdings: list[Holding] = Field(max_length=HOLDINGS_MAX)
    transactions: list[Txn] | None = Field(None, max_length=TXNS_MAX)  # None on a save: the kept ones stay


class Paste(BaseModel):
    text: str = Field(max_length=500_000)
    replace: bool = False  # True: the pasted lines become the portfolio; False: added to it


def _holdings(root=None, strict=False):
    """(holdings, transactions, damaged). A file from before transactions reads with none (it is written in the new
    shape on the next save). A damaged file reads as empty; strict makes it a 409, so a write never replaces it."""
    p = (root or MODELS) / PORTFOLIO
    try:
        f = Holdings.model_validate_json(p.read_bytes()).model_dump(mode="json")
        return f["holdings"], f["transactions"] or [], False
    except FileNotFoundError:
        return [], [], False
    except (OSError, ValidationError):
        if strict:
            raise HTTPException(409, f"{PORTFOLIO} in the models folder is damaged; move it away and try again.")
        return [], [], True


def merge(holdings):
    """One line per symbol (checked by sources.symbol): a repeated symbol adds its quantity at the weighted average cost."""
    out = {}
    for h in holdings:
        sym = _sym(h["symbol"])
        if sym in out:
            o = out[sym]
            q = o["qty"] + h["qty"]
            out[sym] = {"symbol": sym, "qty": q, "cost": (o["qty"] * o["cost"] + h["qty"] * h["cost"]) / q}
        else:
            out[sym] = {"symbol": sym, "qty": h["qty"], "cost": h["cost"]}
    if len(out) > HOLDINGS_MAX:
        raise HTTPException(422, f"A portfolio holds up to {HOLDINGS_MAX} companies.")
    return list(out.values())


def _number(x):
    v = float(re.sub(r"^(rs\.?|inr|₹)", "", x.strip().lower().replace(",", "").replace(" ", "")))  # ValueError for words
    if not math.isfinite(v):
        raise ValueError
    return v


HEAD_ROLES = (  # a broker export's header, its letters only, lowercased -> the column's role
    ("symbol", lambda n: n.startswith(("instrument", "symbol", "tradingsymbol", "scrip", "stock"))),
    # an exact quantity first: 'quantity long term' or 'quantity pledged' beside it would corrupt the position
    ("qty", lambda n: n in ("qty", "quantity", "quantityavailable", "availableqty")),
    ("cost", lambda n: n.startswith(("avg", "average")) and ("cost" in n or "price" in n) or n.startswith("buyav")),
)


def parse_holdings(text):
    """'symbol,qty,cost' per line (comma or tab; a number with Indian grouping in quotes; Rs/₹ allowed) -> (holdings,
    errors [{line, text}]). A first line with no number is a header: a broker's holdings export is read by its column
    names (Instrument, Qty., Avg. cost; the other columns ignored). Nothing is merged or saved here."""
    out, errors, cols, width = [], [], (0, 1, 2), None
    split = lambda line: [x.strip() for x in (line.split("\t") if "\t" in line else next(csv.reader([line])))]  # noqa: E731
    lines = [(i, line) for i, line in enumerate(text.splitlines(), 1) if line.strip()]
    roles = lambda head: {role: next((j for j, n in enumerate(map(ledger.head_name, head)) if ok(n)), None) for role, ok in HEAD_ROLES}  # noqa: E731
    # an Excel export may put a title, the client and a date above its header
    at = next((k for k, (_, line) in enumerate(lines[:ledger.HEAD_LINES]) if None not in roles(split(line)).values()), 0)
    lines = lines[at:]
    if lines:
        head = split(lines[0][1])
        if not any(_is_number(x) for x in head):
            found = roles(head)
            missing = [role for role, j in found.items() if j is None]
            if missing and len(head) != 3:
                what = {"symbol": "symbol (Instrument)", "qty": "quantity (Qty.)", "cost": "average cost (Avg. cost)"}
                return [], [{"line": lines[0][0], "text": f"the header has no {' or '.join(what[m] for m in missing)} column"}]
            if not missing:
                cols, width = (found["symbol"], found["qty"], found["cost"]), len(head)
            lines = lines[1:]
    for i, line in lines:
        parts = split(line)
        if width is not None and (len(parts) <= cols[0] or re.match(r"((grand\s*)?totals?\b|$)", parts[cols[0]], re.I)):
            continue  # under a broker's header: a total, a note or an empty row
        if width is None and len(parts) != 3 or width is not None and len(parts) < max(cols) + 1:
            errors.append({"line": i, "text": f"needs 3 values (symbol, quantity, average cost), found {len(parts)}" + (
                "; put a number with commas in quotes (\"1,250\")" if len(parts) > 3 else "")})
            continue
        try:
            qty, cost = _number(parts[cols[1]]), _number(parts[cols[2]])
        except ValueError:
            errors.append({"line": i, "text": "quantity and average cost must be numbers"})
            continue
        try:
            sym = sources.symbol(parts[cols[0]])
        except ValueError as e:
            errors.append({"line": i, "text": str(e)})
            continue
        if not 0 < qty <= 1e12 or not 0 <= cost <= 1e9:
            errors.append({"line": i, "text": "quantity must be above 0 and average cost 0 or more"})
            continue
        out.append({"symbol": sym, "qty": qty, "cost": cost})
    return out, errors


def _is_number(x):
    try:
        _number(x)
        return True
    except ValueError:
        return False


def errors_text(errors, most=10):
    """'Lines 1-6: same text; Line 8: other text': lines with the same complaint said once."""
    by = {}
    for e in errors:
        by.setdefault(e["text"], []).append(e["line"])
    span = lambda ls: f"Line {ls[0]}" if len(ls) == 1 else (  # noqa: E731
        f"Lines {ls[0]}-{ls[-1]}" if ls[-1] - ls[0] == len(ls) - 1 else f"Lines {', '.join(map(str, ls))}")
    parts = [f"{span(ls)}: {t}" for t, ls in by.items()]
    return "; ".join(parts[:most]) + (f"; and {len(parts) - most} more." if len(parts) > most else ".")


def _hmean(pairs):
    """Weighted harmonic mean of a multiple over x > 0 (Σ w ÷ Σ w/x: total value over look-through earnings), and the
    weight it covers."""
    pos = [(w, x) for w, x in pairs if x is not None and x > 0]
    return (sum(w for w, _ in pos) / sum(w / x for w, x in pos), sum(w for w, _ in pos)) if pos else (None, 0.0)


def portfolio(root=None):
    """Every holding at CMP (its model's, else the last cached quote: never online) against its model: market value,
    weight, P&L, base-case FV and upside, multiples, NSE sector, red flags, new results; then the totals, look-through
    multiples (P/E on all, EV/EBITDA without lenders, P/B on lenders), sector exposure and concentration. Weights are
    of the market value that has a CMP. Rules only: never calls the LLM."""
    root = root or MODELS
    opening, txns, damaged = _holdings(root)
    hs = ledger.holdings_of(ledger.book(opening, txns))
    rows_of = {m["symbol"]: m for m in latest_models(root) if m.get("symbol")} if hs else {}
    # ponytail: a model is matched by its NSE symbol; one built from an Excel export alone has none, so it shows
    # "no model yet" until it is refreshed by ticker
    rows = []
    for h in hs:
        m = rows_of.get(h["symbol"])
        q = None if m else _live(root, h["symbol"])
        price = m["price"] if m else q and q["price"]
        v = (m or {}).get("values") or {}
        mv = h["qty"] * price if price else None
        rows.append({**h, "name": m["company"] if m else q and q["name"], "id": m and m["id"], "price": price,
                     "price_at": m["price_at"] if m else q and _ago(q["age"]), "value": mv,
                     "invested": h["qty"] * h["cost"], "pnl": None if mv is None else mv - h["qty"] * h["cost"],
                     "fv": v.get("base"), "bear": v.get("bear"), "bull": v.get("bull"),
                     "upside": v["base"] / price - 1 if v.get("base") and price else None, "why": m and m.get("why"),
                     "lender": bool(m and m.get("lender")), "multiples": (m or {}).get("multiples"),
                     "sector": (m or {}).get("sector") or (q or {}).get("sector"),
                     "flags": m and m.get("flags"), "new_results": m and m.get("new_results"), "quarter": m and m.get("quarter")})
    total = sum(r["value"] for r in rows if r["value"] is not None)
    for r in rows:
        r["weight"] = r["value"] / total if r["value"] is not None and total else None
    priced = [r for r in rows if r["weight"] is not None]
    fv = [r for r in priced if r["fv"]]
    sectors = {}
    for r in sorted(priced, key=lambda r: -r["weight"]):
        s = sectors.setdefault(r["sector"] or "Not classified", [0.0, []])
        s[0] += r["weight"]
        s[1].append(r["symbol"])
    ws = sorted((r["weight"] for r in priced), reverse=True)
    hhi = sum(w * w for w in ws) * 10_000
    multiples = {}
    for k, keep in (("pe", lambda r: True), ("ev_ebitda", lambda r: not r["lender"]), ("pb", lambda r: r["lender"])):
        x, cover = _hmean([(r["weight"], (r["multiples"] or {}).get(k)) for r in priced if keep(r)])
        multiples[k] = {"value": x, "cover": cover}
    invested = sum(r["invested"] for r in priced)
    held_fv = sum(r["qty"] * r["fv"] for r in fv)
    return {"holdings": rows, "damaged": damaged,
            "total": {"value": total if priced else None, "invested": invested, "pnl": total - invested if priced else None,
                      "unpriced": [r["symbol"] for r in rows if r["value"] is None],
                      # base FV of the held shares against their market value, over the holdings that have one
                      "fv": held_fv if fv else None, "fv_cover": sum(r["weight"] for r in fv),
                      "upside": held_fv / sum(r["value"] for r in fv) - 1 if fv else None},
            "multiples": multiples,
            "sectors": sorted(([k, w, syms] for k, (w, syms) in sectors.items()), key=lambda x: -x[1]),
            "concentration": {"top5": sum(ws[:5]) if ws else None, "hhi": hhi if ws else None,
                              "effective": 10_000 / hhi if ws else None, "n": len(ws)},
            "flags": sum(r["flags"] or 0 for r in rows),
            "new_results": [r["symbol"] for r in rows if r["new_results"]],
            "opening": opening, "transactions": txns,
            "ledger": _ledger(opening, txns, rows, root) if opening or txns else None}


def _ledger(opening, txns, rows, root):
    """Returns, sales, dividends and the tax view from the transactions, with the bonuses and splits found in the
    corporate actions kept for a held symbol (the Events page's NSE list, read from the cache only)."""
    out = ledger.summary(opening, txns, {r["symbol"]: r["price"] for r in rows})
    b = ledger.book(opening, txns)
    today = datetime.now(events.IST).replace(tzinfo=None)
    dated = {t["symbol"] for t in txns if t["type"] == "buy"} - {h["symbol"] for h in opening}
    out["actions"] = ledger.suggest(b, txns, {s: _kept_actions(root, s, today) for s in dated if b["positions"][s]["qty"] > 0})
    return out


def _kept(root, url_of, sym, today, days=60):
    """An NSE list for a symbol as a page last fetched it (asked in the last `days`), never online; None when none is
    kept. url_of: events.actions_url or events.meetings_url."""
    if not getattr(sources, "SITE_API", True):
        return None
    for k in range(days):
        try:
            return nse(root).json(url_of(sym, today - timedelta(days=k)), cached=True)[0]
        except sources.Offline:
            continue
    return None


def _kept_actions(root, sym, today, days=60):
    """NSE's corporate actions for a symbol as the Events or Dividends page last fetched them, never online."""
    return events.actions(_kept(root, events.actions_url, sym, today, days) or [], today)


def save_holdings(hs, root=None, transactions=None):
    """Opening holdings (merged per symbol) and, unless None, the transactions in place of the kept ones."""
    root = root or MODELS
    _, kept, _ = _holdings(root, strict=True)
    try:  # what is written must read back: a repeated symbol's summed quantity can pass the cap each line was held to
        f = Holdings(holdings=merge(hs), transactions=kept if transactions is None else transactions).model_dump(mode="json")
    except ValidationError:
        raise HTTPException(422, "Nothing saved: a company's combined quantity would be above 1e12 shares, or there are "
                            f"more than {TXNS_MAX} transactions.") from None
    _write(root / PORTFOLIO, json.dumps({"version": 2, **f}).encode())


@app.get("/api/portfolio")
def portfolio_get():
    return portfolio()


@app.post("/api/portfolio")
def portfolio_post(req: Holdings):
    """The whole holdings list, and the transactions when sent (an add, edit or remove on the page sends them back)."""
    f = req.model_dump(mode="json")
    save_holdings(f["holdings"], transactions=f["transactions"])
    return portfolio()


class ParseText(BaseModel):
    text: str = Field(max_length=500_000)


def _isin_symbols():
    """{ISIN: NSE symbol} from NSE's published Nifty Total Market list, for a tradebook with an ISIN column: it turns
    Groww's company names and ICICI Direct's own codes into symbols. {} offline: the symbol column is used as it is."""
    try:
        return funds.isins(nse())
    except sources.Offline:
        return {}


def portfolio_parse(req: ParseText):
    """Pasted or uploaded CSV read, nothing saved: a tradebook (by its header names) as transactions, else holdings
    lines. -> {holdings, transactions, skipped, kind}; 422 naming every bad line."""
    got = ledger.read_trades(req.text, _isin_symbols)
    if got is not None:
        (txns, errors, skipped), hs = got, []
        if not errors:
            ok, bad = [], []
            for i, t in enumerate(txns, 1):  # each trade checked alone, so a problem names its trade
                try:
                    ok.append(Txn.model_validate(t).model_dump(mode="json"))
                except ValidationError as e:
                    bad.append(f"Trade {i} ({t.get('date')} {t.get('symbol')}): " + "; ".join(
                        f"{x['loc'][0]} {x['msg'].lower()}" if x["loc"] else x["msg"].removeprefix("Value error, ") for x in e.errors()))
            if bad:
                raise HTTPException(422, "Nothing saved. " + "; ".join(bad[:5]) + (f"; and {len(bad) - 5} more" if len(bad) > 5 else ""))
            txns = ok
    else:
        (hs, errors), txns, skipped = parse_holdings(req.text), [], 0
    if errors:
        raise HTTPException(422, "Nothing saved. " + errors_text(errors))
    if not hs and not txns:
        raise HTTPException(422, f"No equity trades in the file ({skipped} rows skipped: orders not executed, or futures and "
                            "options)." if skipped else "No holdings or transactions in the pasted text.")
    return {"holdings": hs, "transactions": txns, "skipped": skipped, "kind": "holdings" if got is None else "transactions"}


SHEET_UNPACKED_MAX = 60 * 1024 * 1024  # bytes an uploaded .xlsx may unpack to


def sheet_text(data):
    """An Excel (.xlsx) export -> CSV text for the paste box: the first sheet with a tradebook in it, else the first
    sheet; dates written as 2024-04-12. ValueError when it isn't an .xlsx file."""
    import zipfile  # noqa: PLC0415
    import openpyxl  # noqa: PLC0415
    if data[:2] != b"PK":
        raise ValueError("This file isn't an Excel workbook (.xlsx), or it has a password. Save an old .xls file, or one with a "
                         "password, as .xlsx without a password or as CSV first.")
    try:  # a zip that unpacks far beyond its size (a "zip bomb") is refused before openpyxl reads it
        if sum(i.file_size for i in zipfile.ZipFile(io.BytesIO(data)).infolist()) > SHEET_UNPACKED_MAX:
            raise ValueError("This workbook is too large once unpacked. Export a shorter date range, or save it as CSV.")
    except zipfile.BadZipFile as e:
        raise ValueError(f"Couldn't read this workbook ({e}).") from None
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (zipfile.BadZipFile, OSError, KeyError, ValueError) as e:
        raise ValueError(f"Couldn't read this workbook ({e}).") from None
    texts = []
    for ws in wb.worksheets[:10]:
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\n")
        rows = [r for r in ws.iter_rows(max_row=TXNS_MAX + 200, max_col=40, values_only=True) if any(v not in (None, "") for v in r)]
        # cut the empty columns to the right of the last one used, so the paste box shows no trail of commas
        width = max((i + 1 for r in rows for i, v in enumerate(r) if v not in (None, "")), default=0)
        for r in rows:
            w.writerow(["" if v is None else v.date().isoformat() if isinstance(v, datetime) else v for v in r[:width]])
        texts.append(out.getvalue())
    text = next((t for t in texts if ledger.read_trades(t) is not None), texts[0] if texts else "")
    if not text.strip():  # else the paste box stays empty with no word why
        raise ValueError("This workbook's first sheet has nothing in it. Open the file, check it is the tradebook or holdings "
                         "export, and upload it again (or save it as CSV).")
    return text


async def portfolio_sheet(file: UploadFile):
    """An uploaded .xlsx tradebook or holdings export read as CSV text for the paste box; nothing saved."""
    try:
        data = await file.read(MAX_UPLOAD + 1)
    finally:
        await file.close()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "That file is too large. Export a shorter date range, or save it as CSV.")
    try:
        return {"text": await run_in_threadpool(sheet_text, data)}
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@app.post("/api/portfolio/paste")
def portfolio_paste(req: Paste):
    """Pasted holdings lines or a broker's tradebook, added (or replacing all). Any bad line: nothing is saved, and
    every bad line is named."""
    got = portfolio_parse(ParseText(text=req.text))
    hs, txns, _ = _holdings(strict=True)
    if req.replace:
        save_holdings(got["holdings"], transactions=got["transactions"])
    else:
        save_holdings(hs + got["holdings"], transactions=txns + got["transactions"])
    return {**portfolio(), "pasted": {"holdings": len(got["holdings"]), "transactions": len(got["transactions"]),
                                      "skipped": got["skipped"]}}


class LedgerRequest(BaseModel):
    holdings: list[Holding] = Field([], max_length=HOLDINGS_MAX)
    transactions: list[Txn] = Field([], max_length=TXNS_MAX)
    prices: dict[str, FiniteFloat | None] = Field({}, max_length=HOLDINGS_MAX + TXNS_MAX)


def portfolio_ledger(req: LedgerRequest):
    """ledger.summary for the holdings and transactions sent (the hosted site keeps them in the browser)."""
    f = req.model_dump(mode="json")
    return {**ledger.summary(merge(f["holdings"]), f["transactions"], f["prices"]), "actions": []}


CHART_MAX = 25  # companies in the value-over-time chart: one Yahoo request each


@functools.lru_cache(maxsize=256)
def _yahoo_days(sym, rng, raw, day):  # day: one fetch per ticker a day (an error isn't kept)
    return yahoo._chart(sym, rng, raw)[1]


def portfolio_history(req: LedgerRequest):
    """The same money in the Nifty 50 on the same dates (benchmark XIRR, overall and per company), and the value over
    time beside it, from Yahoo Finance's daily closes. Needs every holding dated."""
    f = req.model_dump(mode="json")
    txns = f["transactions"]
    if f["holdings"]:
        return {"error": "Give your opening holdings a buy date (add each as a Buy) to compare them with the Nifty 50."}
    if not txns:
        return {"error": "Add transactions with dates to compare them with the Nifty 50."}
    today = _day.today()
    years = (today - min(_day.fromisoformat(t["date"]) for t in txns)).days / 365
    if years > 9.9:
        return {"error": "The Nifty comparison covers ten years of prices; your first transaction is older than that."}
    rng = next(r for r, y in (("1y", 0.95), ("2y", 1.95), ("5y", 4.9), ("10y", 9.9)) if years <= y)
    try:
        nifty = ledger.Closes(_yahoo_days(yahoo.INDEX, rng, False, today))
    except yahoo.Unavailable as e:
        return {"error": f"No Nifty 50 prices: {e}"}
    s = ledger.summary([], txns, f["prices"], today, nifty)
    out = {"error": None, "total": {k: s["total"][k] for k in ("xirr", "bench_xirr", "bench_value", "value")},
           "rows": [{k: r[k] for k in ("symbol", "xirr", "bench_xirr", "bench_value")} for r in s["rows"]], "series": None,
           "source": "Yahoo Finance: Nifty 50 (^NSEI) daily closes (the price index, without dividends); share prices "
                     "adjusted for splits and bonuses"}
    syms = sorted({t["symbol"] for t in txns})
    if len(syms) <= CHART_MAX:
        closes = {}
        for sym in syms:
            try:
                closes[sym] = ledger.Closes(_yahoo_days(yahoo.symbol(sym), rng, True, today))
            except yahoo.Unavailable:
                pass  # its weeks read as no value; the Nifty line still draws
        out["series"] = ledger.series(txns, closes, nifty, today)
    return out


app.post("/api/portfolio/parse")(portfolio_parse)
app.post("/api/portfolio/sheet")(portfolio_sheet)
app.post("/api/portfolio/ledger")(portfolio_ledger)
app.post("/api/portfolio/history")(portfolio_history)


@app.get("/api/portfolio.xlsx")
def portfolio_xlsx():
    return Response(portfolio_excel(portfolio()),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="Portfolio.xlsx"'})


def portfolio_excel(p, at=None):
    """The Portfolio sheet as values at export (no formulas: CMP, fair values and multiples come from the app)."""
    from openpyxl import Workbook  # noqa: PLC0415
    from openpyxl.styles import Font  # noqa: PLC0415
    wb = Workbook()
    ws = wb.active
    ws.title = "Portfolio"
    bold, num, rs_, pct, x = Font(bold=True), "#,##0;(#,##0);-", "#,##0.00;(#,##0.00);-", "0.0%;(0.0%);-", '0.0"x"'
    ws["A1"] = "Portfolio"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = (f"Values at export, {(at or datetime.now()):%d %b %Y %H:%M}, in Rs. Base FV: the base-case fair value per share "
                "of each company's model. Multiples at CMP on the last reported year; portfolio multiples are weighted "
                "harmonic means. Analysis, not a recommendation.")
    ws["A2"].font = Font(italic=True, color="808080")
    cols = [("symbol", "Symbol", None), ("name", "Company", None), ("sector", "Sector (NSE)", None), ("qty", "Quantity", num),
            ("cost", "Avg cost", rs_), ("price", "CMP", rs_), ("value", "Market value", num), ("weight", "Weight", pct),
            ("pnl", "P&L", num), ("pnl_pct", "P&L %", pct), ("fv", "Base FV", rs_), ("upside", "Upside/(downside)", pct),
            ("pe", "P/E", x), ("ev_ebitda", "EV/EBITDA", x), ("pb", "P/B", x), ("flags", "Red flags", "0"),
            ("new", "New results", None)]
    for j, (_, h, _) in enumerate(cols, 1):
        ws.cell(4, j, h).font = bold
    for i, r in enumerate(p["holdings"], 5):
        val = {**r, **(r["multiples"] or {}), "new": ", ".join(r["new_results"] or []) or None,
               "pnl_pct": r["pnl"] / r["invested"] if r["pnl"] is not None and r["invested"] else None}
        for j, (k, _, f) in enumerate(cols, 1):
            c = ws.cell(i, j, val.get(k))
            if isinstance(c.value, str):
                c.data_type = "s"  # a name from an upload or the exchange that starts with '=' stays text
            if f:
                c.number_format = f
    t, r = p["total"], 5 + len(p["holdings"])
    ws.cell(r, 1, "Total").font = bold
    for k, j in (("value", 7), ("pnl", 9)):
        ws.cell(r, j, t[k]).number_format = num
    ws.cell(r, 8, 1 if t["value"] else None).number_format = pct
    ws.cell(r, 10, t["pnl"] / t["invested"] if t["pnl"] is not None and t["invested"] else None).number_format = pct
    m, c = p["multiples"], p["concentration"]
    r += 2
    for label, v, f in (("Invested (holdings with a CMP)", t["invested"], num),
                        ("Base FV of the holdings with a model", t["fv"], num),
                        ("Their share of market value", t["fv_cover"], pct), ("Upside/(downside) to base FV", t["upside"], pct),
                        ("P/E (all with positive PAT)", m["pe"]["value"], x), ("EV/EBITDA (ex-lenders)", m["ev_ebitda"]["value"], x),
                        ("P/B (lenders)", m["pb"]["value"], x), ("Top-5 weight", c["top5"], pct),
                        ("HHI (sum of weights squared x 10,000)", c["hhi"], num),
                        ("Effective number of holdings", c["effective"], "0.0")):
        ws.cell(r, 1, label).font = bold
        ws.cell(r, 2, v).number_format = f
        r += 1
    r += 1
    ws.cell(r, 1, "Sector (NSE)").font = bold
    ws.cell(r, 2, "Weight").font = bold
    for name, w, syms in p["sectors"]:
        r += 1
        ws.cell(r, 1, name).data_type = "s"
        ws.cell(r, 2, w).number_format = pct
        ws.cell(r, 3, ", ".join(syms)).data_type = "s"
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 30
    ws.column_dimensions["C"].width = 24
    ws.freeze_panes = "B5"
    if p.get("transactions") or p.get("ledger"):
        _ledger_sheets(wb, p.get("transactions") or [], p.get("ledger") or {}, num, rs_, pct)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _ledger_sheets(wb, txns, led, num, rs_, pct):
    """The transactions and what backend/ledger.py works out from them (ledger.summary): realised gains by financial
    year, dividends, and money in and out with the XIRR. Values only, in Rs; dates as Excel dates."""
    from openpyxl.styles import Font  # noqa: PLC0415
    qty, day = "#,##0.####", "dd-mmm-yyyy"
    when = lambda v: _day.fromisoformat(v) if isinstance(v, str) else v  # noqa: E731

    def table(ws, r, cols, rows):
        """Headers on row r, then the rows; returns the row after the last."""
        for j, (_, h, _) in enumerate(cols, 1):
            ws.cell(r, j, h).font = Font(bold=True)
        for r, row in enumerate(rows, r + 1):
            for j, (k, _, f) in enumerate(cols, 1):
                c = ws.cell(r, j, row.get(k))
                if isinstance(c.value, str):
                    c.data_type = "s"  # text from an upload stays text, even if it starts with '='
                if f:
                    c.number_format = f
        return r + 1

    def sheet(title, note, widths):
        ws = wb.create_sheet(title)
        ws["A1"] = title
        ws["A1"].font = Font(bold=True, size=14)
        ws["A2"] = note
        ws["A2"].font = Font(italic=True, color="808080")
        for j, w in enumerate(widths):
            ws.column_dimensions[chr(65 + j)].width = w
        ws.freeze_panes = "A5"
        return ws

    ws = sheet("Transactions", "Every transaction as entered, oldest first, in Rs. Net amount: a buy's cost with charges; a "
               "sale's or dividend's money received after charges (for a dividend, the tax deducted).", (13, 14, 10, 12, 12, 12, 10, 16))
    rows = []
    for t in sorted(txns, key=lambda t: str(t["date"])):
        gross = (t.get("qty") or 0) * (t.get("price") or 0)
        net = gross + (t.get("charges") or 0) if t["type"] == "buy" else gross - (t.get("charges") or 0) \
            if t["type"] in ("sell", "dividend") else None
        rows.append({**t, "date": when(t["date"]), "type": t["type"].capitalize(), "net": net,
                     "ratio": f"{t['ratio'][0]:g}:{t['ratio'][1]:g}" if t.get("ratio") else None})
    table(ws, 4, [("date", "Date", day), ("symbol", "Symbol", None), ("type", "Type", None), ("qty", "Quantity", qty),
                  ("price", "Price (Rs)", rs_), ("charges", "Charges (Rs)", rs_), ("ratio", "Ratio", None),
                  ("net", "Net amount (Rs)", rs_)], rows)

    ws = sheet("Realised gains", "Gains on shares sold, by Indian financial year (April to March), in Rs. Short term: held "
               "12 months or less; long term: more than 12 months. Shares with no buy date (opening holdings) are not "
               "split; for a sale of more shares than were held, that column has the sale value, as its cost is unknown. "
               "The tax is a rough estimate on the rules shown in the app, not tax advice.", (14, 14, 14, 14, 14, 12, 16, 14, 14))
    r = table(ws, 4, [("fy", "Financial year", None), ("sales", "Lots sold", "0"), ("short", "Short-term gain", num),
                      ("long", "Long-term gain", num), ("unknown", "No buy date", num), ("exempt", "LTCG exemption", num),
                      ("estimate", "Estimated tax", num), ("total", "With 4% cess", num)], led.get("tax") or [])
    ws.cell(r + 1, 1, "Each sale (first bought, first sold)").font = Font(bold=True, size=12)
    table(ws, r + 2, [("sold", "Sold on", day), ("symbol", "Symbol", None), ("qty", "Quantity", qty), ("bought", "Bought on", day),
                      ("term", "Term", None), ("cost", "Cost (Rs)", rs_), ("proceeds", "Sale value (Rs)", rs_),
                      ("gain", "Gain (Rs)", rs_), ("fy", "Financial year", None)],
          [{**x, "sold": when(x["sold"]), "bought": when(x["bought"]),
            "term": {"short": "Short", "long": "Long"}.get(x["term"], "No buy date")} for x in led.get("realised") or []])

    ws = sheet("Dividends", "Dividends received, after any tax deducted, in Rs.", (13, 14, 16, 14))
    divs = led.get("dividends") or []
    r = table(ws, 4, [("date", "Date", day), ("symbol", "Symbol", None), ("amount", "Amount (Rs)", rs_), ("fy", "Financial year", None)],
              [{**x, "date": when(x["date"])} for x in divs])
    ws.cell(r, 1, "Total").font = Font(bold=True)
    ws.cell(r, 3, sum(x["amount"] for x in divs)).number_format = rs_

    ws = sheet("Returns", "Money put in and taken out of each company, in Rs, with the XIRR: the yearly return that fits "
               "the dates of every buy, sale and dividend, as Excel's XIRR. Value at the CMP used in the app.",
               (14, 12, 14, 14, 14, 14, 12, 14, 14, 12, 10, 34))
    cols = [("symbol", "Symbol", None), ("qty", "Quantity held", qty), ("invested", "Cost of shares held", num),
            ("value", "Value at CMP", num), ("unrealised", "Unrealised gain", num), ("realised", "Realised gain", num),
            ("dividends", "Dividends", num), ("put_in", "Money put in", num), ("taken_out", "Money taken out", num),
            ("absolute", "Absolute return", pct), ("xirr", "XIRR", pct), ("why", "Why no XIRR", None)]
    r = table(ws, 4, cols, [*(led.get("rows") or []), {**(led.get("total") or {}), "symbol": "Total"}])
    ws.cell(r - 1, 1).font = Font(bold=True)


# ---------- screens: saved queries over the library (evaluated in the browser, web/src/screens.ts) ----------

SCREENS = "screens.json"  # library root, beside portfolio.json: {"screens": [SavedScreen]}


class ScreenCondition(BaseModel):
    metric: str = Field(max_length=40, pattern=r"^[a-z0-9_]+$")
    op: Literal[">", ">=", "<", "<="]
    value: FiniteFloat  # in the unit the page shows (15 = 15%)
    years: int | None = Field(None, ge=1, le=10)


class ScreenGroup(BaseModel):
    join: Literal["and", "or"] = "and"
    conditions: list[ScreenCondition] = Field(max_length=20)


class SavedScreen(BaseModel):
    id: str = Field(max_length=40, pattern=r"^[a-z0-9-]+$")
    name: str = Field(min_length=1, max_length=80)
    join: Literal["and", "or"] = "and"
    year: str | None = Field(None, max_length=20)  # None: each company's latest reported year
    groups: list[ScreenGroup] = Field(max_length=10)


class SavedScreens(BaseModel):
    screens: list[SavedScreen] = Field(max_length=100)


def _screens(strict=False):
    """(screens, damaged), as _holdings: a damaged file reads as empty; strict makes it a 409, so a save never replaces it."""
    try:
        return SavedScreens.model_validate_json((MODELS / SCREENS).read_bytes()).model_dump()["screens"], False
    except FileNotFoundError:
        return [], False
    except (OSError, ValidationError):
        if strict:
            raise HTTPException(409, f"{SCREENS} in the models folder is damaged; move it away and try again.")
        return [], True


@app.get("/api/screens")
def screens_get():
    screens, damaged = _screens()
    return {"screens": screens, "damaged": damaged}


@app.post("/api/screens")
def screens_post(req: SavedScreens):
    """The whole list of saved screens (a save, rename or delete on the page sends the list back)."""
    _screens(strict=True)
    _write(MODELS / SCREENS, req.model_dump_json().encode())
    return {"screens": req.model_dump()["screens"], "damaged": False}


class SectorRequest(BaseModel):
    sector: str = Field(min_length=1, max_length=80)


@app.post("/api/nse/sector")
def nse_sector(req: SectorRequest):
    """The companies in an NSE sector on the Nifty Total Market list (sources.universe, cached a day), largest free-float
    market cap first: the sector scorecard's "not in your library yet". POST: only this app's pages make it go online."""
    try:
        u = sources.universe(nse())
    except sources.Offline as e:
        raise HTTPException(503, str(e))
    members = sorted((x for x in u.values() if x["sector"] == req.sector), key=lambda x: -(x["ffmc"] or 0))
    return {"sector": req.sector, "members": members}


# ---------- peers (5.2): rules find candidates, the AI picks by business mix, rules check and compare ----------

PEER_YEARS = 4  # annual filings read per peer: only FY2023 on make years; older years from an Excel upload when there is one


class PeersRequest(SymbolRequest):
    notes: dict = {}  # pick: the model's approved notes; segment names from an annual-report note go to the AI


class PeerFetchRequest(BaseModel):
    symbols: list[str] = Field(min_length=1, max_length=12)


def peer_candidates(sym):
    """Yields progress, {"company": what NSE says this company is}, then {"candidates"} (sources.candidates)."""
    c = nse()
    yield {"step": f"Finding {sym}’s sector on NSE…"}
    q = sources.quote(c, sym, sources.LIST_AGE)
    yield {"company": {k: q[k] for k in ("name", "sector", "industry", "basic_industry")} | {"symbol": sym}}
    if not q["sector"]:
        yield {"note": f"NSE gives no sector for {sym}, so there are no candidates by rules. Add peers yourself below."}
    yield from sources.candidates(c, sym, q)


@app.post("/api/peers/candidates")
def peers_candidates(req: SymbolRequest):
    """Rule candidates as a stream of JSON lines (each quote is a request, one a second; cached for 6 hours)."""
    return _stream(peer_candidates(_sym(req.symbol)), "finding peers", "add peers yourself")


def _segments(notes):
    """{year, names} from the newest approved annual-report segments note, or None."""
    segs = sorted((k, v) for k, v in (notes or {}).items() if k.startswith("ar:segments:") and isinstance(v, dict))
    if not segs:
        return None
    k, v = segs[-1]
    names = [str(r.get("label"))[:80] for r in v.get("rows") or [] if isinstance(r, dict) and r.get("label")][:12]
    return {"year": k.removeprefix("ar:segments:"), "names": names} if names else None


@app.post("/api/peers/pick")
def peers_pick(req: PeersRequest):
    """The AI picks 4 to 8 of the rule candidates by business mix; rules check each pick. A proposal: nothing is used
    until you approve the set. The candidates are listed again by rules from the cache, never taken from the request."""
    if not ai.available():
        raise HTTPException(503, ai.NOT_SET)
    sym = _sym(req.symbol)
    try:
        ev = list(peer_candidates(sym))
    except sources.Offline as e:
        raise HTTPException(503, str(e))
    own, cands = next(e["company"] for e in ev if "company" in e), ev[-1]["candidates"]
    if not cands:
        raise HTTPException(422, f"No candidates by rules for {sym}, so there is nothing for the AI to pick from. "
                                 "Add peers yourself.")
    seg = _segments(req.notes)
    try:
        reply = ai.pick_peers(own, cands, seg)
    except ai.LLMError as e:
        raise HTTPException(502, str(e))
    picks, count = ai.peer_checks(reply, own, cands, seg)
    return {"candidates": cands, "proposal": {
        "id": hashlib.sha1(json.dumps(reply, sort_keys=True).encode()).hexdigest()[:12], "kind": "peers",
        "picks": picks, "checks": [count], "basis": "segments" if seg else "classification",
        "made_at": datetime.now().isoformat(timespec="seconds"), "ai": True}}


def peer_rows(symbols):
    """Each peer's numbers by rules, as it comes (5.1's fetch: filings, older years from an earlier upload or the
    optional local source; no quarters, no documents). Yields steps, then {"row"} per peer."""
    for i, sym in enumerate(symbols):
        yield {"step": f"Reading {sym} ({i + 1} of {len(symbols)})…"}
        try:
            payload = None
            for ev in fetch_company(sym, documents=False, years=PEER_YEARS, quarters=0):
                if "step" in ev or "detail" in ev:  # its own steps, as this peer's progress
                    yield {"detail": (ev.get("detail") or ev["step"]).rstrip("…")}
                payload = ev.get("company", payload)
            co, src = payload["company"], payload["company"]["source"]
            m = co["market"]
            yrs = {}
            for y, w in src["years"].items():
                yrs.setdefault(w, []).append(y)
            yield {"row": {"symbol": sym, "name": co["name"], "year": payload["years"][-1], "price": m.get("price"),
                           "at": src["price_at"], "source": "; ".join(f"{_spans_text(v)}: {w}" for w, v in yrs.items()),
                           "metrics": (book(co) if co.get("kind") == "lender" else model).peer_metrics(
                               payload["hist"], m.get("price"), m.get("shares"))}}
        except (sources.Offline, ValueError) as e:  # fetch_company's upload advice is for adding a company, not a peer
            yield {"row": {"symbol": sym, "name": sym, "error": str(e).replace(" Upload an Excel export instead.", "")[:500]}}


def _spans_text(ys):
    return ys[0] if len(ys) == 1 else f"{ys[0]} to {ys[-1]}"


@app.post("/api/peers/fetch")
def peers_fetch(req: PeerFetchRequest):
    """peer_rows as a stream of JSON lines; closing the request stops it after the current peer's request."""
    syms = list(dict.fromkeys(_sym(s) for s in req.symbols))
    return _stream(peer_rows(syms), "reading the peers", "try again later")


# ---------- local model library: models/<company-slug>/<YYYY-MM-DD>.json, one file per company per day ----------

def slug(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60].strip("-")
    return s or "company-" + hashlib.sha1(name.encode()).hexdigest()[:8]  # non-Latin names


def model_file(model_id, root=None):
    """The file for an id, only ever inside root. Anything else is rejected, never resolved."""
    root = root or MODELS
    if not isinstance(model_id, str) or not MODEL_ID.fullmatch(model_id):
        raise HTTPException(422, "That isn't a valid model id.")
    p = (root / f"{model_id}.json").resolve()
    if not p.is_relative_to(root.resolve()):  # e.g. a symlinked folder pointing elsewhere
        raise HTTPException(422, "That isn't a valid model id.")
    return p


def save_model(doc: ModelDoc, root=None, now=None, keep=False):
    """Write today's version for this company (replacing any earlier one from today). Returns (id, saved_at).
    keep: a replace or restore; today's file, if there is one, is first kept as <date>-<HHMM of its saved_at>."""
    root = root or MODELS
    doc.args()  # all three scenarios, every driver, a sane horizon
    now = now or datetime.now()
    data = doc.model_dump(mode="json") | {"saved_at": now.isoformat(timespec="seconds")}
    name, folder = doc.company.name, slug(doc.company.name)
    if any(_saved_name(f) not in (None, name) for f in (root / folder).glob("*.json")):
        folder += "-" + hashlib.sha1(name.encode()).hexdigest()[:6]  # another company slugs the same ("Tata Motors"/"TATA MOTORS!")
    if _holding_key(h := kept_holding(root / folder)) > _holding_key(data.get("holding")):
        data["holding"] = h  # read on the Shareholding page after this doc was opened
    if data.get("holding") is None:
        data.pop("holding")  # saved exactly as before shareholding was read
    try:
        text = json.dumps(data, allow_nan=False)
    except ValueError:
        raise HTTPException(422, "The model has numbers that aren't finite, so it can't be saved.")
    model_id = f"{folder}/{now.date().isoformat()}"
    p = model_file(model_id, root)
    if keep and p.exists():
        try:
            at = datetime.fromisoformat(json.loads(p.read_bytes())["saved_at"])
        except (ValueError, KeyError, TypeError):
            at = datetime.fromtimestamp(p.stat().st_mtime)
        old = model_file(f"{model_id}-{at:%H%M}", root)  # ponytail: a second keep in the same minute overwrites that copy
        _write(old, p.read_bytes())
    _write(p, text.encode())
    return model_id, data["saved_at"]


def _write(p, data: bytes):
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".tmp")  # own temp file per write, so saves can't collide
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, p)  # atomic: a crash mid-write never leaves half a file
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)  # only still there if the write failed


def _saved_name(p):
    try:
        return json.loads(p.read_bytes())["company"]["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def load_model(model_id, root=None):
    root = root or MODELS
    p = model_file(model_id, root)
    try:
        return ModelDoc.model_validate_json(p.read_bytes())
    except FileNotFoundError:
        raise HTTPException(404, "No saved model with that id. It may have been deleted.")
    except ValidationError:
        raise HTTPException(422, "That saved model is damaged or from an older version of the app.")


def list_models(root=None):
    """Every saved version, most recent first. Unreadable files are skipped."""
    root = root or MODELS
    out, briefs = [], {}
    for p in root.glob("*/*.json"):
        model_id = f"{p.parent.name}/{p.stem}"
        try:
            doc = load_model(model_id, root)
            co, sc, n = doc.args()
            eng = book(co) if doc.lender else model
            ex = {s: model.expand(sc[s], n) for s in model.SCENARIOS}
            projs = {s: eng.project(co["hist"], ex[s], n) for s in model.SCENARIOS}
            last = projs[doc.active][-1]["total_income" if doc.lender else "revenue"]
            labels = model.labels(co["dates"])
            # warning signs as the open model counts them: the radar on the upgraded history (args() upgrades it);
            # unusual years and data notes are never counted
            radar = eng.forensic(co["hist"], labels, doc.notes)
            sym = (doc.company.source or {}).get("symbol")
            live = _live(root, sym)
            if _live_price(doc, root):  # today's price, from the cache only (a typed price stays)
                co["market"] = {**co["market"], "price": live["price"]}
            cover = _coverage(projs, co, ex, doc.valuation.model_dump())
            rec = doc.track[-1] if doc.track else {}
            q = co.get("quarters") or {}
            qt = eng.quarter_track(co, projs["base"])
            qa = (doc.company.source or {}).get("quarter_added") or {}
        except Exception:  # noqa: BLE001
            continue  # ponytail: skip any unreadable file, never fail the whole list
        out.append({"id": model_id, "company": doc.company.name, "active": doc.active, "n": n,
                    "saved_at": doc.saved_at, "year": model.fy(model.projected_dates(co, n)[-1], True),
                    "revenue": last if last is not None and math.isfinite(last) else None,
                    "flags": sum(f["severity"] in ("high", "medium", "low") for f in radar), "reviewed_at": doc.reviewed_at,
                    # results that came in since you last marked it reviewed (5.3)
                    "symbol": sym, "basis": (doc.company.source or {}).get("basis"), "price_saved": doc.company.market.price,
                    "symbol": sym, "price_saved": doc.company.market.price, "ticker": (doc.company.source or {}).get("ticker"),
                    "price_at": _ago(live["age"]) if live else (doc.company.source or {}).get("price_at"),
                    "price_live": bool(live), "sector": live and live.get("sector"), "results_to": max([str(co["dates"][-1])[:10], *[str(d)[:10] for d in (q.get("dates") or [])[-1:]]]),
                    "new_results": rec.get("new_years") if rec and _before(doc.reviewed_at, rec.get("recorded_at"))
                    else [qt["quarter"] if qt and qt["through"] == qa.get("end") else qa.get("end")]
                    if qa.get("end") and _before(doc.reviewed_at, qa.get("at")) else None,
                    # the quarters filed this year against the base case's run-rate (model.quarter_track), in brief
                    "quarter": qt and {k: qt[k] for k in ("year", "quarter", "period", "status")} | {
                        x["key"]: x["gap"] for x in qt["lines"]},
                    # Screens and the sector scorecard: NSE industry and the reported lines they read
                    "industry": (doc.company.source or {}).get("industry"), "history": screen_history(co["hist"], labels, dividends.shares(
                        co["hist"], co["dates"], co["market"], _kept_actions(root, sym, datetime.now(events.IST).replace(tzinfo=None)) if sym else [])),
                    "technicals": screen_technicals(doc), "holding": doc.holding,  # Screens, Compare, alerts: None = not read yet
                    "insider": insider_brief(root, sym, briefs),  # Screens and alerts: promoter buying; None = not read yet
                    **cover})
    # ponytail: parses and projects every file per listing; fine for hundreds, add an index file past that
    return sorted(out, key=lambda m: m["saved_at"] or "", reverse=True)


SCREEN_LINES = ("revenue", "ebitda", "pat", "cfo", "roe", "roce", "nd_ebitda", "borrowings", "lease", "cash", "investments",
                "share_cap", "reserves",
                # Compare companies (web/src/compare.ts): interest cover, working-capital days, dividend yield, and a
                # lender's NIM, RoA, GNPA % and capital ratio
                "pbt", "interest", "receivables", "inventory", "payables", "dividend", "nii", "total_assets", "gnpa_pct",
                "cet1")  # web/src/screens.ts reads these; demo-api.ts sends the same in the browser


def screen_history(hist, labels, shares=None):
    """{years, lines: {key: [reported value per year]}} for Screens and the sector scorecard. A lender's revenue is its
    total income; a line it doesn't report (EBITDA, ROCE) is None. shares: the year-end share count in today's shares
    (dividends.shares), for dividend per share."""
    num = lambda v: v if isinstance(v, (int, float)) and math.isfinite(v) else None  # noqa: E731
    lines = {k: [num(h.get(k)) for h in hist] for k in SCREEN_LINES}
    lines["revenue"] = [num(h.get("revenue", h.get("total_income"))) for h in hist]
    if shares is not None:
        lines["shares"] = [num(v) for v in shares]
    return {"years": list(labels), "lines": lines}


def screen_technicals(doc):
    """technicals.summary on the prices saved with the model, for Screens; None without prices."""
    p = doc.deal_inputs()[0].prices
    return technicals.summary(p.model_dump()) if p else None


def _mcap(v):
    """Market cap at the valuation's price and share count, Rs crore; None without both."""
    return v["price"] * v["shares"] if v["price"] and v["shares"] else None


def screen_quality(co, mcap, wacc):
    """The Piotroski F-score and Altman Z the Credit & scores page shows (scores.analyse), in brief, for Compare."""
    q = scores.analyse(co["hist"], model.labels(co["dates"]), mcap, wacc)
    f, z = q["piotroski"], q["altman"]
    return {"piotroski": f and {"score": f["score"], "tested": f["tested"]},
            "altman": z and {"z": z["z"], "zone": z["zone"], "model": z["model"]}}


def _before(a, b):
    """ISO time a (or none) earlier than b. The browser writes UTC ("...Z"), the server local time without a zone, so
    both are compared as local times."""
    t = lambda x: (lambda d: d.astimezone().replace(tzinfo=None) if d.tzinfo else d)(datetime.fromisoformat(x))  # noqa: E731
    try:
        return not a or bool(b) and t(a) < t(b)
    except ValueError:
        return False


def _coverage(projs, co, ex, val):
    """The landing row: price, bear/base/bull value per share, base's reverse DCF against its own average growth,
    or why there's no value. Only base gets the reverse DCF (about 50 runs), not the grids or the note. A lender: the
    residual-income values, and the market-implied RoE against the base case's steady-state RoE (implied_kind "roe")."""
    if co.get("kind") == "lender":
        v = book(co).valuation(projs, co["hist"], val, co["market"])
        sv = v["scenarios"]
        pos = {s: sv[s]["per_share"] if (sv[s]["per_share"] or 0) > 0 else None for s in model.SCENARIOS}
        return {"price": v["price"], "values": pos, "implied": v["implied_roe"], "growth": sv["base"]["roe_t"],
                "implied_kind": "roe", "lender": True, "multiples": {"pe": v["pe"], "ev_ebitda": None, "pb": v["pb"]},
                "mcap": _mcap(v), "quality": None,
                "why": None if pos["base"] is not None else "no share count" if not v["shares"] else
                "no embedded value typed" if v.get("insurer") == "life" and v.get("ev0") is None else
                "Ke doesn't clear terminal growth" if v["error"] else "equity value is negative on these inputs"}
    v = model.valuation(projs, co["hist"], val, ex["base"], co["market"], inputs={"base": ex["base"]})
    sv = v["scenarios"]
    g = ex["base"]["growth"]
    # a value of zero or below is no value: the list, the watch history and every badge read None, with the reason
    pos = {s: sv[s]["per_share"] if (sv[s]["per_share"] or 0) > 0 else None for s in model.SCENARIOS}
    return {"price": v["price"], "values": pos, "lender": False,
            # at CMP on the last reported year (trailing), as the Valuation page's "at CMP" column
            "multiples": {k: sv["base"]["multiples"]["price_last"][k] for k in model.MULTIPLES},
            # Compare companies: market cap (dividend yield) and the Credit & scores page's two scores
            "mcap": _mcap(v), "quality": screen_quality(co, _mcap(v), v["wacc"]),
            "implied": sv["base"].get("implied_growth"), "growth": sum(g) / len(g),
            "why": None if pos["base"] is not None else
            "no share count" if not v["shares"] else "the WACC doesn't clear terminal growth" if v["error"] else
            "final-year free cash flow is negative" if sv["base"].get("fix") is not None else
            "equity value is negative on these inputs" if sv["base"]["error"] else "no fair value per share"}


RESTATED = (("revenue", "Revenue"), ("ebitda", "EBITDA"), ("pat", "Net profit"), ("total_assets", "Total assets"),
            ("borrowings", "Borrowings"))
RESTATE_TOL = 0.005  # 0.5%: exports round lines to whole crores or 2 decimals, so less is noise


def restatements(co, root=None):
    """Reported years in a freshly imported file that moved by more than 0.5% against the latest saved model of the
    same company: {id, saved_at, changes: [{year, line, old, new}], carry: {filings, proposals, notes, reports}}, or None when nothing of it is saved."""
    root = root or MODELS
    saved = [p for p in root.glob(f"{slug(co['name'])}*/*.json") if _saved_name(p) == co["name"]]
    for p in sorted(saved, key=lambda p: (p.stem[:10], len(p.stem) == 10, p.stem), reverse=True):  # newest first (a day's file is newer than the copies kept that day); a damaged file falls back
        model_id = f"{p.parent.name}/{p.stem}"
        try:
            doc = load_model(model_id, root)
        except HTTPException:
            continue
        old = {d.date(): h for d, h in zip(doc.company.dates, doc.company.hist)}
        changes = [{"year": y, "line": line, "old": o[k], "new": h[k]}
                   for y, d, h in zip(model.labels(co["dates"]), co["dates"], co["hist"]) if (o := old.get(d.date()))
                   for k, line in RESTATED
                   if o.get(k) is not None and h.get(k) is not None and abs(h[k] - o[k]) > max(RESTATE_TOL * abs(o[k]), 0.01)]
        # what was attached, proposed and approved there carries over, so re-importing never loses it
        carry = {k: [x.model_dump(mode="json") if isinstance(x, BaseModel) else x for x in getattr(doc, k)]
                 for k in ("filings", "proposals", "reports")} | {"notes": doc.notes}
        return {"id": model_id, "saved_at": doc.saved_at, "changes": changes, "carry": carry}
    return None


def delete_model(model_id, root=None):
    root = root or MODELS
    p = model_file(model_id, root)
    try:
        p.unlink()
    except FileNotFoundError:
        raise HTTPException(404, "No saved model with that id.")
    try:
        p.parent.rmdir()  # last version of that company
        (root / ANSWERS / f"{p.parent.name}.json").unlink(missing_ok=True)  # and the questions asked of its filings
    except OSError:
        pass


@app.get("/api/models")
def models():
    return list_models()


@app.get("/api/models/{model_id:path}")
def open_model(model_id: str):
    """The saved document plus everything the dashboard derives from the company, defaults honouring exclusions. The
    latest version carries the cached CMP and its time, as the library list shows them (not written until a save)."""
    doc = load_model(model_id)
    slug, ver = model_id.split("/", 1)
    if ver == max(p.stem for p in (MODELS / slug).glob("*.json")) and (live := _live_price(doc, MODELS)):
        doc.company.market.price = live["price"]
        doc.company.source = {**doc.company.source, "price_at": _ago(live["age"])}
    try:
        parsed = _company_payload(doc.company.model_dump(), doc.excluded_years, [f.model_dump() for f in doc.filings],
                                  doc.notes)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"id": model_id, "doc": doc.model_dump(mode="json"), "parsed": parsed}


@app.post("/api/models")
async def save(request: Request):
    body = bytearray()
    async for chunk in request.stream():  # read raw so the size cap applies before parsing
        body += chunk
        if len(body) > MAX_SAVE:
            raise HTTPException(413, "That model is too large to save.")
    try:
        doc = ModelDoc.model_validate_json(body)
    except ValidationError as e:
        raise RequestValidationError([{**x, "loc": ("body", *x["loc"])} for x in e.errors()])
    model_id, saved_at = save_model(doc, keep=request.query_params.get("keep") == "1")
    return {"id": model_id, "saved_at": saved_at}


@app.delete("/api/models/{model_id:path}")
def remove_model(model_id: str):
    delete_model(model_id)
    return {"ok": True}


# ---------- Price & market risk: valuation bands, returns, 52-week range, delivery (bands.py), rules only ----------
from urllib.parse import quote as _quote  # noqa: E402

from backend import bands  # noqa: E402

class BandsRequest(BaseModel):
    company: Company
    symbol: str | None = Field(None, max_length=30)  # Yahoo ticker: ten years of split-adjusted closes are fetched
    prices: PriceSeries | None = None  # no ticker (prices uploaded as a CSV): these closes instead
    shares: FiniteFloat | None = Field(None, gt=0)  # crore; the Valuation page's override of today's count


def market_bands(req: BandsRequest):
    """P/E, P/B and EV/EBITDA bands over the price history against each day's trailing reported year, returns against
    the Nifty over 1M-5Y and the 52-week range (bands.py). Prices: ten years from Yahoo for a ticker (closes adjusted
    for splits and bonuses, not dividends, as the multiples need), else the stored series."""
    co, series, source = req.company, None, None
    sym = yahoo.symbol(req.symbol) if req.symbol else None
    why = None
    if sym:
        try:
            series = yahoo.history(sym, "10y", raw=True)
            source = f"Yahoo Finance, {series['symbol']}: daily closes adjusted for splits and bonuses, not dividends"
        except yahoo.Unavailable as e:
            why = str(e)
    if series is None and req.prices and len(req.prices.close) > 20:
        series, source = req.prices.model_dump(), "The daily prices stored with this model" + (f" ({why})" if why else "")
    if series is None or len(series["close"]) < 21:
        return {"error": why or "Fetch or upload daily prices first."}
    shares = req.shares or co.market.shares
    out = bands.bands(series, co.hist, co.dates, co.market.shares_hist, shares, lender=co.kind == "lender")
    out.update(source=source, returns=bands.returns(series), high_low=bands.high_low(series),
               symbol=series.get("symbol") or sym)
    return out


def _bhav_delivery(s, today=None):
    """The symbol's delivery from the latest full bhavcopy NSE has published (market.latest: one file for every
    security, only the latest day kept). None when no file in market.WALK days, or NSE refused."""
    try:
        day, text = market.latest(nse(), today)
    except sources.Offline:
        return None
    return bands.bhav_delivery(text, s) or {"missing": f"{s} has no delivery figure in NSE's bhavcopy of {day:%d %b %Y}."}


def market_delivery(req: SymbolRequest):
    """The delivery quantity and delivery % from NSE: its quote (the same cached answer as the price, 15 minutes)
    where this app may read NSE's site data, else (the hosted site, or the quote refused) the latest published full
    bhavcopy file, end of day. On the hosted site a failure is a note with NSE's quote page, never an error. NSE only:
    BSE's quote has no delivery position."""
    s = req.symbol.strip().upper().removesuffix(".NS")
    if s.endswith(".BO") or sources.is_code(s):
        return {"error": "Delivery figures come from NSE; this listing is on BSE only."}
    s, why = _sym(s), None
    if getattr(sources, "SITE_API", True):
        try:
            q = sources.quote(nse(), s)
            d, _ = nse().json(f"{sources.NSE}/api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolData&marketType=N"
                              f"&series={q['series']}&symbol={_quote(s)}", sources.PRICE_AGE)
            got = bands.delivery(d)
            if got:
                return {**got, "symbol": s, "source": "NSE quote", "error": None}
            why = f"NSE's quote for {s} has no delivery position yet today."
        except sources.Offline as e:  # incl. sources.NotPublished: the site's data isn't read here
            why = str(e)
    got = _bhav_delivery(s)
    if got and "missing" not in got:
        return {**got, "symbol": s, "source": "NSE bhavcopy", "error": None}
    if not getattr(sources, "SITE_API", True):
        return {"error": None, "symbol": s, "link": f"{sources.NSE}/get-quotes/equity?symbol={_quote(s)}",
                "note": "Delivery % is shown in the app on your computer, or on NSE’s quote page."}
    return {"error": (got or {}).get("missing") or why or "NSE didn't answer."}


app.post("/api/market/bands")(market_bands)
app.post("/api/market/delivery")(market_delivery)

# ---------- Events & disclosures (events.py): corporate actions, board meetings, announcements, insider trades ----------

class EventsRequest(BaseModel):
    symbol: str = Field(max_length=40)
    since: datetime | None = None  # the model's last review (doc.reviewed_at): announcements after it are marked new
    name: str | None = Field(None, max_length=200)  # the company's name: the published feeds are matched by it


@app.post("/api/company/events")
def company_events(req: EventsRequest):
    """NSE's lists for one symbol, read by rules; each list carries its own error, so one refusal leaves the rest. Where
    the exchanges' data interfaces aren't read (the shared site), their published feeds and links instead."""
    return events.fetch(nse(), _sym(req.symbol), req.since, bse=bse(), name=req.name)

# ---- Shareholding (Diligence · Shareholding): NSE's quarterly shareholding filings read by rules (shareholding.py) ----
from backend import shareholding  # noqa: E402  kept with its endpoint


class ShareholdingRequest(BaseModel):
    symbol: str = Field(max_length=40)
    quarters: int = Field(shareholding.QUARTERS, ge=1, le=200)  # filings to fetch, newest first; 200 = all of them


def company_shareholding(req: ShareholdingRequest):
    """The shareholding pattern quarter by quarter, holders above 1%, promoter pledge and the three rules. Each
    filing's XBRL is fetched once and kept; NSE refusing returns what is kept, with the reason in `error`."""
    try:
        return shareholding.history(nse(), _sym(req.symbol), req.quarters)
    except sources.Offline as e:
        raise HTTPException(503, str(e))


async def company_shareholding_files(files: list[UploadFile], symbol: str | None = Form(None)):
    """Shareholding XBRL files the user downloaded from NSE or BSE, read in memory (never kept): the same payload."""
    if len(files) > shareholding.MAX_FILES:
        raise HTTPException(422, f"Add at most {shareholding.MAX_FILES} quarters' files at a time.")
    got = []
    for f in files:
        data = await f.read(sources.MAX_XBRL + 1)
        if len(data) > sources.MAX_XBRL:
            raise HTTPException(413, f"{f.filename} is over {sources.MAX_XBRL >> 20} MB; a shareholding XBRL file is about 1 MB.")
        got.append(((f.filename or "shareholding.xml")[:200], data))
    try:
        return shareholding.uploaded(got, _sym(symbol) if symbol else None)
    except ValueError as e:
        raise HTTPException(422, str(e))


class HoldingQuarter(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    promoter: FiniteFloat = Field(ge=0, le=100)  # % of all shares, as fpi, dii, mf and retail
    fpi: FiniteFloat | None = Field(None, ge=0, le=100)
    dii: FiniteFloat | None = Field(None, ge=0, le=100)
    mf: FiniteFloat | None = Field(None, ge=0, le=100)
    retail: FiniteFloat | None = Field(None, ge=0, le=100)
    pledge: FiniteFloat | None = Field(None, ge=0, le=100)  # % of the promoter holding


class HoldingSnapshot(BaseModel):
    """shareholding.snapshot, as the page sends it back to be kept (the change is worked out again here)."""
    latest: HoldingQuarter
    previous: HoldingQuarter | None = None
    year_ago: HoldingQuarter | None = None
    source: str | None = Field(None, max_length=500, pattern=r"^https://")
    read_at: str = Field(max_length=40)


class HoldingSave(BaseModel):
    slug: str = Field(max_length=80)
    holding: HoldingSnapshot


HOLDING_LOCK = threading.Lock()


def _holding_key(h):
    """Snapshots compare by their latest quarter, then by when they were read; ("", "") for none."""
    try:
        return str(h["latest"]["date"]), str(h["read_at"])
    except (KeyError, TypeError):
        return "", ""


def kept_holding(folder):
    """The newest shareholding snapshot in any saved version of one company, or None."""
    best = None
    for p in folder.glob("*.json"):
        try:
            h = json.loads(p.read_bytes()).get("holding")
        except (OSError, ValueError, AttributeError):
            continue
        if _holding_key(h) > _holding_key(best):
            best = h
    return best


def keep_holding(s, snap, root=None):
    """The snapshot written into the company's newest saved version in place: no new version, saved_at unchanged.
    One no newer than the kept one (an older quarter's file) is not written. Returns whether it was written."""
    root = root or MODELS
    if not SLUG.fullmatch(s or ""):
        raise HTTPException(422, "That isn't a valid company name in the address.")
    days = [p.stem for p in (root / s).glob("*.json")]
    if not days:
        raise HTTPException(404, "No saved model for that company.")
    p = model_file(f"{s}/{max(days, key=lambda v: (v[:10], len(v) == 10, v))}", root)  # as latest_doc picks it
    with HOLDING_LOCK:
        data = json.loads(p.read_bytes())
        if _holding_key(snap) <= _holding_key(data.get("holding")):
            return False
        # ponytail: a model save landing between this read and write keeps the older snapshot; the next read fixes it
        _write(p, json.dumps({**data, "holding": snap}, allow_nan=False).encode())
    return True


def holding_save(req: HoldingSave):
    """Keep what the Shareholding page just read in the company's model, for Screens, Compare and the alerts."""
    snap = req.holding.model_dump()
    snap["change"] = shareholding.change(snap["latest"], snap["year_ago"])
    return {"kept": keep_holding(req.slug, snap)}


def holding_scheduled(root=None, now=None):
    """The scheduled checks: every company added by NSE symbol whose shareholding is due (shareholding.due: never
    read, or a newer quarter's filing is out; so at most once a quarter) is read and kept, through the same polite
    client and cache as the page. NSE refusing stops it until the next run. Returns how many were kept."""
    root, today, n = root or MODELS, (now or datetime.now()).date(), 0
    for m in latest_models(root):
        sym = m.get("symbol")
        if not sym or sources.is_code(sym) or not shareholding.due(m.get("holding"), today):
            continue
        try:
            d = shareholding.history(nse(root), sources.symbol(sym), quarters=5)  # the latest back to a year before
        except (sources.Offline, ValueError):
            break
        if d.get("snapshot") and keep_holding(slug_of(m["id"]), d["snapshot"], root):
            n += 1
        if d.get("error"):
            break
    return n


app.post("/api/company/shareholding")(company_shareholding)
app.post("/api/company/shareholding/files")(company_shareholding_files)
app.post("/api/models/holding")(holding_save)
# ---- end Shareholding ----

# ---- Indices (top page, and a company against its index): NSE's published daily indices file (indices.py) ----
from backend import indices  # noqa: E402  kept with its endpoints


class CompanyIndustry(BaseModel):
    industry: str | None = Field(None, max_length=120)  # NSE's industry (company.source.industry)
    sector: str | None = Field(None, max_length=120)  # NSE's sector, when known


class IndicesRequest(BaseModel):
    company: CompanyIndustry | None = None  # given: the index this company is compared with, in `match`


class IndexHistoryRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    years: Literal[1, 3, 5, 10] = 5


def indices_today(req: IndicesRequest):
    """Every Nifty index on the latest trading day: level, change, P/E, P/B, dividend yield (POST: only this app's
    pages make it go online)."""
    try:
        return indices.snapshot(nse(), req.company and req.company.model_dump())
    except sources.Offline as e:
        raise HTTPException(503, str(e))


def indices_history(req: IndexHistoryRequest):
    """One index at each month end over 1-10 years, and where today's P/E, P/B and yield sit in that range. A few
    files a call: `complete` False means ask again (what was read stays cached)."""
    try:
        return indices.history(nse(), req.name, req.years)
    except ValueError as e:
        raise HTTPException(404, str(e))
    except sources.Offline as e:
        raise HTTPException(503, str(e))


class IndexMembersRequest(BaseModel):
    companies: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9&-]{1,20}$")]] = Field(max_length=2000)  # NSE symbols or ISINs


class IndexNameRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)


def indices_members(req: IndexMembersRequest):
    """The Nifty indices each company is in, from NSE's published list of each index. A few lists a call:
    `complete` False means ask again (what was read stays cached)."""
    return indices.members(nse(), req.companies)


def indices_constituents(req: IndexNameRequest):
    """The companies in one index, from NSE's published list."""
    try:
        return indices.constituents(nse(), req.name)
    except ValueError as e:
        raise HTTPException(404, str(e))
    except sources.Offline as e:
        raise HTTPException(503, str(e))


app.post("/api/indices")(indices_today)
app.post("/api/indices/history")(indices_history)
app.post("/api/indices/members")(indices_members)
app.post("/api/indices/constituents")(indices_constituents)
# ---- end Indices ----

# ---- Market today (top page) and the library's end-of-day figures: NSE's published daily files (market.py) ----
from backend import market  # noqa: E402  kept with its endpoints


class SymbolsRequest(BaseModel):
    symbols: list[Annotated[str, Field(max_length=30)]] = Field(max_length=2000)  # NSE symbols, the library's


def market_today():
    """Gainers, losers, most traded, highest delivery %, near 52-week highs and lows, advances and declines on the
    latest trading day (POST: only this app's pages make it go online)."""
    try:
        return market.snapshot(nse())
    except sources.Offline as e:
        raise HTTPException(503, str(e))


def market_eod(req: SymbolsRequest):
    """NSE's official close, delivery % and turnover for each symbol on the latest trading day: one file for the
    whole library. NSE refusing is an `error`, never a failure (the library shows without them)."""
    try:
        return market.eod(nse(), req.symbols)
    except sources.Offline as e:
        return {"error": str(e), "date": None, "source": None, "rows": {}}


app.post("/api/market/today")(market_today)
app.post("/api/market/eod")(market_eod)
# ---- end Market today ----

# ---- Derivatives (F&O): NSE's published F&O bhavcopy and ban list, read by rules (derivatives.py) ----
from backend import derivatives  # noqa: E402  kept with its endpoints


def derivatives_company(req: SymbolRequest):
    """A company's futures and options readings on the latest trading day ({fo: False} when NSE lists none for it).
    NSE refusing is an `error`, never a failure."""
    sym = _sym(req.symbol)
    try:
        return derivatives.company(nse(), sym)
    except sources.Offline as e:
        return {"error": str(e), "symbol": sym}


def derivatives_library(req: SymbolsRequest):
    """The library's F&O companies, the index futures and the ban list: one published file for all of them."""
    try:
        return derivatives.library(nse(), [s for s in req.symbols if sources.SYMBOL.fullmatch(s.strip().upper())])
    except sources.Offline as e:
        return {"error": str(e)}


def derivatives_participants():
    """Who holds what: FIIs', DIIs', pros' and clients' index and stock futures and index options, from NSE's
    participant-wise files (POST: only this app's pages make it go online). NSE refusing is an `error`."""
    try:
        return derivatives.participants(nse())
    except sources.Offline as e:
        return {"error": str(e)}


app.post("/api/derivatives/company")(derivatives_company)
app.post("/api/derivatives/library")(derivatives_library)
app.post("/api/derivatives/participants")(derivatives_participants)
# ---- end Derivatives ----

# ---- Board & management (Diligence): governance report, change disclosures and auditor, by rules (governance.py) ----
from backend import governance  # noqa: E402  kept with its endpoint

GOVERNANCE_UPLOAD = 12 << 20  # a resignation's zip carries the letter as a PDF: a few MB


class GovernanceRequest(BaseModel):
    symbol: str = Field(max_length=40)


def company_governance(req: GovernanceRequest):
    """The board, committees, KMP, auditor, three years of changes and the four rules. Each part carries on when
    another fails; what NSE refused is said in `error`."""
    return governance.fetch(nse(), _sym(req.symbol))


async def company_governance_files(files: list[UploadFile], symbol: str | None = Form(None)):
    """Governance, change or results XBRL files (or a resignation's zip) the user downloaded, read in memory and
    never kept: the same payload."""
    if len(files) > governance.MAX_FILES:
        raise HTTPException(422, f"Add at most {governance.MAX_FILES} files at a time.")
    got, total = [], 0
    for f in files:
        data = await f.read(GOVERNANCE_UPLOAD + 1)
        total += len(data)
        if total > GOVERNANCE_UPLOAD:
            raise HTTPException(413, f"The files are over {GOVERNANCE_UPLOAD >> 20} MB together; a governance or change XBRL file is under 200 KB.")
        got.append(((f.filename or "filing.xml")[:200], data))
    try:
        return governance.uploaded(got, _sym(symbol) if symbol else None)
    except ValueError as e:
        raise HTTPException(422, str(e))


app.post("/api/company/governance")(company_governance)
app.post("/api/company/governance/files")(company_governance_files)
# ---- end Board & management ----

# ---- Segments (Model · Segments): segment results read from the results XBRL filings by rules (segments.py) ----
from backend import segments  # noqa: E402  kept with its endpoint


class SegmentsRequest(BaseModel):
    symbol: str = Field(max_length=40)
    basis: Literal["consolidated", "standalone"] | None = None  # None: consolidated when the company files it
    # links to results XBRL files on NSE's archive (the online app's way in, besides adding files)
    links: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=segments.MAX_FILES)


def company_segments(req: SegmentsRequest):
    """Segment revenue, result, assets and liabilities across the latest years and quarters: from NSE's list of
    results filings, or from the `links` given (published files on NSE's archive, fetched when asked)."""
    sym = _sym(req.symbol)
    if not req.links:
        try:
            return segments.history(nse(), sym, req.basis)
        except sources.Offline as e:
            raise HTTPException(503, str(e))
    got = []
    for url in req.links:
        url = url.strip()
        if not (sources.allowed(url) and urlsplit(url).hostname.startswith("nsearchives.") and url.lower().endswith(".xml")):
            raise HTTPException(422, "Links must be results XBRL files (.xml) on NSE's archive, nsearchives.nseindia.in.")
        try:
            got.append(({"url": url}, nse().get(url, None, sources.MAX_XBRL)[0]))
        except sources.Offline as e:
            raise HTTPException(503, f"{url.rsplit('/', 1)[-1]}: {e}")
    try:
        return segments.read_files(got, sym)
    except ValueError as e:
        raise HTTPException(422, str(e))


async def company_segments_files(files: list[UploadFile], symbol: str | None = Form(None)):
    """Results XBRL files the user downloaded from NSE or BSE, read in memory (never kept): the same payload."""
    if len(files) > segments.MAX_FILES:
        raise HTTPException(422, f"Add at most {segments.MAX_FILES} results files at a time.")
    got = []
    for f in files:
        data = await f.read(sources.MAX_XBRL + 1)
        if len(data) > sources.MAX_XBRL:
            raise HTTPException(413, f"{f.filename} is over {sources.MAX_XBRL >> 20} MB; a results XBRL file is usually under 1 MB.")
        got.append(({"file": (f.filename or "results.xml")[:200]}, data))
    try:
        return segments.read_files(got, _sym(symbol) if symbol else None)
    except ValueError as e:
        raise HTTPException(422, str(e))


app.post("/api/company/segments")(company_segments)
app.post("/api/company/segments/files")(company_segments_files)
# ---- end Segments ----

# ---- Credit ratings (Events & disclosures · Credit ratings; Risks): rating filings read by rules (ratings.py) ----
from backend import ratings  # noqa: E402  kept with its endpoint


class RatingsRequest(BaseModel):
    symbol: str = Field(max_length=40)
    name: str | None = Field(None, max_length=200)  # the company's name: the published feeds are matched by it


def company_ratings(req: RatingsRequest):
    """The company's credit-rating filings, each letter read by rules: the latest rating per agency and instrument, the
    history, and the signals the Risks page shows. Sync, so FastAPI runs it in a thread (letters download and read)."""
    return ratings.fetch(nse(), _sym(req.symbol), bse=bse(), name=req.name)


app.post("/api/company/ratings")(company_ratings)


class LetterLink(BaseModel):
    url: str = Field(max_length=500)


def company_ratings_pdf(req: LetterLink):
    """A rating filing's PDF from the exchange's archive, passed to the browser to read (pdf.js) where this server
    can't (the shared site): fetched now, never kept, at most ratings.PASS_MAX."""
    if not ratings.letter_link(req.url):
        raise HTTPException(422, "Paste a filing’s PDF link from NSE’s archive (nsearchives.nseindia.in) or BSE’s filing "
                                 "attachments (www.bseindia.com/xml-data/corpfiling/…).")
    c = bse() if urlsplit(req.url).hostname == "www.bseindia.com" else nse()
    try:
        data = ratings.letter_file(c, req.url)
    except sources.Offline as e:
        raise HTTPException(502, str(e))
    return Response(data, media_type="application/pdf", headers={"Cache-Control": "no-store"})


class LetterPages(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?$")
    category: str = Field("Credit Rating", max_length=100)
    subject: str = Field("", max_length=2000)
    url: str | None = Field(None, max_length=500)
    source: Literal["NSE", "BSE", "File"]
    pages: list[Annotated[str, Field(max_length=20000)]] | None = Field(None, max_length=40)
    read: Literal["browser", "upload", "title"] = "browser"
    note: str | None = Field(None, max_length=300)


class RatingsPagesRequest(BaseModel):
    name: str | None = Field(None, max_length=200)
    filings: list[LetterPages] = Field(max_length=30)


def company_ratings_read(req: RatingsPagesRequest):
    """Rating letters read in the browser (the shared site has no PDF reader): their pages' text read by the same rules,
    with the same latest ratings, history and Risks signals as /api/company/ratings."""
    if sum(len(p) for f in req.filings for p in f.pages or []) > 1_500_000:
        raise HTTPException(413, "Too much letter text at once. Add fewer letters.")
    for f in req.filings:
        if f.url and not sources.allowed(f.url, sources.HOSTS | sources.BSE_HOSTS):
            raise HTTPException(422, "A filing’s link must be on NSE’s or BSE’s site.")
    return ratings.read_pages([f.model_dump() for f in req.filings], req.name)


app.post("/api/company/ratings/pdf")(company_ratings_pdf)
app.post("/api/company/ratings/read")(company_ratings_read)
# ---- end Credit ratings ----

# ---- IPOs (top page): SEBI's lists of offer documents (ipo.py); an offer document read for the statement import ----
from datetime import date as _date  # noqa: E402  (a "date" loop variable lives above)
from backend import ipo  # noqa: E402  kept with its endpoints


@app.get("/api/ipos")
def ipos():
    """The IPO pipeline: companies with a draft, red herring or final prospectus on SEBI's lists, newest first."""
    return ipo.fetch(regulators())


class OfferRequest(BaseModel):
    url: str = Field(max_length=300)  # a SEBI public-issue document page


@app.post("/api/ipos/document")
def ipo_document(req: OfferRequest):
    """An offer document's page text, downloaded from SEBI on request and not kept, for the statement import."""
    try:
        return ipo.document(regulators(), req.url)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except sources.Offline as e:
        raise HTTPException(503, str(e))


# A company built from statement figures the user checked (a PDF statement or an offer document's restated ones).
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
    dates: list[_date] = Field(min_length=2, max_length=30)
    rows: list[dict[str, FiniteFloat | None]] = Field(min_length=2, max_length=30)
    market: Market = Field(default_factory=Market)
    # An update of a saved company: its earlier years, already in crore and accepted when first saved, so that the
    # new statement's first year is derived against them (capex, cash flow, average-balance ratios).
    history_dates: list[_date] = Field(default_factory=list, max_length=30)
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


def reviewed_company(req: FinancialImportRequest):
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
    checked = Company.model_validate(co)
    return _company_payload(checked.model_dump()) | {"import_review": {"basis": req.basis, "input_unit": req.unit, "derived_fields": sorted(derived)}}


@app.post("/api/import/financials")
def import_financials(req: FinancialImportRequest):
    """Build a model only from figures explicitly confirmed in the import review."""
    try:
        return reviewed_company(req)
    except HTTPException:
        raise
    except (ValueError, ValidationError, OverflowError) as exc:
        raise HTTPException(422, str(exc))
# ---- end IPOs ----

# ---- Economy (top page; the DCF's risk-free rate and terminal growth checks): MoSPI's open API and RBI (economy.py) ----
from backend import economy  # noqa: E402  kept with its endpoint


def economy_client(root=None):
    """MoSPI's API and RBI's pages: a polite client of their own (one request a second per site), no home page first."""
    root = root or MODELS
    with _clients_lock:
        key = (root, "economy")
        if key not in _clients:
            _clients[key] = sources.Client(_cache(root, "economy"), economy.HOSTS, None, name="MoSPI and RBI",
                                           api={"Accept": "application/json, text/html, */*"})
        return _clients[key]


@app.get("/api/economy")
def economy_data():
    """CPI and WPI inflation, IIP and real GDP growth (MoSPI), the repo rate and the 10-year bond yield (RBI): latest
    values and about ten years back, each with its period, release and source."""
    return economy.fetch(economy_client())
# ---- end Economy ----


mimetypes.add_type("application/manifest+json", ".webmanifest")  # the install manifest


# ---------- today in your companies: the exchanges' published feeds and files (backend/feeds.py) ----------

class Covered(BaseModel):
    """A company covered: NSE symbol and BSE scrip code when known (an upload has neither: blank or None), and name."""
    symbol: str | None = Field(None, max_length=40)
    name: str = Field("", max_length=200)
    code: str | None = Field(None, max_length=20)  # BSE scrip code

    @model_validator(mode="after")
    def _clean(self):
        """Only a real symbol or scrip code is used to match; anything else matches by name."""
        s = (self.symbol or "").strip().upper()
        self.symbol = s if re.fullmatch(r"[A-Z0-9&-]{1,20}", s) else None
        self.code = self.code.strip() if self.code and re.fullmatch(r"\d{6}", self.code.strip()) else None
        return self


class TodayRequest(BaseModel):
    companies: list[Covered] = Field(default_factory=list, max_length=500)


@app.post("/api/feeds/today")
def feeds_today(req: TodayRequest):
    """Today's exchange filings and large deals in the companies covered, and SEBI's and RBI's latest press
    releases: published feeds and files only, each item linked to its original."""
    return feeds.today(nse(), bse(), regulators(), [c.model_dump() for c in req.companies])


# ---- Results just filed (NSE's integrated-filing feed): "Update model with these results" in one click. The filing is
# read like an XBRL upload (/api/xbrl); the client sends it on to /api/track/apply, as Check for new results does ----

class ResultsLatestRequest(BaseModel):
    company: Covered


@app.post("/api/results/latest")
def results_latest(req: ResultsLatestRequest):
    """The results this company filed in NSE's integrated-filing feed (its latest few days), newest first."""
    items, why = feeds.results_of(nse(), req.company.model_dump())
    return {"items": items, "problem": why}


class FeedFilingRequest(BaseModel):
    url: str = Field(max_length=500)  # a feed item's link; feeds.results_xbrl decides whether it is fetched
    company: Company | None = None  # the open model's company: the filing is checked against it and its period added


def with_filing(co: Company, f):
    """co with the filing's period added by rules -> (company dict, None), or (None, why not, in plain words). A
    quarter right after the model's last one joins its quarters, a lender's on its own lines (an annual filing also
    gives the fourth quarter when the three before it are there); a year about a year after the last one becomes a
    reported year (filing_row). A period the model has, a gap, the other basis (consolidated or standalone) or a half
    year adds nothing."""
    c, f_end = co.model_dump(), model._iso(f.get("period_end") or "")
    lend, basis, q = c.get("kind") == "lender", (c.get("source") or {}).get("basis"), c.get("quarters")
    quarters = lender.filing_quarters if lend else model.filing_quarters  # a lender's quarters keep its own lines
    eng = book(c) if lend else None
    if eng is not lender and lend and f.get("kind") != "annual":
        return None, "An insurer’s quarters aren’t read yet; its annual results add a year."
    if f_end is None:
        return None, "The filing doesn’t say which period it covers."
    if f.get("consolidated") is not None and basis in ("consolidated", "standalone") and f["consolidated"] != (basis == "consolidated"):
        return None, (f"This is the {'consolidated' if f['consolidated'] else 'standalone'} filing and the model uses "
                      f"{basis} figures. A company with subsidiaries files both: use its other filing.")
    if f.get("kind") == "annual":
        last = c["dates"][-1]
        if f_end <= last:
            return None, f"The model already has {model.fy(f_end)}."
        if not 330 <= (f_end - last).days <= 400:
            return None, f"The model’s last year is {model.fy(last)}, so {model.fy(f_end)} would leave a gap. Add the missing year first."
        row = (eng.filing_row if lend else model.filing_row)(f["facts"])
        if row is None or (eng is not lender and lend and insurer.kind_of(eng.derive([row])) != eng.kind):
            return None, "The filing has no balance sheet, so its year can’t be added."
        new = (eng.derive if lend else model._derive)([c["hist"][-1], row])[-1]  # the years before stay as they are
        m, src, n = c["market"], c.get("source"), len(c["dates"])
        pad = lambda xs: [*(xs or [None] * n), None]  # noqa: E731  no price or share count yet for the new year
        c.update(dates=[*c["dates"], f_end], hist=[*c["hist"], new],
                 market={**m, "price_hist": pad(m.get("price_hist")), "shares_hist": pad(m.get("shares_hist"))})
        if src:
            c["source"] = {**src, "years": {**(src.get("years") or {}), model.fy(f_end): "NSE filing"}}
        nq = None if not q else quarters([f], keep=max(12, len(q["dates"])), have=q)
        if nq and nq["dates"][-1] > q["dates"][-1]:  # the fourth quarter, worked out from the year
            c["quarters"] = nq
        return c, None
    if f.get("kind") != "quarter":
        return None, "This filing covers a half year; the model takes years and quarters, so it adds no period."
    if lend and lender.quarter_row(f["facts"]) is None:
        return None, "The filing has no interest earned, profit before tax or net profit, so its quarter can’t be added."
    qd = q["dates"] if q else []
    if qd and f_end <= qd[-1]:
        return None, f"The model already has the quarter to {f_end:%b %Y}."
    if qd and not 80 <= (f_end - qd[-1]).days <= 100:
        return None, f"The model’s quarters run to {qd[-1]:%b %Y}, so {f_end:%b %Y} would leave a gap. Add the missing quarter first."
    return {**c, "quarters": quarters([f], keep=max(12, len(qd)), have=q)}, None


def feed_filing(req: FeedFilingRequest, mappings=None, keep=True):
    """A results XBRL from the integrated-filing feed, fetched (only links feeds.results_xbrl allows, through the
    polite client, size-capped) and read like an upload -> {filing, company: the open model's with the filing's period
    added (with_filing) or None, why: the reason when None}. keep: the raw file is kept to be read again when a
    mapping is approved, as an upload's is (not on the hosted site)."""
    try:
        url = feeds.results_xbrl(req.url)
    except ValueError as e:
        raise HTTPException(422, str(e))
    c = nse()
    try:
        data, _ = c.get(url, None, sources.MAX_XBRL)  # a filed document never changes: cached for good
        x = model.parse_xbrl(data, mappings=mappings, company=req.company.model_dump() if req.company else None)
    except sources.Offline as e:
        raise HTTPException(503, str(e))
    except ValueError as e:
        c.path(url).unlink(missing_ok=True)  # a block page or a bad file: fetched again next time
        raise HTTPException(422, f"NSE’s file couldn’t be read as results: {e}")
    fid = hashlib.sha1(data).hexdigest()[:12]
    if keep:
        _write(MODELS / FILINGS / f"{fid}.xml", data)
    f = {"id": fid, "file": url.rsplit("/", 1)[-1], "url": url, **x}
    new, why = with_filing(req.company, f) if req.company else (None, None)
    return {"filing": f, "company": new and Company.model_validate(new).model_dump(mode="json"), "why": why}


@app.post("/api/results/filing")
def results_filing(req: FeedFilingRequest):
    return feed_filing(req, load_mappings(MODELS))


# ---- Dividends (Monitor & publish · Dividends) and Coverage's calendar of ex-dates and board meetings (dividends.py) ----
from backend import dividends  # noqa: E402  kept with its endpoints


class DividendsRequest(BaseModel):
    company: Company
    symbol: str | None = Field(None, max_length=40)  # NSE symbol: its corporate actions adjust DPS and list each dividend
    price: FiniteFloat | None = None  # CMP, for today's yield
    prices: PriceSeries | None = None  # the daily prices saved with the model, for each year end's yield


def company_dividends(req: DividendsRequest):
    """DPS, payout, yield, growth and cover from the model's statements, adjusted for bonus issues and splits with
    NSE's corporate actions where this app reads them (the same cached list as Events & disclosures). On the shared
    site NSE's list isn't read: a note and links say where to read it."""
    today = datetime.now(events.IST).replace(tzinfo=None)
    sym = _sym(req.symbol) if req.symbol else None
    acts = {"rows": [], "error": None, "note": None, "links": [], "at": None}
    if sym:
        try:
            d, age = nse().json(events.actions_url(sym, today))
            acts.update(rows=events.actions(d, today), at=events._at(age))
        except sources.NotPublished:
            acts.update(links=events.links(sym, "actions"),
                        note="This shared site doesn’t read NSE’s list of corporate actions, so the dividends declared aren’t "
                             "listed here and a bonus issue is adjusted only where your Excel export’s share count already is. "
                             "The app on your computer reads them; or read them on the exchange.")
        except sources.Offline as e:
            acts["error"] = str(e)
    co = req.company
    out = dividends.analyse(co.hist, co.dates, model.labels(co.dates), co.market.model_dump(), acts.pop("rows"),
                            req.price or co.market.price, req.prices.model_dump() if req.prices else None)
    return {**out, "symbol": sym, "actions": acts}


CALENDAR_DAYS = 60


class CalendarRequest(BaseModel):
    companies: list[Covered] = Field(default_factory=list, max_length=500)


def library_calendar(req: CalendarRequest, root=None):
    """Ex-dates and board meetings in the next 60 days for the companies covered. On your computer: NSE's lists as the
    Events and Dividends pages last read them (from the cache only, never online); `unread` names the symbols with
    neither list kept. On the shared site: BSE's published feed of corporate actions going ex today, matched by name."""
    today = datetime.now(events.IST).replace(tzinfo=None)
    items, unread, problems = [], [], []
    cos = [c.model_dump() for c in req.companies]
    site = getattr(sources, "SITE_API", True)
    if site:
        for c in cos:
            s = (c["symbol"] or "").upper()
            if not s or sources.is_code(s):
                continue
            a, m = (_kept(root or MODELS, f, s, today) for f in (events.actions_url, events.meetings_url))
            if a is None and m is None:
                unread.append(s)
                continue
            items += dividends.coming(events.actions(a or [], today), events.meetings(m or [], today), today, CALENDAR_DAYS,
                                      {"symbol": s, "name": c["name"]})
    else:
        try:
            data, _ = bse(root).get(events.BSE_ACTIONS, events.FEED_AGE, check=events._is_feed)
            for c in cos:
                items += dividends.coming(events.bse_actions(data, c["name"], today), [], today, CALENDAR_DAYS,
                                          {"symbol": c["symbol"], "name": c["name"]})
        except sources.Offline as e:
            problems.append(str(e))
    items.sort(key=lambda x: (x["date"], x["name"]))
    return {"items": items, "unread": sorted(set(unread)), "problems": problems, "days": CALENDAR_DAYS, "site_api": site,
            "links": [{"label": "NSE’s corporate actions", "url": f"{sources.NSE}/companies-listing/corporate-filings-actions"},
                      {"label": "BSE’s corporate actions", "url": "https://www.bseindia.com/corporates/corporates_act.html"}]}


app.post("/api/company/dividends")(company_dividends)
app.post("/api/calendar")(library_calendar)
# ---- end Dividends ----

# ---- Insiders & deals (top page /insiders): who's buying and selling across the library (backend/insiders.py) ----
from backend import insiders  # noqa: E402  kept with its endpoints


def insider_brief(root, sym, memo):
    """insiders.brief from the PIT and SAST lists kept for an NSE symbol (cache only, never online); None when never
    read, or on the hosted site. memo: one reading per symbol per listing."""
    if not sym or sources.is_code(sym) or not getattr(sources, "SITE_API", True):
        return None
    if sym not in memo:
        today = datetime.now(events.IST).replace(tzinfo=None)
        pit, sast, at = insiders.kept(nse(root), sym, today)
        memo[sym] = {**insiders.brief(pit, sast, today), "at": at} if at else None
    return memo[sym]


class InsiderCompany(Covered):
    slug: str | None = Field(None, max_length=80)  # the company's page in the library, for links


class InsidersRequest(BaseModel):
    companies: list[InsiderCompany] = Field(default_factory=list, max_length=500)  # the hosted site's browser library


def _prices(model_id, root):
    """The daily prices saved with a model ({dates, close}), or None."""
    try:
        p = load_model(model_id, root).deal_inputs()[0].prices
    except HTTPException:
        return None
    return p and {"dates": [str(d) for d in p.dates], "close": p.close}


def insiders_view(req: InsidersRequest):
    """The Insiders & deals page. On your computer: the library's companies, each with the PIT and SAST lists kept
    from NSE (cache only: the Events page's reads or Refresh all), and today's deals and filings. On the hosted site
    (sources.SITE_API off): the companies the browser sends, with today's published deal files and filing feeds only."""
    root = MODELS
    today = datetime.now(events.IST).replace(tzinfo=None)
    local = getattr(sources, "SITE_API", True)
    if local:
        cos = []
        for m in latest_models(root):
            sym = m.get("symbol")
            pit, sast, at = insiders.kept(nse(root), sym, today) if sym and not sources.is_code(sym) else ([], [], None)
            cos.append({"symbol": sym, "name": m["company"], "slug": slug_of(m["id"]), "code": None, "pit": pit, "sast": sast,
                        "at": at, "holding": m.get("holding"), "series": _prices(m["id"], root) if pit else None})
    else:
        cos = [c.model_dump() for c in req.companies]
    deals, filings, problems = insiders.today(nse(root), bse(root), cos)
    return {**insiders.view(cos, today, deals, filings), "site_api": local, "problems": problems,
            "deals_history": feeds.NSE_DEALS_PAGE}


INSIDERS_LOCK = threading.Lock()  # one walk of the library at a time


def _one_walk(steps):
    """steps while holding INSIDERS_LOCK, or one error line when a walk is already running."""
    if not INSIDERS_LOCK.acquire(blocking=False):
        raise ValueError("A refresh of insider trades is already running.")
    try:
        yield from steps
    finally:
        INSIDERS_LOCK.release()


def insiders_refresh():
    """Refresh all: each library company's PIT and SAST lists from NSE, one request a second, the fresh ones skipped;
    JSON lines with progress. Closing the request stops it after the request in hand."""
    root = MODELS
    syms = list(dict.fromkeys(m["symbol"] for m in latest_models(root) if m.get("symbol") and not sources.is_code(m["symbol"])))
    today = datetime.now(events.IST).replace(tzinfo=None)
    return _stream(_one_walk(insiders.refresh(nse(root), syms, today)), "reading insider trades",
                   "open a company's Events & disclosures page")


app.post("/api/insiders")(insiders_view)
app.post("/api/insiders/refresh")(insiders_refresh)
# ---- end Insiders & deals ----


# ---------- fund holdings: a fund house's monthly portfolio disclosure, uploaded (backend/funds.py) ----------

FUNDS_MAX = 12 << 20  # a large fund house's month runs to a few MB


def funds_holders(data, name, companies):
    """The schemes in an uploaded portfolio disclosure that hold the companies covered; 422 when it isn't one."""
    try:
        cover = json.loads(companies or "[]")
        cover = [Covered.model_validate(c).model_dump() for c in cover][:500] if isinstance(cover, list) else []
    except (ValueError, ValidationError):
        raise HTTPException(422, "The list of companies sent with the file isn't valid.")
    try:
        p = funds.read(data, name)
    except ValueError as e:
        raise HTTPException(422, str(e))
    try:
        by_isin, why = funds.isins(nse()), None
    except sources.Offline as e:  # matched by name alone
        by_isin, why = {}, f"Matched by company name only: {e}"
    return {"fund_house": p["fund_house"], "month": p["month"], "file": name, "schemes": len(p["schemes"]),
            "holdings": sum(len(s["holdings"]) for s in p["schemes"]), "holders": funds.holders(p, cover, by_isin),
            "tops": funds.tops(p), "note": why}


@app.post("/api/funds/holders")
async def funds_upload(file: UploadFile, companies: str = Form("[]")):
    data = await file.read(FUNDS_MAX + 1)
    if len(data) > FUNDS_MAX:
        raise HTTPException(413, "That file is over 12 MB. A fund house's monthly portfolio is usually a few MB.")
    return funds_holders(data, Path(file.filename or "portfolio.xlsx").name, companies)

# ---- Mutual funds: NAVs and returns from AMFI's NAV files (backend/mfnav.py); the local app only (AMFI's terms) ----
from backend import mfnav  # noqa: E402  kept with its endpoints


def amfi(root=None):
    """AMFI's polite client: its own cache folder (files kept a few days at most, mfnav.prune)."""
    root = root or MODELS
    with _clients_lock:
        key = (root, "amfi")
        if key not in _clients:
            _clients[key] = mfnav.client(_cache(root, "amfi"))
        return _clients[key]


class MfSearchRequest(BaseModel):
    q: str = Field(max_length=80)


class MfReturnsRequest(BaseModel):
    codes: list[Annotated[str, Field(pattern=r"^\d{1,7}$")]] = Field(min_length=1, max_length=4)


class MfSeriesRequest(BaseModel):
    code: str = Field(pattern=r"^\d{1,7}$")
    years: Literal[1, 3, 5] = 1


def _mf_rows():
    try:
        return mfnav.today_rows(amfi())
    except sources.Offline as e:
        raise HTTPException(503, str(e))


@app.post("/api/mf/search")
def mf_search(req: MfSearchRequest):
    """Schemes by name, scheme code or ISIN, from today's NAV file."""
    rows, age = _mf_rows()
    return {"results": mfnav.search(rows, req.q), "as_of": max((r["date"] or "" for r in rows), default=None),
            "at": _ago(age), "source": mfnav.HOME}


@app.post("/api/mf/returns")
def mf_returns(req: MfReturnsRequest):
    """Each scheme's NAV, returns, benchmark and category median (up to four, for comparing)."""
    rows, _ = _mf_rows()
    out = []
    for code in dict.fromkeys(req.codes):
        try:
            out.append(mfnav.returns(amfi(), rows, code, nse()))
        except sources.Offline as e:
            out.append({"code": code, "error": str(e)})
    return {"schemes": out}


@app.post("/api/mf/series")
def mf_series(req: MfSeriesRequest):
    """A scheme's NAV a month apart over 1, 3 or 5 years, its benchmark beside it, volatility, drawdown, rolling returns."""
    rows, _ = _mf_rows()
    try:
        return mfnav.series(amfi(), rows, req.code, req.years, nse())
    except sources.Offline as e:
        raise HTTPException(503, str(e))
# ---- end Mutual funds ----


# ---------- tables for Excel (F10): read-only, from the saved library, for Data > Get Data > From Web ----------

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")  # a company folder, as in MODEL_ID
TABLE_TYPES = {"csv": "text/csv; charset=utf-8", "html": "text/html; charset=utf-8", "iqy": "text/plain; charset=utf-8"}


def latest_doc(s, root=None):
    """The newest saved version of one company (a day's file is newer than the copies kept that day)."""
    root = root or MODELS
    if not SLUG.fullmatch(s or ""):
        raise HTTPException(422, "That isn't a valid company name in the address.")
    days = sorted((p.stem for p in (root / s).glob("*.json")), key=lambda v: (v[:10], len(v) == 10, v), reverse=True)
    if not days:
        raise HTTPException(404, "No saved model for that company. Open it in the app once so it is saved.")
    return load_model(f"{s}/{days[0]}", root)


def _fmt(fmt):
    if fmt not in TABLE_TYPES:
        raise HTTPException(404, "Tables come as .csv, .html or .iqy.")


def _table(request, fmt, title, head, rows, wide=None):
    if fmt == "iqy":  # an Excel web query file pointing at the .html table
        url = str(request.url.replace(path=request.url.path[:-3] + "html", query=""))
        return Response(tables.iqy(url), media_type=TABLE_TYPES[fmt],
                        headers={"Content-Disposition": f'attachment; filename="{request.url.path.rsplit("/", 1)[-1]}"'})
    text = tables.csv_text(rows, head) if fmt == "csv" else tables.html_table(title, *(wide or (head, rows)))
    return Response(text, media_type=TABLE_TYPES[fmt], headers={"Cache-Control": "no-store"})


@app.get("/api/table/library.{fmt}")
def table_library(request: Request, fmt: str):
    """Every company in the library, newest version: CMP, bear/base/bull fair value, multiples, last year's figures."""
    _fmt(fmt)
    return _table(request, fmt, "Library", tables.LIBRARY, tables.library_rows(latest_models()))


@app.get("/api/table/{s}/{name}.{fmt}")
def table_company(request: Request, s: str, name: str, fmt: str):
    """One statement of a company's newest saved model: reported years, then the forecast for its chosen case."""
    _fmt(fmt)
    if name not in tables.STATEMENTS:
        raise HTTPException(404, f"Tables: {', '.join(tables.STATEMENTS)}.")
    doc = latest_doc(s)
    co, sc, n, out = doc.projection()
    t = tables.statement(co, model.expand(sc[doc.active], n), out[doc.active], name, doc.active)
    if t is None:
        raise HTTPException(404, f"{doc.company.name} has no {tables.STATEMENTS[name][0].lower()} table.")
    title = f"{doc.company.name}: {t['title']}"
    return _table(request, fmt, title, tables.HEAD, tables.long_rows(doc.company.name, name, t), tables.wide(t))


# ---- Alerts: conditions per company or watched ticker, checked by rules on data already loaded (alerts.py) ----
from backend import alerts  # noqa: E402  kept with its endpoints

ALERTS = "alerts.json"  # library root, beside portfolio.json: {"alerts": [Alert]}
ALERTS_LOCK = threading.Lock()  # a Coverage check and the scheduled one must not overwrite each other's changes


class AlertSpec(BaseModel):
    key: str = Field(min_length=1, max_length=60)  # the NSE symbol (or ticker), else the model's folder name
    name: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(None, max_length=80, pattern=r"^[a-z0-9-]+$")  # the model, for links to the evidence
    kind: Literal[tuple(alerts.KINDS)]  # type: ignore[valid-type]
    level: FiniteFloat | None = Field(None, ge=-1e9, le=1e9)  # Rs, %, or an RSI reading, as the kind says
    scenario: Literal["bear", "base", "bull"] | None = None
    category: Literal[tuple(alerts.CATEGORIES)] | None = None  # type: ignore[valid-type]


class Alert(AlertSpec):
    id: str = Field(max_length=40, pattern=r"^[a-z0-9]+$")
    created_at: str = Field(max_length=40)
    state: dict = Field(default_factory=dict)  # the rule's memory: on (a level), mark (a change), seen (events)
    fired_at: str | None = Field(None, max_length=40)
    reason: str | None = Field(None, max_length=1000)
    link: str | None = Field(None, max_length=1000)
    count: int = 0
    dismissed_at: str | None = Field(None, max_length=40)
    snoozed_until: str | None = Field(None, max_length=40)


class AlertList(BaseModel):
    alerts: list[Alert] = Field(max_length=alerts.MAX)


class AlertCheck(BaseModel):
    """What a page has loaded anyway: library rows, watched tickers, the Today panel's feeds, or ready-made facts per
    key (the credit ratings and shareholding pages send these)."""
    rows: list[dict] = Field(default_factory=list, max_length=2000)
    watch: list[dict] = Field(default_factory=list, max_length=500)
    today: dict | None = None
    facts: dict[str, dict] = Field(default_factory=dict, max_length=500)


class AlertOp(BaseModel):
    add: AlertSpec | None = None
    delete: str | None = Field(None, max_length=40)
    dismiss: str | None = Field(None, max_length=40)
    snooze: str | None = Field(None, max_length=40)
    days: int = Field(1, ge=1, le=30)
    check: AlertCheck | None = None


class AlertApply(AlertOp):
    alerts: list[Alert] = Field(default_factory=list, max_length=alerts.MAX)  # the online app's list, kept in the browser


def _alerts(root=None, strict=False):
    """(alerts, damaged), as _holdings: a damaged file reads as empty; strict makes it a 409, so a write never replaces it."""
    try:
        return AlertList.model_validate_json(((root or MODELS) / ALERTS).read_bytes()).model_dump()["alerts"], False
    except FileNotFoundError:
        return [], False
    except (OSError, ValidationError):
        if strict:
            raise HTTPException(409, f"{ALERTS} in the models folder is damaged; move it away and try again.")
        return [], True


def _alert_op(lst, op):
    """One change (alerts.apply), with a check's facts built from what the page sent."""
    o = op.model_dump(exclude={"alerts", "check"})
    if op.check:
        c = op.check
        o["check"] = alerts.merge(alerts.from_rows(c.rows), alerts.from_watch(c.watch), alerts.from_today(c.today, c.rows), c.facts)
    try:
        return alerts.apply(lst, o, alerts.stamp())
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))


def alerts_get():
    lst, damaged = _alerts()
    return {"alerts": lst, "damaged": damaged}


def alerts_post(op: AlertOp):
    """Add, delete, dismiss or snooze an alert, or check them all against what the page loaded."""
    with ALERTS_LOCK:
        lst, _ = _alerts(strict=True)
        if op.check and not lst:
            return {"alerts": [], "fired": [], "damaged": False}
        out, fired = _alert_op(lst, op)
        _write(MODELS / ALERTS, json.dumps({"alerts": out}).encode())
    return {"alerts": out, "fired": fired, "damaged": False}


def alerts_apply(req: AlertApply):
    """The online app's alerts (kept in the visitor's browser): its list and one change -> the list after it and what
    fired. Nothing is kept here and nothing goes online."""
    out, fired = _alert_op([a.model_dump() for a in req.alerts], req)
    return {"alerts": out, "fired": fired}


def alerts_scheduled(root=None):
    """After the scheduled prices and results: every alert against the library rows, the watched tickers' prices and
    NSE's end-of-day file (one published file for the whole library). Returns how many fired."""
    root = root or MODELS
    if not _alerts(root)[0]:
        return 0
    rows = latest_models(root)
    syms = sorted({r["symbol"] for r in rows if r.get("symbol") and not sources.is_code(r["symbol"])})
    try:
        eod = market.eod(nse(root), syms)["rows"] if syms else {}
    except sources.Offline:
        eod = {}
    rows = [{**r, "eod": eod.get(r.get("symbol"))} for r in rows]
    facts = alerts.merge(alerts.from_rows(rows), alerts.from_watch(watchlist(root)["watch"]))
    with ALERTS_LOCK:
        lst, damaged = _alerts(root)
        if damaged:
            return 0
        fired = alerts.check(lst, facts, alerts.stamp())
        _write(root / ALERTS, json.dumps({"alerts": lst}).encode())
    return len(fired)


app.get("/api/alerts")(alerts_get)
app.post("/api/alerts")(alerts_post)
app.post("/api/alerts/apply")(alerts_apply)
# ---- end Alerts ----


# ---- Tags and lists: your own labels on library companies, and named lists of them (Coverage, Screens, Compare) ----
from pydantic import StringConstraints  # noqa: E402  kept with its endpoints

TAGS = "tags.json"  # library root, beside portfolio.json: {"tags": {slug: [tag]}, "lists": {name: [slug]}}
LibSlug = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,80}$")]  # a company's folder in the library
TagName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


def _unique(xs):
    """Each name once, in the order first given (" core" and "core " are the same tag once trimmed)."""
    return list(dict.fromkeys(xs))


class TagBook(BaseModel):
    tags: dict[LibSlug, Annotated[list[TagName], AfterValidator(_unique), Field(max_length=20)]] = Field(default_factory=dict, max_length=3000)
    lists: dict[TagName, Annotated[list[LibSlug], AfterValidator(_unique), Field(max_length=500)]] = Field(default_factory=dict, max_length=100)

    @model_validator(mode="after")
    def _drop_empty(self):  # a company with no tags left is no longer listed
        self.tags = {k: v for k, v in self.tags.items() if v}
        return self


def _tags(strict=False):
    """(book, damaged), as _screens: a damaged file reads as empty; strict makes it a 409, so a save never replaces it."""
    try:
        return TagBook.model_validate_json((MODELS / TAGS).read_bytes()).model_dump(), False
    except FileNotFoundError:
        return TagBook().model_dump(), False
    except (OSError, ValidationError):
        if strict:
            raise HTTPException(409, f"{TAGS} in the models folder is damaged; move it away and try again.")
        return TagBook().model_dump(), True


@app.get("/api/tags")
def tags_get():
    book, damaged = _tags()
    return {**book, "damaged": damaged}


@app.post("/api/tags")
def tags_post(req: TagBook):
    """The whole book of tags and lists (a change on any page sends it all back, like saved screens)."""
    _tags(strict=True)
    _write(MODELS / TAGS, req.model_dump_json().encode())
    return {**req.model_dump(), "damaged": False}
# ---- end Tags and lists ----

# ---- Quick look (look.py): any listed company at a glance, before or without a model ----
from backend import look  # noqa: E402  kept with its endpoint


class LookRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=30)


def quick_look(req: LookRequest):
    """Price, P/E and P/B against their own past, dividends, holding, filings and size group for one listing (POST:
    only this app's pages make the server go online). Each part says what it couldn't read; kept 15 minutes."""
    try:
        return look.look(nse(), bse(), req.symbol)
    except ValueError as e:
        raise HTTPException(422, str(e))


app.post("/api/look")(quick_look)
# ---- end Quick look ----


class AppPages(StaticFiles):
    """web/dist, plus the app's own page addresses (/c/tcs/valuation...): any other path without a file extension gets
    index.html, so a page opened from its URL, a reload or a new tab works. /api never falls back: a wrong API path is a
    404, not a page, and a missing asset (a dot in its name) stays a 404."""

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as e:
            name = path.rsplit("/", 1)[-1]
            if e.status_code != 404 or path.split("/", 1)[0] == "api" or "." in name:
                raise
            return await super().get_response("index.html", scope)


dist = Path(__file__).resolve().parents[1] / "web" / "dist"
if dist.exists():
    app.mount("/", AppPages(directory=dist, html=True), name="web")
