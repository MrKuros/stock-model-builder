# Analyst workstation design

## Audience and purpose

The app is for a stock analyst or investment professional who follows companies
listed in India. The screens should help them answer four questions:

1. What value does the market price suggest?
2. What value does our model give?
3. Which assumptions cause the gap between the two?
4. Which evidence still needs to be checked?

Figures are in Rs crore unless a screen says the number is per share or a
percentage. (One crore is 10 million rupees.)

## Direction

The look is a professional research workspace. White work areas sit on a
light blue-grey (slate) background. The navigation stays quiet so that the
valuation and the evidence stand out.

The key visual element is one shared price-and-value scale. It is measured
against the CMP (current market price, the price the stock trades at now). The
same market marker and the same bear/base/bull range (the bad, expected and good
cases) appear on Coverage, Summary and Valuation. The scale shows a comparison.
It is not there for decoration.

The old design had a wide grey background and large serif paragraphs for the
answers. It looked like a report put together from cards. The new design keeps
four things apart: the navigation, the current company, the data tables and the
written conclusions. Colour still tells you where a number came from, but it no
longer fills whole screens.

## Tokens

Tokens are the named colour values the whole app uses, so every screen shares
the same palette.

| Role | Light palette |
| --- | --- |
| Canvas | `#f3f6fa` |
| Analytical surface | `#ffffff` |
| Reported text | `#172437` |
| Secondary text | `#44556e` |
| Model values and selected controls | `#2456b8` |
| Market values | `#875300` |

Risk and completion states always use words as well as red or green marks.
Dark mode uses a blue-slate background (`#0e1726`) and its own colour pairs,
which are checked separately. The full set of tokens is in `web/src/styles.css`.
The existing tests check that every pair of text and background colours has a
contrast of at least 4.5:1, so the text stays easy to read.

IBM Plex Sans is the font for the interface and research text. Archivo is used
only for page titles and the app's name. IBM Plex Mono shows numbers in tables
so the digits line up. If the web fonts cannot load, the system fonts take over
and the app still works.

## Information architecture

This is how the pages are organised and what each one shows, in order.

```text
Coverage: review workload → company valuation monitor → watchlist
Company: persistent context and controls → current analytical page
Summary: conclusion → CMP / scenario values → analysis and financials → review
Forecast: key drivers → secondary drivers → projected statements
Evidence: documents and citations → proposed changes → explicit decisions
Results: review queue → guidance vs actuals → forecast accuracy → versions
```

Keep the professional terms on screen. Analysts expect them:

- CMP: current market price.
- FV: fair value, the value per share our model gives.
- WACC: weighted average cost of capital, the blended return that lenders and
  shareholders expect. The model uses it to discount future cash.
- FCFF: free cash flow to the firm, the cash left after running costs and
  investment, before paying lenders or shareholders.
- NIM: net interest margin, what a lender earns on loans minus what it pays on
  deposits and borrowings, as a share of its assets.
- Ke: cost of equity, the return shareholders expect.
- Implied RoE: the return on equity that today's price suggests.

The app shows a definition when the user hovers over a term or moves to it with
the keyboard. Banks and NBFCs (non-bank finance companies) keep their own
terms, because they are valued with a different method: residual income, which
is the profit earned above what shareholders expect.

## Interaction and layout rules

- The company bar keeps the scenario, time horizon, results refresh and Excel
  export in the same place on every analysis page.
- Reported figures (actuals) stay in plain colours. Forecast figures are blue.
  Numbers the user typed in by hand keep their existing input highlight.
  Values proposed by AI still look different from all of these.
- Summary shows the range of scenario values as numbers before any detail.
- Tables line up number columns and show units and financial years. Wide tables
  scroll sideways inside their own box. The whole page must never scroll
  sideways.
- The review queue links to the decisions. Marking an item as seen does not
  delete its history.
- On phones, the app keeps its top bar, bottom navigation and controls panel.
  Content stacks in a column. Financial figures do not shrink until they are too
  small to read.
- The keyboard focus outline is always visible. Animations follow the user's
  setting to reduce motion. Printed pages leave out navigation and controls.

## Validation and boundaries

Check Coverage, Summary, Valuation, Forecast, Financials and Statements at
screen widths of 1440, 1024 and 390 pixels, in both the light and dark themes.
Keep these flows working: upload → edit → autosave → reload → Excel with live
formulas. Also keep the lender and guidance workflows working, with their
sources cited.

The automated browser tests use a throwaway model library. They can save
screenshots with `BROWSER_ARTIFACTS=/tmp/stock-design-review`.

Design changes must not change any financial calculation. They must not suggest
a buy or sell recommendation, or make an old price look current. These must stay
visible: how fresh the data is, where it came from, whether the model has been
reviewed, and when a valuation is not available. AI features only work when
the user has set the `LLM_CMD` setting (the command the app runs to reach an AI
model).
