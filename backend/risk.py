"""Market risk from daily prices (docs/DEALS_PLAN.md, Phase 5). Rules only, standard library only.

Prices come from Yahoo Finance (yahoo.py) or a CSV upload: per company its daily closes, optionally with the
Nifty's on the same dates. Per stock: annualised volatility, beta against the index (and the beta unlevered and
relevered at a target capital structure, for the WACC), maximum drawdown, Sharpe and Sortino ratios, and one-day
value at risk and expected shortfall. For a portfolio: historical, parametric and Monte Carlo VaR and expected
shortfall, the correlation matrix, each holding's share of the risk, and the worst historical windows replayed.

Returns are simple daily returns on consecutive closes; a year has 252 trading days."""
import math
import random
import statistics

DAYS = 252
MAX_ROWS = 5000
MC_PATHS = 10000
SEED = 7  # Monte Carlo draws are seeded: the same inputs give the same VaR


def parse_csv(text):
    """Daily prices from a CSV -> sorted {dates, close, index}. Quoted numbers with thousands separators ("1,520.50")
    are read whole. With a header, columns are found by name: the date, the close ("Adj Close" first, then "Close"
    or "Price") and the index ("Nifty", "Index", "Benchmark"); without one, the order is date, close[, index], and a
    file with more columns is refused rather than guessed. Dates as YYYY-MM-DD or day first (DD-MM-YYYY,
    DD/MM/YYYY). The latest MAX_ROWS days are kept."""
    import csv
    import io
    rows = list(csv.reader(io.StringIO(text.replace("\t", ","))))
    rows = [[c.strip() for c in r] for r in rows if any(c.strip() for c in r)]
    if not rows:
        return {"dates": [], "close": [], "index": [], "error": "No rows."}
    head = [c.lower() for c in rows[0]]
    named = _date(rows[0][0]) is None  # the first row is a header when its first cell isn't a date
    if named:
        pick = lambda *names: next((head.index(h) for n in names for h in head if h == n or h.startswith(n)), None)  # noqa: E731
        di = pick("date", "timestamp", "day")
        ci = pick("adj close", "adj. close", "adjusted close", "close", "closing price", "price", "ltp")
        xi = next((i for i, h in enumerate(head) if i not in (di, ci) and any(w in h for w in ("nifty", "index", "benchmark", "sensex"))), None)
        if di is None or ci is None:
            if len(head) > 3:
                return {"dates": [], "close": [], "index": [], "error": "Couldn't find the date and close columns by name: label them Date and Close (and Nifty)."}
            di, ci, xi = 0, 1, 2 if len(head) > 2 else None
        body = rows[1:]
    else:
        if len(rows[0]) > 3:
            return {"dates": [], "close": [], "index": [], "error": "More than three columns without a header: add one naming Date, Close and Nifty."}
        di, ci, xi, body = 0, 1, (2 if len(rows[0]) > 2 else None), rows
    out = {}
    for r in body:
        d = _date(r[di]) if di < len(r) else None
        close = _num(r[ci]) if ci < len(r) else None
        if d is None or close is None or close <= 0:
            continue
        idx = _num(r[xi]) if xi is not None and xi < len(r) else None
        out[d] = (close, idx if idx is not None and idx > 0 else None)
    dates = sorted(out)[-MAX_ROWS:]
    return {"dates": dates, "close": [out[d][0] for d in dates], "index": [out[d][1] for d in dates], "error": None}


def _num(s):
    try:
        x = float(s.replace(",", "").replace("₹", "").strip())
    except (ValueError, AttributeError):
        return None
    return x if math.isfinite(x) else None  # "nan", "inf" and 1e400 parse as floats but aren't prices


def _date(s):
    """ISO date of a real calendar day (no 30 February), or None. Day first, or NSE's own 01-Jan-2024."""
    from datetime import datetime
    for f in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(s, f).date().isoformat()
        except ValueError:
            pass
    return None


def returns(xs):
    return [b / a - 1 for a, b in zip(xs, xs[1:]) if a and b]


def _quantile(xs, q):
    """Inclusive empirical quantile (Excel PERCENTILE.INC)."""
    s = sorted(xs)
    pos = (len(s) - 1) * q
    lo = math.floor(pos)
    return s[lo] + (s[min(lo + 1, len(s) - 1)] - s[lo]) * (pos - lo)


def var_es(rets, level):
    """One-day historical VaR and expected shortfall at `level` (0.95, 0.99), as positive losses."""
    if len(rets) < 20:
        return None, None
    cut = _quantile(rets, 1 - level)
    tail = [r for r in rets if r <= cut]
    return -cut, -statistics.fmean(tail)


Z = {0.95: 1.6448536269514722, 0.99: 2.3263478740408408}


def stock(series, rf=0.065, levered=None):
    """Risk of one stock from parse_csv() output. levered: {tax, d_e_now, d_e_target} to unlever the observed beta
    at today's debt/equity and relever it at a target (Hamada: beta_u = beta / (1 + (1 - t) D/E))."""
    p = series["close"]
    r = returns(p)
    if len(r) < 20:
        return {"error": "At least 21 daily prices are needed."}
    mu, sd = statistics.fmean(r), statistics.stdev(r)
    vol = sd * math.sqrt(DAYS)
    from datetime import date
    years = (date.fromisoformat(series["dates"][-1]) - date.fromisoformat(series["dates"][0])).days / 365.25
    cagr = (p[-1] / p[0]) ** (1 / years) - 1 if years > 0 else None
    # Sharpe and Sortino on daily excess returns over the risk-free rate (arithmetic, as the volatility is)
    rf_d = (1 + rf) ** (1 / DAYS) - 1
    excess = mu - rf_d
    down = [min(0.0, x - rf_d) for x in r]
    dd = math.sqrt(statistics.fmean([x * x for x in down])) * math.sqrt(DAYS)
    peak, mdd, start, worst = p[0], 0.0, 0, (0, 0)
    for i, x in enumerate(p):
        if x > peak:
            peak, start = x, i
        if (dd_i := x / peak - 1) < mdd:
            mdd, worst = dd_i, (start, i)
    out = {"error": None, "days": len(p), "from": series["dates"][0], "to": series["dates"][-1], "vol": vol, "cagr": cagr,
           "sharpe": excess * DAYS / vol if vol > 0 else None,
           "sortino": excess * DAYS / dd if dd > 0 else None,
           "max_drawdown": mdd, "drawdown_from": series["dates"][worst[0]], "drawdown_to": series["dates"][worst[1]],
           "beta": None, "correlation": None}
    for lvl in (0.95, 0.99):
        v, e = var_es(r, lvl)
        out[f"var{int(lvl * 100)}"], out[f"es{int(lvl * 100)}"] = v, e
        out[f"var{int(lvl * 100)}_parametric"] = Z[lvl] * sd - mu
    pairs = [(a, b) for a, b in zip(_pairs(series["close"], series["index"]), _pairs(series["index"], series["close"])) if a is not None]
    sr = [x for x, _ in pairs]
    mr = [y for _, y in pairs]
    if len(mr) >= 20 and statistics.pvariance(mr) > 0:
        beta = statistics.covariance(sr, mr) / statistics.variance(mr)
        # an unchanged price (a suspended stock) has beta 0 and no correlation; statistics.correlation would raise
        out["beta"], out["correlation"] = beta, statistics.correlation(sr, mr) if statistics.pvariance(sr) > 0 else None
        out["index_vol"] = statistics.stdev(mr) * math.sqrt(DAYS)
        if levered and levered.get("tax") is not None and levered.get("d_e_now") is not None:
            bu = beta / (1 + (1 - levered["tax"]) * levered["d_e_now"])
            target = levered.get("d_e_target")
            out["beta_unlevered"] = bu
            out["beta_relevered"] = bu * (1 + (1 - levered["tax"]) * target) if target is not None else None
    return out


def _pairs(a, b):
    """Daily returns of `a` on days where both series have consecutive closes (else None)."""
    return [x / w - 1 if None not in (w, x, y, z) else None for w, x, y, z in zip(a, a[1:], b, b[1:])]


def _aligned(holdings):
    """Common dates across the holdings' series and each one's daily returns on them."""
    common = set(holdings[0]["series"]["dates"])
    for h in holdings[1:]:
        common &= set(h["series"]["dates"])
    dates = sorted(common)
    rets = []
    for h in holdings:
        px = dict(zip(h["series"]["dates"], h["series"]["close"]))
        rets.append(returns([px[d] for d in dates]))
    return dates, rets


def _cholesky(m):
    n = len(m)
    L = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            s = sum(L[i][k] * L[j][k] for k in range(j))
            if i == j:
                v = m[i][i] - s
                if v <= 1e-18:
                    return None
                L[i][j] = math.sqrt(v)
            else:
                L[i][j] = (m[i][j] - s) / L[j][j]
    return L


def portfolio(holdings, value):
    """holdings: [{name, weight, series}] (weights sum to 1); value: the portfolio's value in Rs. One-day VaR and
    expected shortfall (historical, parametric, Monte Carlo) in % and Rs, correlations, risk contributions and the
    worst 1-, 5- and 20-day windows."""
    holdings = [h for h in holdings if h.get("series") and len(h["series"]["close"]) > 21 and h["weight"] > 0]
    if not holdings:
        return {"error": "Upload daily prices for at least one holding."}
    dates, rets = _aligned(holdings)
    n = len(rets[0]) if rets else 0
    if n < 20:
        return {"error": "The holdings' price histories overlap on fewer than 21 days."}
    w = [h["weight"] for h in holdings]
    tot = sum(w)
    w = [x / tot for x in w]
    port = [sum(w[i] * rets[i][t] for i in range(len(w))) for t in range(n)]
    k = len(w)
    cov = [[statistics.covariance(rets[i], rets[j]) if i != j else statistics.variance(rets[i]) for j in range(k)] for i in range(k)]
    var_p = sum(w[i] * w[j] * cov[i][j] for i in range(k) for j in range(k))
    sd_p, mu_p = math.sqrt(max(var_p, 0.0)), statistics.fmean(port)
    contrib = [w[i] * sum(cov[i][j] * w[j] for j in range(k)) / var_p if var_p > 0 else None for i in range(k)]
    corr = [[cov[i][j] / math.sqrt(cov[i][i] * cov[j][j]) if cov[i][i] > 0 and cov[j][j] > 0 else None for j in range(k)] for i in range(k)]
    L = _cholesky(cov)
    rng = random.Random(SEED)
    means = [statistics.fmean(r) for r in rets]
    sims = []
    if L:
        for _ in range(MC_PATHS):
            z = [rng.gauss(0, 1) for _ in range(k)]
            draw = [means[i] + sum(L[i][j] * z[j] for j in range(i + 1)) for i in range(k)]
            sims.append(sum(w[i] * draw[i] for i in range(k)))
    out = {"error": None, "days": n + 1, "from": dates[0], "to": dates[-1], "names": [h["name"] for h in holdings], "weights": w,
           "vol": sd_p * math.sqrt(DAYS), "correlation": corr, "contribution": contrib, "value": value}
    for lvl in (0.95, 0.99):
        tag = int(lvl * 100)
        hv, he = var_es(port, lvl)
        mv, me = var_es(sims, lvl) if sims else (None, None)
        pv = Z[lvl] * sd_p - mu_p
        for name, v in (("historical", hv), ("parametric", pv), ("monte_carlo", mv)):
            out[f"var{tag}_{name}"] = v
            out[f"var{tag}_{name}_rs"] = v * value if v is not None and value else None
        out[f"es{tag}_historical"], out[f"es{tag}_monte_carlo"] = he, me
    stress = []
    for days in (1, 5, 20):
        if n >= days:
            # compounded portfolio return over each window of `days` consecutive returns
            worst, at = None, None
            for t in range(n - days + 1):
                g = 1.0
                for x in port[t:t + days]:
                    g *= 1 + x
                if worst is None or g - 1 < worst:
                    worst, at = g - 1, t
            stress.append({"days": days, "return": worst, "from": dates[at], "to": dates[at + days], "rs": worst * value if value else None})
    out["stress"] = stress
    return out


def wacc_beta(beta, tax, d_e_now, d_e_target):
    """Hamada: the observed (levered) beta unlevered at today's debt/equity and relevered at a target."""
    bu = beta / (1 + (1 - tax) * d_e_now)
    return {"unlevered": bu, "relevered": bu * (1 + (1 - tax) * d_e_target)}
