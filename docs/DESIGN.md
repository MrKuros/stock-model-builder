# Analyst workstation design

## Audience and purpose

An equity analyst or investment professional covering Indian listed companies.
The interface should help them answer four questions: what the market implies,
what the model values, which assumptions drive the gap, and what evidence needs
review. Figures use Rs crore unless a per-share or percentage unit is stated.

## Direction

An institutional research workspace, with white analytical surfaces on a slate
canvas. Navigation is quiet; valuation and evidence carry the visual emphasis.
The signature element is the shared CMP-relative valuation scale: the same
market marker and bear/base/bull range connect Coverage, Summary and Valuation.
It encodes a comparison, rather than serving as decoration.

The previous broad grey background and large serif answer paragraphs made the
app read like a report assembled from cards. The revised design separates the
navigation, current company context, analytical tables and written conclusions.
Colour keeps its provenance meaning without painting entire screens.

## Tokens

| Role | Light palette |
| --- | --- |
| Canvas | `#f3f6fa` |
| Analytical surface | `#ffffff` |
| Reported text | `#172437` |
| Secondary text | `#44556e` |
| Model values and selected controls | `#2456b8` |
| Market values | `#875300` |

Risk and completion statuses retain explicit words as well as red/green marks.
Dark mode uses a blue-slate canvas (`#0e1726`) and separately checked colour pairs.
The complete tokens live in `web/src/styles.css`; all text-token combinations
are checked for at least 4.5:1 contrast by the existing test suite.

IBM Plex Sans is the interface and research-text face; Archivo is reserved for
page titles and identity; IBM Plex Mono presents tabular numeric data. System
fallbacks preserve usability when remote fonts cannot load.

## Information architecture

```text
Coverage: review workload → company valuation monitor → watchlist
Company: persistent context and controls → current analytical page
Summary: conclusion → CMP / scenario values → analysis and financials → review
Forecast: key drivers → secondary drivers → projected statements
Evidence: documents and citations → proposed changes → explicit decisions
Results: review queue → guidance vs actuals → forecast accuracy → versions
```

Keep professional terminology: CMP, FV, WACC, FCFF, NIM, Ke and implied RoE.
Definitions are available on keyboard focus or hover. Banks and NBFCs retain
their separate residual-income valuation terminology.

## Interaction and layout rules

- The company bar keeps scenario, horizon, results refresh and Excel export in
  consistent positions across analytical pages.
- Actuals remain neutral; projections are blue; manual overrides retain their
  existing input highlighting; proposed AI values remain distinguishable.
- Summary makes the scenario range visible as figures before supporting detail.
- Tables align numeric columns and expose units and fiscal periods. Wide data
  tables scroll within their region; the entire page must not scroll sideways.
- The review queue links to decisions; acknowledgement does not delete history.
- Mobile uses the existing top bar, bottom navigation and controls sheet.
  Content stacks rather than shrinking financial figures to unreadable sizes.
- Keyboard focus remains visible. Motion respects reduced-motion preferences.
  Printed pages omit navigation and controls.

## Validation and boundaries

Check Coverage, Summary, Valuation, Forecast, Financials and Statements at
1440, 1024 and 390 pixels, plus light/dark themes. Preserve the upload → edit →
autosave → reload → live-formula Excel flow and cited lender/guidance workflows.
The automated browser suite uses a disposable model library and can capture
screenshots with `BROWSER_ARTIFACTS=/tmp/stock-design-review`.

Visual polish does not change financial calculations, imply an investment
recommendation, or make stale prices current. Data freshness, source attribution,
model review status and unavailable valuations remain visible. AI features
require the user's configured `LLM_CMD`.
