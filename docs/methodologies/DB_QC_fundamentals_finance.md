Deutsche Bank
Research
Global Quantitative Strategy Date
1 8 May 2023
Quantcraft
Fundamental Factors in Financials
Clayton Gillespie, CFA
This is the forty-fifth edition of our Quantcraft series. This periodical outlines new
Quantitative Strategist
trading and analytical models across different asset classes.
+44-20-754-19255
In this report, we investigate equity fundamental Value and Quality alphas in
financial firms. We adjust for differences in accounting, regulation and capital
structure and demonstrate the ability of our new alphas and strategies to provide
a new source of factor premia and augment our existing Value and Quality
strategies, which do not include financials.
In summary:
Research Team
Vivek Anand
n We document the issues with neglecting the differences between Clayton Gillespie
financials and other sectors and suggest separating out banks according to
Caio Natividade
regulatory capital rather than GICS classification. Gianpaolo Tomasi
Ganchi Zhang
n We improve on traditional alphas using insights from fundamental analysis
Blaz Zlicar
and corporate finance. We apply this financials specifically by making
adjustments such as smoothing earnings, capturing changes in regulatory
capital and incorporating buybacks and share issuances.
n We show the additional signal content of these alphas and use them to
generate strategies which provide attractive sources of risk-adjusted
returns that are robust to a range of regimes, including during Q1 2023.
n We note how these strategies can be combined with existing Value and
Quality equity factor strategies to improve their capacity, diversification
and performance. We also demonstrate their ability to generate strong
multifactor performance both within financials themselves and when
complementing multifactor strategies in other sectors.
Deutsche Bank AG
IMPORTANT RESEARCH DISCLOSURES AND ANALYST CERTIFICATIONS ARE LOCATED IN APPENDIX 1. MCI (P)
097/10/2022. UNTIL 19th MARCH 2021 INCOMPLETE DISCLOSURE INFORMATION MAY HAVE BEEN DISPLAYED, PLEASE
SEE APPENDIX 1 FOR FURTHER DETAILS.
TMG
70:34:90
3202/50/81
:no
detubirtsiD
Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
7T2se3r0Ot6kwoPa

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Financial Fundamentals
Introduction
In this edition of Quantcraft we focus on fundamental factor investing in financials.
Often overlooked, but now intensely topical, capturing the alternative risk premia
of Value and Quality in the financials universe requires adapting to different
accounting, business models and regulation, along with different types of risk.
We include real estate in our universe and divide firms into two categories along
business model lines: banks and non-bank Financials. We do this by screening on
the presence of Core Equity Tier 1 capital and believe such an approach does a
better job of grouping business models than a GICS level 2 implementation. We also
believe it balances the number of firms required to smooth idiosyncratic risk with
the sector-specificity required to functionally hedge out the specific risk associated
with the most inter-dependent of sectors, banks.
Our focus in this report is primarily on the exploration of new alphas based on
fundamental analysis and economic theory, rather than portfolio construction.
However, we show the extent to which each of our alphas are better able to identify
outperforming portfolios of firms than their traditional counterparts and combine
our 4 alphas for banks and 4 for non-bank financials to construct Long Short Value
and Quality strategies.
In Quality, bank alphas focus on measuring credit risk as defined by provisions,
reserves, Non-Performing Loans (“NPLs”) and Risk-Weight Asset (“RWA”) density,
while non-bank alphas focus on a combination of return on capital and payout ratio
metrics, augmented with net share issuances. In Value, we again augment the
traditional dividend yield with buybacks and share issuances and combine that
with proxies of free cash flow yield, an implied growth measure and a smoothed
earnings yield.
We observe 20-year in-sample Sharpe Ratios of around 0.6 for Financials Value and
0.75 for Financials Quality, after costs. We show that each strategy exhibits a
positive correlation to its non-financials equivalent, suggesting it is picking up the
same underlying market dynamics, but also exhibits enough differentiation for a
firm-count-weighted combination to improve the combined backtested Sharpe
Ratios by more than 1.1x. Furthermore, an inverse-volatility weighted combination
of Financials Value and Financials Quality generates a SR of above 0.9 and a low
maximum drawdown, providing regime-agnostic returns from a new source that
would rival the best strategies in our equity factor suite if performance is preserved
out of sample.
Our study is organized into 5 sections. Section 1 begins by explaining the common
reasons for excluding financials and the way we approach those reason in this
report. In sections 2 and 3 we discuss our financials alphas in Value and Quality,
respectively. Section 4 analyzes these alphas and the results of the strategies they
build, including across regimes and through recent market events. Finally, section
5 concludes.
Page 2 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
1. Explaining Exclusion
1.1 Regulation and Profitability
Focusing initially on banks, there are several issues which make them difficult to
include in factor strategies. These fall into 3 buckets: differences in regulation,
differences in accounting and differences in capital structure (Damodaran, 2012).
These derive from the function of a bank. Unlike all other firms, financial firms do not
raise capital to invest in the production and sale of a product. Instead, capital itself
is the product. Financial firms are in the business of offering agents a place to store
capital, usually by offering interest, and then taking and managing risk by investing
in individuals, assets and firms.
This dynamic gives rise to four key concepts: provisions, reserves, regulatory
capital and risk-weighting, all of which we use in the construction of our factors.
They each follow from the life cycle of a loan, which is illustrated in Figure 1.
Consider a bank that has raised $100 of funding, perhaps in the form of deposits,
and combines this with $10 of shareholder equity. It wants to loan this money out
to allow an ice-cream vendor to invest in a new ice-cream van, but the regulator
forces the bank to hold some capital against the loan to limit risk.
The international banking regulation Basel III sets out what constitutes Core Equity
Tier 1 capital, or “CET1”1 , and defines a methodology of measuring the riskiness
of assets to calculate a firm’s total Risk Weighted Assets, or “RWA”2. Basel III then
requires that Banks’ CET1 to amount to at least 9.5% of its RWAs. In our example,
if we assume the ice-cream van is awarded a risk-weighting ratio of 1, then the bank
can loan out $100 of its capital and hold the other $10.
Figure 1: Lifecycle of a loan
Source : Deustche Bank Research
1 CET1 is primarily common stock and retained earnings, though can include instruments such as the
now infamous AT1 (Additional Tier 1) bonds.
2 U.S. government debt is weighted at 0%, while residential mortgages are weighted from 35% to 200%.
Deutsche Bank AG Page 3

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
A cold summer ensues, however, and the ice-cream vendor finds themself unable
to sell enough ice-cream to ever pay back more than $95 of the loan. When the Bank
becomes aware of this, it will recognise this bad debt by booking a provision of $5.
This $5 then goes into the bank’s “reserve” and is accounted for on its balance sheet
as a contra-asset (an asset with a negative value), reducing its equity. The entire
$100 loan is then classified as a Non-Performing Loan, or “NPL”.
Even though it might be years before the bank finally gives up recovering the full
loan, this provision is taken as a contemporaneous expense in the bank’s income
statement, reducing its Net Income in that accounting period. In effect, the bank is
taking some of its revenue (in this case interest income) and storing it away, to
enable it to pay its expenses when the income from the loan dries up in the future.
When the ice-cream vendor finally defaults on the loan, the bank performs a charge-
off – reducing its reserve and increasing its assets. While the provision is a
subjective estimate of the likely default, the charge-off is an objective measure of
what was lost. If the provision is the same as the charge-off, the income statement
is not impacted, but any final surprise recoveries or extra losses will flow through
the income statement as an income or expense respectively.
In general, therefore, the more pessimistic a bank is about the ability of its creditors
to repay, the higher its provisions and reserves will be. The existence and impact of
these regulatory definitions and constraints, along with the different time scales
they operate on, is a key reason why traditional fundamental alphas cannot be used
as easily and effectively in banks. For even if a price to earnings metric can still be
calculated, for example, it is impossible to be confident that the same risk is being
captured when provisions are included.
Perhaps the largest way in which this impacts fundamental metrics relates to
profitability. For a normal firm, a high margin is usually a sign either of significant
pricing power, such as through product differentiation, or lower production cost,
perhaps through economies of scale. However, product differentiation is not the
same when it comes to banks, because the price of the house you want to buy does
not depend on who gives you a mortgage. Instead, a bank’s profitability is a function
of its net interest margin, or “NIM”, which is the difference between the interest rate
it pays on its deposits and the interest rate it receives on its loan portfolio.
A bank’s NIM is not primarily a function of the skill with which it prices loans, but
the extent to which is it is willing to loan to riskier customers (Admati 2011,
Mohanaram 2017). For example, mortgages tend to be approved on a threshold
basis (credit score greater than a certain number, loan-to-value ratio lower than a
certain percent), rather than optimized for the bank’s specific counterparty. As a
result, for a bank to make a return on its assets of 6%, it needs to make 6% more on
each dollar it loans out that the interest it pays acquiring that dollar. Put simply,
because it is making riskier loans, a payday lender will appear very profitable, but
that does not generally make it the first recommendation for a long-term ‘quality’
investment and is likely to hide an undigestible degree of cyclicality.
Page 4 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
1.2 Accounting Differences
Furthermore, the accounting structure in which a bank operates is very different to
non-financial firms. Not only are the key definitions of equity and assets heavily
impacted by regulation, but bank accounting builds in ways of smoothing earnings,
such as the previous example of provisions, and more often marks its assets and
liabilities to market. This is not only the case because a large portion of bank assets
are financial instruments that are exchange traded, but also because the risk of
banking collapse is so dependent on faith in the bank’s capital position. As a result,
regulators, customers, clients and shareholders have come to require frequent
informational updates.
Marking to market may be helpful on an individual firm level, but the difference in
accounting practice creates comparability issues firstly between banks and non-
financials, but also between banks. One good example of this is the current debate
about the extent to which some banks are responding to rising rates by re-labelling
Available-For-Sale securities, which are marked to market, as Held-To-Maturity
securities, which are not3.
Furthermore, any grey area in what is marked to market creates serious opacity in
risk assessments, both on an absolute and relative basis. In a debate that echoes
discussions of “volatility laundering” in unlisted equity, Mohanram (2017)
documents several studies which highlight the extent to which banks overstated
their assets and delayed recording losses during the global financial crisis.
Comparing one bank’s price to book to another’s, therefore, may more precisely
reflect the bank’s ability to delay losses than the risk of its cash flows.
To give an example, creating a financials sector-relative price to book strategy in
financials means comparing the price to book of a firm like HSBC, which marks-to-
market a significant amount of its balance sheet, to another financial firm like
London Stock Exchange Group, which does not mark to market any of its balance
sheet4. Additionally, in estimating its provisions, HSBC will make a forecast of the
business cycle, while LSEG will not, meaning that we would expect HSBC’s
earnings to take a hit as we start to foresee a recession, but LSEG’s to remain strong
until the recession begins.
In addition to doing things non-financials don’t do, such as marking to market
issues, a bank doesn’t do things than non-financials do. Alphas in non-financials
often rely on things like accruals, working capital management and research and
development, which don’t translate to banks in ways that would convey similar
information about the management of the firm.
3 For further discussion of this, see DB US Financials Equity Research from O'Conner (2022a) and (2022b)
4 While technically impairments to assets like goodwill could be classified as marking-to-market, this is
an inappropriate comparison as goodwill is never re-valued upwards.
Deutsche Bank AG Page 5

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
1.3 Capital Structure
Thirdly, traditional factor metrics have struggled with the capital structure of
financial firms. The largest difference is the way that financial firms think about
debt. A non-financial firm raises a mix of debt and equity to fund its investments and
is able to easily switch between them according to their relative costs and its
desired leverage ratio. However, debt for a Bank is not its capital, but really its
product, or raw material, which it aims to loan out or invest and earn a return on. This
makes switching between debt and equity impossible for a bank, as has been
highlighted by recent high-profile bankruptcies in crypto, and investors and
regulators therefore define a bank’s enterprise value as only its equity value.
While this structure has the benefit of enabling shareholders to measure the firm’s
debt accurately and easily, it creates issues when we think about equity valuation.
Because debt is such a large part of the enterprise, small changes in asset valuation
can have outsized impacts on the equity value. One way to conceptualize this is to
compare buying a share in a Bank to buying a call option on the value of the assets
at the strike price of the debt value (Adams and Rudolf, 2011).
More practically, valuing a bank using a discounted free cash flow model poses
challenges around cash flow definitions. For example, the definition of operating
income does not traditionally treat interest expense as operating, which seems
misleading, and capex, which if defined only as the purchase of depreciating assets
fails to capture the capital needed to grow the business.
Closer to home, taking the six metrics used in our 2nd generation 2017 Value
strategy, “RF2 Value”, we can immediately rule out the used definitions of
operating income to Enterprise Value (EV), EBITDA to EV, Free Cash Flow to EV and
Operating Free Cash Flow to EV as inappropriate for banks. This leaves only price
to book, which is clouded by the dynamics above, and dividend yield, which is
insufficient to build a whole strategy on.
1.4 Explaining the Exclusion of Other Financials
Moreover, the financial sector is significantly more than just Banks. In the current
MSCI World universe (filtered by liquidity), there are 234 financial firms, of which
only about 65 are labelled banks by GICS. 44 are labelled Capital Markets, 57 are
Insurance, 56 are REITs or Real Estate Developers and the remaining 7 are generally
referred to as Diversified Financials, which includes asset managers, exchanges
and other miscellaneous financial firms.
For many of them, debt will function like a product, but for some debt will function
like traditional capital. Some of them, such as insurance, will have their own extra
accounting regulations and idiosyncrasies, and others will have regulations
defining their operations, such as requirements on REITS regarding what
proportion of their asset base has to be certain kinds of real estate. Unlike in other
sectors, where investors can rank within GICS level 1 and expect to neutralize sector
risk, a fundamental financials factor strategy therefore needs to pay more attention
to business models to avoid ranking firms on inappropriate metrics.
Page 6 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
1.5 How others have dealt with these issues
Many fundamental strategies simply side-step these issues by ignoring financials
altogether. For example, Dirkx and Peter (2018, p4) highlight three studies5 which
“have excluded financials from the investment universe, reasoning that the market
values financial companies differently and different accounting rules apply.”
Other academics and practitioners, such by Fama and French (2015) and AQR
(2019), have included financials, but ignored the extent to which the same variables
have different interpretations in financials. As above, we believe this approach falls
foul of comparing firms with different accounting practices, such a sector-wide
cross-sectional ranking of many value metrics either compares different
accounting practices, different business models or different sensitivities to
business cycle timing.
1.6 Our recommendation
In this report, we express the view that the financial sector is too broad to be
appropriately sector-neutralized at the entire GICS 1 level. The extent to which
moves in the consumer sector can be neutralized by being long a value consumer
firm and short a growth consumer firm is far greater than the extent to which a Bank
could hedge or be hedged by an insurance or real estate firm.
However, we also view the next alternative, GICS level 2 neutralization, as too far
towards the other extreme because it risks neutralizing within buckets that are too
small to effectively eliminate idiosyncratic risk. For example, there are currently
only 4 insurance firms in APAC in our universe and at that point the investor either
must risk materially exposing the strategy to the specific risk of their favourite and
least favourite APAC insurer or step back from investing in the APAC insurance.
Instead, we attempt to walk a middle ground and recommend a balanced approach
that splits financials and into two independent subsectors using a metric-driven
approach. The financials Splitting financials into two leaves each half with roughly
125 firms, akin in count to the average GICS sector, while taking a data-driven
approach can even lead to groupings of more similar business models than GICS
classifications, especially in the case of the catch-all “diversified financials”.
To do this, we split firms into the categories “Banks” and “Non-Banks” according
to whether or not they have any CET1 capital. Our results are robust to different
metrics such as RWA or measures of credit risk, but we view a non-zero CET1 value
as both reliably available (where it should be) and uninformative about the risk of the
firm itself, as desired. In this way, we classify 25% of capital markets as banks and
31% of consumer finance, as below. Overall, this classified 35% of Financials and
Real Estate as banks and 65% as non-banks, which ultimately results in long and
short quintiles of around 20 each in banks and 35 each in non-banks.
This is shown in Figure 2 below, where we show the proportion of each GICS 2 level
in financials and real estate that is being classified a banks or a non-bank6. Because
the count changes through time, we have treated each stock and date combination
as independent observation.
5 Ziegler et al. (2007), Hanauer et al. (2011), and Artmann et al. (2012)
6 For interpretability, we group Real Estate into one group
Deutsche Bank AG Page 7

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Figure 2: Bank and Non-Bank Count by GICS Industry
400000
Banks Non-Banks
350000
300000
250000
200000
150000
100000
50000
0
Banks Insurance Real Estate Capital Markets Financial Services Consumer Finance
Source : Deustche Bank Research, Factset
Page 8 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
2. Value Alphas
The intuition behind our Value alphas goes back the fundamentals of valuation,
which state that the equity value of a firm is equivalent to the present value of its
future free cash flows to equity (FCFE), discounted at its cost of equity, r.
(1)
(cid:2998)
(cid:1832)(cid:1829)(cid:1832)(cid:1831)(cid:3047)
(cid:1831)(cid:1869)(cid:1873)(cid:1861)(cid:1872)(cid:1877)(cid:1848)(cid:1853)(cid:1864)(cid:1873)(cid:1857)(cid:3404)(cid:3533) (cid:3047)
(cid:3047)(cid:2880)(cid:2869) (cid:883)(cid:3397)(cid:1870)
The Gordon Growth model, published as early as 1956, shows that if we can assume
that FCFE grows at a constant rate, g, then equation (1) turns this into a growing
perpetuity, which can be valued using equation (2):
(2)
(cid:1832)(cid:1829)(cid:1832)(cid:1831)(cid:883)
(cid:1831)(cid:1869)(cid:1873)(cid:1861)(cid:1872)(cid:1877)(cid:1848)(cid:1853)(cid:1864)(cid:1873)(cid:1857)(cid:3404)
(cid:1870)(cid:3398)(cid:1859)
which nicely splits valuation into (i) the numerator, short term Free Cash Flow and
(ii) the denominator, its multiple. We attempt to capture both of these in our
definition of Value, which first analyses Free Cash Flow from three different angles,
and then captures the denominator by estimating an implied growth rate using a
CAPM-derived cost of capital.
2.1 Value Alphas in Banks
Earnings Alphas: 5y median PE and 5y median FCFE Yield
The most straightforward metrics is price to earnings, but in financials we
investigate tempering cyclicality with smoothing. We do this by calculating a
trailing 5-year median of net income, which we adjust by adding back unusual
expenses at a tax rate of 25%7. We then compare this figure to market cap to get
our smoothed PE multiple.
We then complement this with an attempt to recalculate a traditional FCFE yield for
a Bank. We follow Damodaran (2018)8 and change the focus from capex and
depreciation to reinvestment in regulatory capital:
(3)
(cid:1832)(cid:1829)(cid:1832)(cid:1831)(cid:3404)(cid:1840)(cid:1857)(cid:1872)(cid:1835)(cid:1866)(cid:1855)(cid:1867)(cid:1865)(cid:1857)(cid:3398)(cid:1844)(cid:1857)(cid:1861)(cid:1866)(cid:1874)(cid:1857)(cid:1871)(cid:1872)(cid:1865)(cid:1857)(cid:1866)(cid:1872)(cid:1861)(cid:1866)(cid:1844)(cid:1857)(cid:1859)(cid:1873)(cid:1864)(cid:1853)(cid:1872)(cid:1867)(cid:1870)(cid:1877)(cid:1829)(cid:1853)(cid:1868)(cid:1861)(cid:1872)(cid:1853)(cid:1864)
The intuition behind this equation is that regulatory capital is what a Bank needs to
set aside in order to issue a loan, which is analogous to saying it is the capital that
the Bank needs to generate or raise in order to grow. Since regulatory capital is non-
depreciating, the reinvestment can be easily measured as the total change from
year to year. Furthermore, because both net income and regulatory capital changes
7 Such that Adjusted Net Income = Net Income + 0.75 * Unusual Expenses
8 For a recent blog post applying this discussion to the current market, see also Musings on Markets:
Good (Bad) Banks and Good (Bad) Investments: At the right price..., published May 7th 2023.
Deutsche Bank AG Page 9

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
are cyclical and volatile, we also propose adjusting by smoothing the resulting FCFE
with a historic 5-year median before comparing to market cap.
(4)
(cid:1832)(cid:1829)(cid:1832)(cid:1831)
(cid:1832)(cid:1829)(cid:1832)(cid:1831)(cid:1851)(cid:1861)(cid:1857)(cid:1864)(cid:1856)(cid:3404)
(cid:1839)(cid:1853)(cid:1870)(cid:1863)(cid:1857)(cid:1872)(cid:1829)(cid:1853)(cid:1868)
Capital Return Alphas: Net Capital Return Yield and Implied Growth
Thirdly, we approach the equation from a different angle and proxy FCFE not as the
difference between net income and some measure of growth spend, but as the
capital returned to shareholders. In the very long run, free cash flow and capital
return are equivalent as all net income can only either be distributed to shareholders
or reinvested into the business. Measuring free cash flow with distribution,
however, avoids the challenges inherent with the accounting of net income in
financials and instead captures management’s signals of its own confidence in the
future cash generation of the business.
Moreover, capital return is a much more effective metric of a firm’s health in
financials because financials have fewer growth opportunities to invest in and
therefore more often prefer to deploy capital as dividends. Without as much
technological product or process differentiation, there is less room for the approach
of relentlessly pursuing growth and delaying dividends. For example, non-
financials strategies face the challenging fact that Alphabet reached a market cap
of $2trn without paying a dividend, but this is not a challenge in financials.
We go above and beyond dividend yield, however, by adding in buybacks and
subtracting share issuances to create a “Net Capital Return” yield.
(5)
(cid:1830)(cid:1861)(cid:1874)(cid:1861)(cid:1856)(cid:1857)(cid:1866)(cid:1856)(cid:1871)(cid:3397)(cid:1828)(cid:1873)(cid:1877)(cid:1854)(cid:1853)(cid:1855)(cid:1863)(cid:1871)(cid:3398)(cid:1845)(cid:1860)(cid:1853)(cid:1870)(cid:1857)(cid:1835)(cid:1871)(cid:1871)(cid:1873)(cid:1853)(cid:1866)(cid:1855)(cid:1857)
(cid:1840)(cid:1857)(cid:1872)(cid:1829)(cid:1853)(cid:1868)(cid:1861)(cid:1872)(cid:1853)(cid:1864)(cid:1844)(cid:1857)(cid:1872)(cid:1873)(cid:1870)(cid:1866)(cid:1851)(cid:1861)(cid:1857)(cid:1864)(cid:1856)(cid:3404)
(cid:1839)(cid:1853)(cid:1870)(cid:1863)(cid:1857)(cid:1872)(cid:1829)(cid:1853)(cid:1868)
This metric captures just not what management believes it can commit to in the
long term (dividends), but also what short term profits it cannot earn more than its
cost of equity on (buybacks) and the extent to which firms need to tap their
shareholders for extra capital (share issuance).
Augmenting with buybacks is not common practice in non-financial firms. For
example, our 2nd generation implementation of Value uses only dividend yield and
our 3rd generation implementation of Quality uses only dividends in its payout
alpha. As noted in AQR (2017), this preference exists because buybacks are often
used for refinancing, allowing firms to increase their leverage by issuing debt and
buying back shares or buying back shares in order to finance their M&A with stock.
From a corporate finance perspective, this makes sense, but this is a question of
optimal capital structure and reduces the investor’s ability to measure operating
performance with capital return. However, because financials are only equity
funded, they cannot issue debt to fund buybacks. As a result, apart from the
signaling and tax effects, every dividend, buyback and share issuance is an
equivalent exchange of capital between the firm and its shareholders. This allows
for much greater success when using capital return to measure operating
performance in financials.
While Banks will do buybacks to fund acquisitions, regulation means that M&A in
banking tends to be muted and consolidatory, often done at a heavy discount in a
Page 10 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
rescue situation. In a review of M&A in the sector, Mckinsey (2022) states that “For
most of the past 15 years, M&A activity in the US banking industry was minimal.
Many banks were wrestling with challenging integrations and 'shotgun'
combinations from the financial crisis era. There were also regulatory constraints
from Dodd-Frank.”
Such “shotgun”9combinations inevitably require less capital from the acquirer,
reducing the need for banks to do buybacks to fund them. Additionally, the
difference between a share deal and a cash deal to the acquirer’s shareholders
arises primarily when the firms are of equivalent size. This is the case because in a
share deal any synergies are shared between the buyers and sellers in proportion to
their market caps (Rappaport and Sirower, 1999). There is therefore little difference
to the acquirer between a cash and share deal in a in shotgun combination, which
means we are able to largely discount M&A as a meaningful driver of buybacks in
financials and therefore incorporate buybacks as a clear signal in our pay-out
measures for Value and Quality.
This rationale extends in our second capital return based metric, which calculated
the growth in net capital return implied by the current market cap. Here we generate
an estimate of the cost of equity to remove the extent to which a high FCFE multiple
is the result of risk concerns and therefore isolate how high expectations are around
future cash flow growth. Below10 , we substitute FCFE for NCR*(1+g) in equation
(2) and rearrange to solve for g:
(6)
(cid:1840)(cid:1829)(cid:1844)(cid:4666)(cid:883)(cid:3397)(cid:1859)(cid:4667)
(cid:1831)(cid:1869)(cid:1873)(cid:1861)(cid:1872)(cid:1877)Value(cid:3404)
(cid:1870) (cid:3398)(cid:1859)
(7)
(cid:1870)(cid:3398)(cid:1840)(cid:1829)(cid:1844)(cid:512)(cid:1831)(cid:1869)(cid:1873)(cid:1861)(cid:1872)(cid:1877)(cid:1848)(cid:1853)(cid:1864)(cid:1873)(cid:1857)
(cid:1859)(cid:3404)
(cid:883)(cid:3397)(cid:1840)(cid:1829)(cid:1844)(cid:512)(cid:1831)(cid:1869)(cid:1873)(cid:1861)(cid:1872)(cid:1877)(cid:1848)(cid:1853)(cid:1864)(cid:1873)(cid:1857)
Equation (7) states that implied growth is equal to the spread between the cost of
equity and the net capital return yield, divided by 1 + the net capital return yield.
Intuitively, we see lower yields imply a higher growth for the same cost of equity. We
generate the firm’s cost of equity using CAPM. We model the risk-free rate with the
US 2-year Treasury yield and use a fixed ERP of 5%, in line with Damodaran (2012)
and inherit the beta for each bank from our Low Beta strategy calculation11 . We
rank this variable in descending order, such that firms with low implied growth rates
are given high value scores and firms with high implied growth rates are given low
value scores12.
In Figure 3 and Figure 4 below, we show the cross-sectional rank correlation of our
9 A shotgun combination refers to a situation where the acquired bank is likely to otherwise fail, and the
merger must be rushed through before such an eventuality. The term is a reference to from the phrase
“shotgun marriage”.
10 For a textbook example of either augmenting the DDM with buybacks or rearranging to solve for implied
growth, see Damodaran, Valuation, 3rd Edition, chapter 13, available at https://pages.stern.nyu.edu/
~adamodar/pdfiles/val3ed/c13.pdf
11 This calculates beta using 5 years of 3-day returns and exponentially weights the volatility and
correlation of returns using 86 and 258 day half-lives respectively. It should be thought of as the beta
to an equal-weighted index of the stocks that pass our universe and liquidity filters.
12 We allow this (and all other) metrics to go negative, as we only utilize the rank downstream, and rank
a negative number as lower than zero (or higher if inverse ranking).
Deutsche Bank AG Page 11

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Value alphas in banks. Comparing our alphas to more traditional versions we
highlight that PE and its adjusted 5-year median only have a correlation of 44% and
that Net Capital Return yield only has a 32% correlation with traditional dividend
yield. We also note that change in CET1 is large enough to reduce the correlation
between our FCFE Yield construction and our adjusted 5-year median PE to 50%.
Figure 3: Correlations with Traditional Alphas Figure 4: Bank Value Alphas Correlations
| Alpha            | Traditional Alpha | Correlation | FCFE Yield (5ym) |            |       |
| ---------------- | ----------------- | ----------- | ---------------- | ---------- | ----- |
|                  |                   |             | PE (5ym)         | 50.1       |       |
| PE (5ym)         | PE                | 43.7        | NCR Yield        | 42.4 34.2  |       |
| FCFE Yield (5ym) | PE                | 27.0        | Implied Growth   | -39.7 34.9 | -88.9 |
NCR Yield Dividend Yield 31.8 FCFE Yield (5ym) PE (5ym) NCR Yield Implied Growth
| Implied Growth | Implied Dividend Growth | 35.5 |     |     |     |
| -------------- | ----------------------- | ---- | --- | --- | --- |
Source : Deustche Bank Research, Factset Source : Deustche Bank Research, Factset
2.2 Value Alphas in Non-Banks
Having calibrated our concept of Value for banks, we now move on to non-bank
financials. We remain cautious on price to book in non-banks, because the majority
either mark their balance sheet to market (Insurance) or fail to do so when managers
and investors know that their asset values have deviated markedly from cost (real
estate and private equity). Similarly to banks, we also face issues with capex.
Insurance operates like banking on a spread between assets and liabilities that are
financial, rather than physical, in nature. Real Estate and Private equity invest in new
assets, but they are often so lumpy and debt-funded that they are more effectively
thought of as a merger or acquisition with another firm than as capex on new
operating assets. Finally, in asset management, capex on computers and office
equipment can be misleading when revenues and profits are driven by the size and
mix of AUM.
We therefore retain three of the value alphas adopted in banks: 5-year median
earnings yield, net capital return yield and implied growth. We view the previous
arguments about the prevalence of dividends, usefulness of buybacks and narrow
growth distribution as directly transferable to non-banks. We note, for example,
that real estate investment trusts are legally bound to distribute at least 90% of their
net income to shareholders. We similarly attempt to proxy FCFE yield, but again
substitute capex. Without a clear definition of regulatory capital, however, we rely
on changes in total equity.
We show the cross-sectional rank correlations in Figure 5 and Figure 6 below. We
again highlight that PE and its adjusted 5-year median only have a correlation of
50% and that Net Capital Return yield only has a 29% correlation with traditional
dividend yield. Earnings and Capital Return alphas are slightly more correlated in
non-banks, but the levels are still around 40%.
Figure 5: Correlations to Traditional Alphas Figure 6: Non-Bank Value Alpha Correlations
| Alpha            | Traditional Alpha | Correlation | FCFE Yield (5ym) |             |       |
| ---------------- | ----------------- | ----------- | ---------------- | ----------- | ----- |
|                  |                   |             | PE (5ym)         | 43.1        |       |
| PE (5ym)         | PE                | 50.4        |                  |             |       |
|                  |                   |             | NCR Yield        | 41.7 40.8   |       |
| FCFE Yield (5ym) | PE                | 12.7        | Implied Growth   | -36.8 -33.4 | -87.1 |
NCR Yield Dividend Yield 28.9 FCFE Yield (5ym) PE (5ym) NCR Yield Implied Growth
| Implied Growth | Implied Dividend Growth | 30.7 |     |     |     |
| -------------- | ----------------------- | ---- | --- | --- | --- |
Source : Deustche Bank Research, Factset Source : Deustche Bank Research, Factset
| Page 12 |     |     |     |     | Deutsche Bank AG |
| ------- | --- | --- | --- | --- | ---------------- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
3. Quality Alphas
Quality as a factor is a broad concept, with discussion ranging from volatility,
leverage and profitability to a more holistic concept of stability and sustainability.
In financials, its best construction varies according to business model, with
traditional measures of profitability requiring a few tweaks in non-banks and a
completely new approach in banks.
3.1 Quality Alphas in Banks
As above, the discussion around Quality in banks differs markedly from the
conversation about Quality in other sectors. We would traditionally start by defining
Quality in terms of a measure of return on capital, or profitability. However,
profitability in financials is inevitably correlated with the risk exposure of the firm’s
assets and choosing the right measure of capital to compare returns to requires
careful navigation of the accounting differences. Similarly, low leverage is
misleading as leverage is often controlled by local regulators or explained by the
differences in business models.
We therefore view Quality in banks as a discussion that should focus primarily on
measures of credit risk. In doing so, we attempt to systematically find banks which
have made safe loans, haven’t had to classify them as ‘non-performing’ and have
not needed to put aside huge amounts of reserves against such loans. In doing so,
we hope to capture firms that we not only expect to be placed better in market
downturns, but also expect to benefit through cycle from good cultures of risk
management and high market share in attractive end markets.
Credit Risk Alphas: Provisions, Reserves, NPLs and RWA Density
Our first three measures of credit risk rely on loan assessments, using provisions,
non-performing loans and reserves, all scaled by total loans. These are all linked,
because when a bank expects a default, it will take a provision in that year and mark
the entire loan as non-performing, resulting in higher provisions and higher non-
performing loans. This will also increase reserves, which is the sum of previous
provisions minus charge-offs from realized defaults.
We are concerned to some extent by the degree of discretion in provisions, NPLs
and reserves, which leaves them open to accusations of management
manipulation (Anandarajan et al, 2006) and is usually not in keeping with
fundamental definitions of Quality. One alternative would be to consider charge-off
based metrics, which is an objective measure of the amount lost by the bank on final
default, but we wish to defend the use of provisions for four key reasons.
Firstly, provisions are forward-looking and react, like share prices, to expectations
of future economic activity, while charge offs are backward-looking, occurring only
when the bank finally forecloses. This is particularly relevant outside the US where
without secondary markets for NPLs, slow bankruptcy proceedings can result in
extreme timelines for the final charge-off13.
13 See the 2019 publication from the Swedish central bank: ”Bad loans” and their effects on banks and
financial stability, by Fredriksson and Frykstrom, available at https://www.riksbank.se/globalassets/
media/rapporter/ekonomiska-kommentarer/engelska/2019/bad-loans-and-their-effects-on-banks-
and-financial-stability.pdf
Deutsche Bank AG Page 13

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Secondly, provisions impact net income (and CET1 through retained earnings),
while charge-offs do not, such that provisions are scrutinised by the sell-side and
investor community while very little attention is paid to charge-offs.
Thirdly, there is good international consistency regarding provisions and little
regarding the recognition of charge-offs. Basel and IFRS 9 ensure specific guidance
around provisions, the ECB (2017) explicitly states that “Entities are responsible for
defining their NPL write-off policy based on internal and external factors”.
Finally, we would argue that banks have an incentive to maintain losses as NPLs,
rather than take the charge-off. Indeed, in the same report the ECB explicitly warns
against a bank delaying charge-offs to create an appearance of better asset
quality14. This dynamic increases the effectiveness of our reserve and NPL ratios,
because a large reserve and NPL ratio becomes not only a signal that a bank has had
to make a significant amount of provisions in the past, but can also capture firms
which have delayed charge-offs to artificially inflate asset quality metrics.
In keeping with the literature and our previous research, we rank provisions and
non-performing loans in descending order, such that higher provisions signal
higher credit risk and lower Quality. However, we differ in our assessment of
reserves to total loans, which we also rank in descending order, arguing that a bank
with lower reserves has less reserves because it has had less need to make reserves
rather than because it is underprepared for inevitable future defaults.
Finally, we complement these credit metrics with the risk-tolerance of the bank as
measured by its RWA density, the ratio of risk-weighted assets to total assets. We
again rank in descending order such that a higher RWA density signifies higher risk.
Taking our ice-cream vendor loan from page 4, provisions to Loans would be 5%,
NPLs to total loans would be 100%, reserves to total loans would be 5% and RWA
density would be 1.0.
In general the credit risk metrics are not highly correlated with each other, with the
correlation between provisions and NPLs only 45% and -7% between NPLs and
RWA density. Provisions and charge-offs are also only 64% correlated, suggesting
significant lag in the realization of expected loss.
Figure 7: Bank Quality Alphas Correlations
Provisions to Loans 63.6
RWA Density 29.7 23.2
NPL to Loans 66.0 45.1 -7.4
Charge-off Coverage Ratio -32.9 -38.9 -0.9 -38.1
Charge-offs to Loans 47.0 64.0 25.1 29.6 -39.5
Reserves to Provisions to RWA Density NPL to Loans Charge-off
Loans Loans Coverage Ratio
Source :Deustche Bank Research, Factset
14 The ECB states that “Banks should ensure that measures are undertaken internally to avoid any
arbitrage of provision coverage calculation due to NPL write-off activities. In particular, write offs
should take place when justified by the uncollectability of the exposure in accordance with the internal
write-off policy, as opposed to exposures being written off only for the purpose of reaching a given level
of gross NPLs or maintaining a given level of coverage ratio.” . A write off is similar to a charge-off and
coverage ratio is defined as (pretax income + provisions)/net charge-offs), such that lower charge-offs
means a higher coverage ratio. In this scenario, the less defaults you have the more it looks like you have
set aside compared to the defaults you have.
Page 14 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
3.2 Quality in Non-Banks
Outside of Banks, we do not have the same struggles with profitability and risk and
feel more comfortable with more traditional definitions of Quality. We look for high
and stable levels of return on capital as a sign of a strong business model, pricing
power and defensive characteristics.
Return on Capital Alphas: RoA (5ym) and RoA (5yr)
We prefer measuring return on capital using assets rather than equity for two
reasons. Firstly, because equity is impacted by debt, which is hard to compare
across non-banks, and secondly because equity is impacted by capital return
decisions, such as dividends and buybacks, which we view as financing decisions
rather than operating decisions. We add back after-tax unusual expenses in our
adjusted definition of net income and finally construct a 5-year median of the ratio.
(8)
(cid:1840)(cid:1857)(cid:1872)(cid:1861)(cid:1866)(cid:1855)(cid:1867)(cid:1865)(cid:1857)(cid:1872)(cid:3397)(cid:882)(cid:484)(cid:889)(cid:887)(cid:1499) (cid:1847)(cid:1866)(cid:1873)(cid:1871)(cid:1873)(cid:1853)(cid:1864)(cid:1831)(cid:1876)(cid:1868)(cid:1857)(cid:1866)(cid:1871)(cid:1857)(cid:1871)(cid:1872)
(cid:1844)(cid:1867)(cid:1827)(cid:887)(cid:1877)(cid:1857)(cid:1853)(cid:1870)(cid:1839)(cid:1857)(cid:1856)(cid:1861)(cid:1853)(cid:1866)(cid:3404)(cid:1839)(cid:1857)(cid:1856)(cid:1861)(cid:1853)(cid:1866)(cid:4666) (cid:4667)(cid:1527)(cid:1872) (cid:1488) (cid:3398)(cid:886)(cid:481)(cid:882)
(cid:1846)(cid:1867)(cid:1872)(cid:1853)(cid:1864)(cid:1827)(cid:1871)(cid:1871)(cid:1857)(cid:1872)(cid:1871)(cid:1872)
We augment this by also calculating the range of RoA over the previous 5 years by
subtracting the minimum from the maximum. We do this to create a measure of
consistency that differentiates high and stable RoA businesses from firms with high
RoAs which come with a large amount of cyclicality or unpredictability. We require
at least 2 years of data and use range rather than standard deviation as it is more
robust in small samples. We rank this metric descending, such that companies with
lower RoA range get higher quality scores. We do not view range as an alpha metric
by itself, but view it in combination with the 5 year median of RoA.
(9)
(cid:1844)(cid:1867)(cid:1827)(cid:887)(cid:1877)(cid:1857)(cid:1853)(cid:1870)(cid:1844)(cid:1853)(cid:1866)(cid:1859)(cid:1857)(cid:3404)(cid:1839)(cid:1853)(cid:1876) (cid:4668)(cid:1844)(cid:1867)(cid:1827)(cid:1872)(cid:4669) (cid:3398)(cid:1839)(cid:1861)(cid:1866) (cid:1844)(cid:1867)(cid:1827)(cid:1872) (cid:1527)(cid:1872) (cid:1488) (cid:3398)(cid:886)(cid:481)(cid:882)
Capital Return Alphas: Capital RoA and Capital Payout Ratio
We complement RoA metrics using capital return, measured as net capital return
to average assets and net capital return to net income15. Because these reflect
management’s view of the operations of the business, which is independent of
both accounting idiosyncrasies and the point in the business cycle, we prefer spot
values to 5-year medians.
(10)
(cid:1830)(cid:1861)(cid:1874)(cid:1861)(cid:1856)(cid:1857)(cid:1866)(cid:1856)(cid:1871)(cid:1872)(cid:3397)(cid:1828)(cid:1873)(cid:1877)(cid:1854)(cid:1853)(cid:1855)(cid:1863)(cid:1871)(cid:1872)(cid:3398)(cid:1845)(cid:1860)(cid:1853)(cid:1870)(cid:1857)(cid:1835)(cid:1871)(cid:1871)(cid:1873)(cid:1853)(cid:1866)(cid:1855)(cid:1857)(cid:1872)
(cid:1840)(cid:1857)(cid:1872)(cid:1829)(cid:1853)(cid:1868)(cid:1861)(cid:1872)(cid:1853)(cid:1864)(cid:1844)(cid:1857)(cid:1872)(cid:1873)(cid:1870)(cid:1866)(cid:1872)(cid:1867)(cid:1827)(cid:1871)(cid:1871)(cid:1857)(cid:1872)(cid:1871)(cid:1872)(cid:3404)
(cid:4666)(cid:1827)(cid:1871)(cid:1871)(cid:1857)(cid:1872)(cid:1871)(cid:1872)(cid:3398)(cid:883)(cid:3397)(cid:1827)(cid:1871)(cid:1871)(cid:1857)(cid:1872)(cid:1871)(cid:1872)(cid:4667)(cid:512)(cid:884)
(11)
(cid:1830)(cid:1861)(cid:1874)(cid:1861)(cid:1856)(cid:1857)(cid:1866)(cid:1856)(cid:1871)(cid:1872)(cid:3397)(cid:1828)(cid:1873)(cid:1877)(cid:1854)(cid:1853)(cid:1855)(cid:1863)(cid:1871)(cid:1872)(cid:3398)(cid:1845)(cid:1860)(cid:1853)(cid:1870)(cid:1857)(cid:1835)(cid:1871)(cid:1871)(cid:1873)(cid:1853)(cid:1866)(cid:1855)(cid:1857)(cid:1872)
(cid:1840)(cid:1857)(cid:1872)(cid:1829)(cid:1853)(cid:1868)(cid:1861)(cid:1872)(cid:1853)(cid:1864)(cid:1842)(cid:1853)(cid:1877)(cid:1867)(cid:1873)(cid:1872)(cid:1844)(cid:1853)(cid:1872)(cid:1861)(cid:1867)(cid:3404)
(cid:513)(cid:1840)(cid:1857)(cid:1872)(cid:1835)(cid:1866)(cid:1855)(cid:1867)(cid:1865)(cid:1857)(cid:513)
We do not consider FCFE in our definition of Quality, which is more appropriate for
valuation. By considering growth in equity, FCFE can muddy the Quality signal,
making it hard to distinguish between a cash generative firm that is investing (but
15 We use an absolute value of net income to deal with negative values
Deutsche Bank AG Page 15

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
could choose not to) and a firm that is less cash generative but not growing as much
(and has no power to make itself more profitable).
Figure 8 and Figure 9 show that our return on capital and capital return alphas are
correlated to traditional alphas, with correlations ranging from 34% to 58%. There
is also a degree of correlation between them, with NCR to Assets and RoA (5ym)
exhibiting a 55.2% rank correlation.
Figure 8: Correlations with Traditional Alphas Figure 9: Non-Bank Quality Alphas Correlations
| Alpha     | Traditional Alpha | Correlation | RoA (5ym)         |           |      |
| --------- | ----------------- | ----------- | ----------------- | --------- | ---- |
| RoA (5ym) | RoE               | 34.1        | RoA (5yr)         | 54.2      |      |
|           |                   |             | NCR to Assets     | 55.2 33.6 |      |
| RoA (5yr) | RoE (5yr)         | 54.7        |                   |           |      |
|           |                   |             | NCR to Net Income | 6.5 0.0   | 73.2 |
NCR Assets Dividends to Assets 57.6 RoA (5ym) RoA (5yr) NCR to Assets NCR to Net Income
| NCR to Net Income | Dividends to Net Income | 40.2 |     |     |     |
| ----------------- | ----------------------- | ---- | --- | --- | --- |
Source : Deustche Bank Research, Factset Source : Deustche Bank Research, Factset
| Page 16 |     |     |     |     | Deutsche Bank AG |
| ------- | --- | --- | --- | --- | ---------------- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
4. Results
In the following section, we aggregate our alphas into two fundamental factor
strategies and analyse their performance. We assess each of our alpha
constructions individually, before combining them together and analysing their
subsector performance, correlation with existing non-financials strategies and
robustness in different market regimes.
For each alpha, we make a comparison with a more traditional counterpart. We
view our economic intuition as our primary criteria for success, which we have
devoted the main body of the report to, but in this section, we look to complement
that with demonstrations of improvements in their ability to differentiate
outperforming stocks from underperforming stocks on a risk-adjusted basis.
Overall, we find the financials strategies have higher risk-adjusted performance
than their non-financials counterparts and that correlations are reasonably high,
but still allow for significant diversification benefits in combined implementations.
An inverse-volatility combination of our two financials factors also performs well
through regimes, offering an interesting increase in breadth to any portfolio lacking
financials exposure.
4.1 Data and Backtest Assumptions
We implement our analysis on our currently traded universe to ensure
comparability and increase interpretability. The universe is large cap developed
market (MSCI World) constituents, but removes the least liquid 20% of stocks and
any names without at least a year of trading history. This results in an average of 250
financials & real estate firms per trading day and an average of 20.0% of the
universe16.
For income statement variables, we utilize a last twelve-month summation, such as
previous four quarters if reporting is quarterly. For balance sheet variables, we take
the most recent value. We approximate the time taken to report data by only
considering data that relates to periods that ended at least 3 months ago. Historic
variables are lagged by a twelve-month period. For example, Five-year median net
income taken just after Q3 2021 has been published is calculated by first adding Q3
2021 to Q2 2021, Q1 2021 and Q4 2020 to get the first “year”, then adding Q4 2019,
Q1 2020, Q2 2020 and Q3 2020 together to get the second “year” and so on for the
third, fourth and fifth “year”, before the median of the five “years” is taken.
Our backtested performance metrics are also constructed to ensure comparability
with our existing strategies. To generate the selection, we perform the following
steps. Firstly, we bucket each firm into a region and subsector combination based
on its country and whether it has a value for CET1 (as per section 1.6). We then rank
each company within its region and subsector bucket according to that variable.
We combine these ranks by averaging the inverse normal cdf value of their
percentile rank17. The final allocations are then generated by equal-weighting the
top quintile and bottom quintile as defined by the composite score. When we
16 This is calculated as financials/(financials+non-financials).
17 To be more explicit, if a stock ranks nth in a universe of N, its score is given by Z^(-1)[n/(N+1)]. The
addition to the denominator facilitates a value for the highest-ranking stock.
Deutsche Bank AG Page 17

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
combine banks and non-banks, we count the top/bottom quintile of banks and top/
bottom quintile of non-banks and equal weight across the combination of the two
subsectors.
We generate these selections daily, in line with daily prices, and mimic our trading
implementation by simultaneously running 16 sub portfolios, each of which
rebalances every 16 working days. We assume a trading cost of 2bps, the ability to
raise capital at the federal funds rate, borrow costs of 25bps annualized and local
taxes on dividends. In keeping with our current suite, our Value strategy is
implemented cash-neutral, while our Quality strategy de-levers the cash allocation
in the short leg in order to equate the volatility in the long and short legs.
4.2 Value Alphas in Banks
Below we plot the univariate backtested performance of the variables considered
in section 2.1 and their traditional counterparts, above a table of descriptive
statistics. For interpretability, we first consider earnings yields metrics in banks
before considering capital return yields metrics and then repeat the exercise for
non-banks.
Figure 10: Earnings Yield Bank Value Alphas Figure 11: Capital Return Bank Value Alphas
2000 2000
PE Dividend Yield
1800 PE (5ym) 1800 NCR Yield
FCFE Y (5ym) Implied Growth
1600 1600
1400 1400
1200 1200
1000 1000
800 800
600 600
400 400
2003 2006 2009 2012 2015 2018 2021 2003 2006 2009 2012 2015 2018 2021
Source :Deustche Bank Research, Factset Source :Deustche Bank Research, Factset
CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio
PE -1.48 10.54 -0.14 0.49 -0.03 Implied Growth 0.67 9.88 0.07 0.54 0.01
PE (5ym) 1.43 13.08 0.11 0.58 0.02 Dividend Yield 0.97 11.95 0.08 0.53 0.02
FCFE Y (5ym) 1.40 10.00 0.14 0.33 0.04 NCR Yield 2.27 9.51 0.24 0.47 0.05
In banks, we observe positive performance for both our earnings yield alphas and
our capital return yields, with NCR yield, 5-year median PE and FCFE yield proving
to be the most effective variables, all recording a Sharpe Ratio of 0.24. We observe
both similar performance within each category and clear improvements from our
adjustments.
The underperformance of value in banks during the boom of the late 2000s is
evident in almost every metric, as is normal for fundamental factors in market
bubbles where expensive, high beta growth dominates. Additionally, the
underperformance of Value over the two-year 2008-2009 Global Financial Crisis
(henceforth “GFC”) is clear for every alpha. The earnings yields, PE, PE and FCFE
Yield prove most crisis-sensitive, losing around half their value in the GFC and
moving up and down with Value strategies through covid lockdowns and re-
openings. Dividend yield also struggles significantly, but the addition of buybacks
Page 18 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
and share issuance in NCR yield and implied growth reduces the drawdown, albeit
at the cost of lagging dividend yield’s recovery until 2014. Both the earnings yields
and capital return yields record very strong performance in the final year, which is
unsurprising in banks where rising yields boost the cash-flows of the banks on the
cheapest multiples and have a negative duration impact on the banks with the most
expensive multiples.
4.3 Value Alphas in Non-Banks
In non-banks, our adjusted metrics clearly outperform traditional metrics, which
exhibit negative performance. We see particularly strong performance from our
adjusted capital return metrics, with NCR yield and implied growth returning
Sharpe ratios of 0.5, highlighting the added information in buybacks and share
issuance in non-bank financials. Applying Damodaran’s bank FCFE construction in
non-banks also proves additive to a more straightforward earnings yield, with
similar returns at lower volatility and max drawdown.
We again see the underperformance of Value during the boom of the late 2000s and
the underperformance over the GFC in earnings yields. In non-banks, capital return
yields do not fall as much over the GFC and bounce back very strongly in the
subsequent recovery. This is true of the more traditional dividend yield, but is
significantly augmented by considering buybacks, share issuance and even more
so by controlling for market risk in implied growth. This suggests either that only
non-bank financials that feel able to weather crises do buybacks, or that firms that
are raising capital are more vulnerable to recessions, or both. However, this
dynamic is more apparent in the GFC than recessions more generally.
Figure 12:Earnings Yields in Non-Bank Value Figure 13: Capital Return in Non-Bank Value
3200 3200
PE Dividend Yield
2800 PE (5ym) 2800 NCR Yield
FCFE Y (5ym) Implied Growth
2400 2400
2000 2000
1600 1600
1200 1200
800 800
400 400
2003 2006 2009 2012 2015 2018 2021 2003 2006 2009 2012 2015 2018 2021
Source :Deustche Bank Research, Factset Source :Deustche Bank Research, Factset
CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio
PE -1.48 10.54 -0.14 0.49 -0.03 Dividend Yield -0.03 12.53 0.00 0.44 0.00
PE (5ym) 1.43 13.08 0.11 0.58 0.02 NCR Yield 4.45 9.81 0.45 0.27 0.16
FCFE Y (5ym) 1.40 10.00 0.14 0.33 0.04 Implied Growth 4.85 9.42 0.52 0.26 0.18
4.4 Combining Banks and Non-Banks in Value
To ensure we capture multiple facets of Value, our Value strategy combines our two
augmented earnings yield metrics, PE (5ym) and FCFE (5ym), with our two
Deutsche Bank AG Page 19

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
augmented capital return yield metrics, NCR yield and Implied growth18. Unlike in
Quality, where we pursue significantly different alphas in banks and non-banks, we
seek to keep the alphas as similar as we can, with the one difference coming in the
definition of FCFE, where banks use change in CET1 and non-banks use change in
total equity. By design, this integrates seamlessly with the classifications of banks
and non-banks.
Figure 14 displays the results for each subsector separately and their combination.
As could be intuited from the previous section, Value in non-banks is a stronger
signal, falling less in the 2000s and rebounding more strongly in 2009 and 2021.
Value in banks struggles prior to the introduction of the Volker rule in 2010, but has
recorded a compelling performance since and very strong returns in the last year as
previously forgotten banks have rallied with rising rates.
Figure 14: Value Strategies by Subsector
3500
Banks
Non-Banks
3000
Combined
2500
2000
1500
1000
500
2003 2006 2009 2012 2015 2018 2021
Source :Deustche Bank Research, Factset
CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio
Banks 3.34 10.13 0.33 0.55 0.06
Non-Banks 5.79 10.63 0.54 0.31 0.18
Combined 4.94 8.42 0.59 0.34 0.15
We are resassured by the coincidence of peaks and troughs, though note that non-
banks falling and banks rising in the 2016-2020 era contributes to a relatively low
correlation of 0.2. However, this enables diversification benefits that lift the overall
sharpe to 0.59.
4.5 Quality Alphas in Banks
For interpretability we split bank Quality metrics into two buckets. The first
consistents of balance sheet ratios, while the second consists of metrics that
provisions or charge-offs.
18 We explored the robustness and overfitting risk by combining all our investigated alphas in a Monte
Carlo simulation. The Sharpe Ratio of our Value strategy was in the 98th percentile and 99th percentile
for our Quality strategy.
Page 20 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Figure 15: Balance Sheet Ratios Figure 16:Provisions and Charge-off Ratios
2400 2400
Reserves to Loans Provisions to Loans
2200 NPL to Loans 2200 Coverage Ratio
2000 RWA Density 2000 Losses to Loans
1800 1800
1600 1600
1400 1400
1200 1200
1000 1000
800 800
600 600
2003 2006 2009 2012 2015 2018 2021 2003 2006 2009 2012 2015 2018 2021
Source :Deustche Bank Research, Factset Source :Deustche Bank Research, Factset
CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio
Reserves to Loans 1.74 9.30 0.19 0.22 0.08 Coverage Ratio 0.04 7.99 0.01 0.39 0.00
NPL to Loans 1.81 9.64 0.19 0.34 0.05 Losses to Loans 0.15 8.50 0.02 0.27 0.01
RWA Density 3.82 10.65 0.36 0.17 0.23 Provisions to Loans 2.52 9.25 0.27 0.22 0.12
All Quality alphas have the expected bumps in crisis performance in the early stages
of the GFC and the pandemic. Balance sheet alphas all additionally showed positive
trends, with RWA density the standout, particularly in the final 12 months. As
expected from section 3.1, provisions-based metrics outperform their charge-off
coutnerparts, though this dichotomy only becomes clear post-GFC (Bischof et al
2021).
4.6 Quality Alphas in Non-Banks
We divide the Quality alphas in non-banks into profitability alphas and pay-out ratio
alphas, splitting each in two according to the use of book equity compared to total
assets and the use of dividends compared to net capital returns. Where we report
5-year range, we do not simulate the performance of just 5-year range, as it is not
designed to be a standalone alpha, but the combination of 5-year median and 5-
year range aggregated.
Figure 17: Return on Capital in Non-Bank Quality Figure 18: Capital Return in Non-Bank Quality
2600 2600
RoE Div to NI
2400 RoA (5ym) 2400 Div to Assets
2200 RoA (5yr) 2200 NCR to NI
NCR to Assets
2000 2000
1800 1800
1600 1600
1400 1400
1200 1200
1000 1000
800 800
600 600
2003 2006 2009 2012 2015 2018 2021 2003 2006 2009 2012 2015 2018 2021
Source :Deustche Bank Research, Factset Source :Deustche Bank Research, Factset
CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio
RoA (5yr) -0.47 7.03 -0.07 0.30 -0.02 Div to Net Income 0.06 10.49 0.01 0.36 0.00
RoE 0.15 7.83 0.02 0.18 0.01 Div to Assets 2.03 10.26 0.20 0.33 0.06
RoA (5ym) 0.64 8.32 0.08 0.26 0.02 NCR to Net Income 3.53 7.27 0.49 0.25 0.14
NCR to Assets 4.29 7.11 0.60 0.20 0.21
Deutsche Bank AG Page 21

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
The improvement from using RoA rather than RoE is evident, as is the improved
signal from a 5 year-median and the augmentation of captial return ratios with
buybacks and share issuances. The benefit of assets over equity in capital return
ratios is not as obvious when only considering dividends, but is more visible when
considering buybacks and share issuance, perhaps because of their impact on
book equity.
4.7 Combining Banks and Non-Banks in Quality
In banks Quality, we combine our four favoured credit risk lphas, provisions to total
loans, reserves to total loans, NPLs to total loans and RWA density, having found
nothing to challenge our hesistancy around charge-off based alphas. In non-banks,
we combine our two augmented return on capital alphas, 5yr RoA median and 5-
year RoA range, with our two augmented payout ratio alphas.
Figure 19:Quality Strategies by Subsector
2750
Banks
2500 Non-Banks
Combined
2250
2000
1750
1500
1250
1000
750
2003 2006 2009 2012 2015 2018 2021
Source :Deustche Bank Research, Factset
CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio
Banks 4.38 9.69 0.45 0.21 0.21
Non-Banks 4.57 6.66 0.65 0.15 0.28
Combined 4.35 5.76 0.76 0.12 0.36
The two subsectors return very similar average returns, but the non-banks strategy
exhibits lower volatilty. Diversification benefits are evident, as is through-cycle
performance, with the combined strategy illustrating a consistent profile with a
sharpe ratio of 0.76 and a max drawdown of below 13%. In contrast to Bouwman
et al (2018), we side the view that Quality in banks is a consistent through-cycle
market-neutral phenomenon that exhibits positive convexity, rather than
something that only performs in financial crisis because investors flee to low risk
banks when they are “surprised” by negative exogenous shocks.
4.8 Augmenting Existing Strategies with Financials
In this section we explore whether including an allocation to financials can improve
the performance of our fundamental factor strategies, as well their capacity. We
combine the traditional strategies with the above financial strategies in the ratio
75/25, equivalent to the average count of financials in the universe. In doing so, we
Page 22 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
hope to see if the new signal source provides diversification benefits, while
correlating with the underlying factor. We also illustrate that Financials Quality and
Financials Value can be combined in a multifactor construction with good results.
The figures below plot the volatility-matched performance of Financials Value and
Quality against our 2nd and 3rd generation incarnations of Value and Quality, called
RF2 and Owner Series respectively, which do not include financials19. We volatility
match to improve comparability, but note that in all cases the financials
implementation has the highest volatility of the three strategies (as expected from
a universe of fewer firms), but the combination has the lowest volatility of all three.
Value
The capacity-weighted combination increases the Sharpe ratio of RF2 Value from
0.25 to 0.38 and the Sharpe of Owner Value from 0.42 to 0.49. While we are
reassured that the strategies peak and trough in the same places, we note that the
correlation is only 0.49 due the superior performance of Financials Value during the
easy-money era, perhaps a result of the lower number of hyper-growth names
which hurt non-financials Value on the short side.
Figure 20:Financials Value and RF2 Value Figure 21:Financials Value and Owner Value
2500 2500
Financials Value Financials Value
2250 RF2 Value 2250 Owner Value
Combination Combination
2000 2000
1750 1750
1500 1500
1250 1250
1000 1000
750 750
2003 2006 2009 2012 2015 2018 2021 2003 2006 2009 2012 2015 2018 2021
Source :Deustche Bank Research, Factset Source :Deustche Bank Research, Factset
CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio
Financials Value 3.69 6.24 0.59 0.29 0.14 Financials Value 4.10 6.96 0.59 0.29 0.14
RF2 Value 1.58 6.24 0.25 0.43 0.04 Owner Value 2.90 6.96 0.42 0.34 0.08
Combination 2.38 6.24 0.38 0.37 0.06 Combination 3.41 6.96 0.49 0.32 0.11
Quality
Similarly, we see the Sharpe ratio of RF2 Quality increase from 0.49 to 0.68 and the
Sharpe of Owner Quality from 0.67 to 0.81. The correlation is lower for Quality than
for Value, at only 18% for Owner Quality and 15% for RF2 Quality, which reflects the
extent to which credit risk alphas differ from profitability and accrual metrics. We
note, however, that Financials Quality exhibits the same convexity as Owner Quality
in demand-shocks such as the GFC and the pandemic. The combination benefits
even more from that, with performance in the strategy’s best month (March 2020)
rising from 9.2% without financials to 9.8% with financials.
19 Whitepapers for our Owner Series are available here (Leng et al 2019) and here (Leng et al 2020). For
summaries of all strategies, please see the corresponding section in the appendix.
Deutsche Bank AG Page 23

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Figure 22: Financials Quality and RF2 Quality Figure 23:Financials Quality and Owner Quality
2000 2000
Financials Quality Financials Quality
RF2 Quality Owner Quality
1750 Combination 1750 Combination
1500 1500
1250 1250
1000 1000
750 750
2003 2006 2009 2012 2015 2018 2021 2003 2006 2009 2012 2015 2018 2021
Source :Deustche Bank Research, Factset Source :Deustche Bank Research, Factset
CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio
Financials Quality 2.55 3.38 0.76 0.07 0.36 Financials Quality 2.94 3.90 0.76 0.08 0.36
RF2 Quality 1.64 3.38 0.49 0.11 0.15 Owner Quality 2.61 3.90 0.67 0.10 0.25
Combination 2.29 3.38 0.68 0.09 0.26 Combination 3.17 3.90 0.81 0.10 0.33
4.9 Multifactor Strategies
Finally, we consider the value-add of Financials to our multifactor strategies.
Initially, we combine our Financials Quality and Value strategies using an inverse-
volatility weighting (60-40) with monthly rebalancing, which we display in Figure 24
below. We observe a smooth through-cycle performance with Sharpe Ratios of
0.76 for Quality and 0.60 for Value combining to generate a Sharpe 0.96 for the full
sample and more significant results (0.76, 0.95 and 1.28) over the last 15 years. This
diversification benefit is an encouraging affirmation that our factors are picking up
different market dynamics and exposures, as intended.
Furthermore, we show in Figure 25 below the value-add of our financials strategies
to our Owner multifactor strategy. This is an inverse volatility combination of Owner
Quality, Owner Value, Low Beta and Momentum. Despite only changing the
allocation of roughly 10% of the strategy, we show below that the inclusion of
financials improves the annualized performance of the strategy by almost 10%,
while simultaneously reducing volatility and the max drawdown. We again view
this as an affirmation that our financials constructions are capturing the diversity of
equity factors more holistically and avoiding drifting into other factors.
Figure 24: Financials Quality and Financials Value Figure 25:Multifactor Including Financials
3250 2250
Financials Quality Multifactor
3000 Financials Value Multifactor inc. Financials
2000
2750 Combination
2500 1750
2250
2000 1500
1750
1250
1500
1250 1000
1000
750 750
2003 2006 2009 2012 2015 2018 2021 2003 2006 2009 2012 2015 2018 2021
Source : Source :Deustche Bank Research, Factset
Page 24 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio CAGR Volatility Sharpe Ratio Max Drawdown Calmar Ratio
Financials Quality 4.35 5.76 0.76 0.12 0.30 Multifactor 3.48 3.19 1.09 0.07 0.51
Financials Value 3.44 5.76 0.60 0.24 0.14 Multifactor inc. Fins 3.74 3.18 1.18 0.06 0.62
Combination 5.54 5.76 0.96 0.10 0.55
4.10 Persistence and Turnover
Having examined the performance of the aggregate strategies, we consider their
signal decay and turnover. As shown in Figure 26, Financials Quality's turnover is
in-line with our other Quality strategies, at an average of 2% monthly turnover. Non-
banks is slightly higher at 2.3%, while banks is lower at 1.4%, which reflects the
stability of the ranking of credit risk alphas.
The turnover of Financials Value is lower than other Value strategies, at only 3.0%
monthly turnover. This is the same level across banks and non-banks. We attribute
this to the presence of smoothing in our alphas, such as 5 year medians in our
earnings yield and FCFE yield.
Figure 26: Strategy Turnover Figure 27: Signal Decay
12 1.4
Financials_Quality Financials_Value
LowBeta Momentum
10 1.2 O RF w 2 n Q er u a Q li u t a y lity O RF w 2 n V e a r l V ue alue
1
)% 8
( revonruT
ylhtnoM
2
4
6
)2=gaL
ot
dexednI(
0itaR
eprahS
0
0
0
0
.
.
.
.
2
4
6
8
0 0 2 5 8 11 14 17 20 23 26 29
Low Beta Owner Financials Quality Financials Owner Momentum Value
Quality Quality RF2 Value Value RF2 -0.2
Execution Lag
Source : Deustche Bank Research, Factset Source :Deustche Bank Research, Factset
To calculate the signal decay, we re-run the backtest but increase the execution lag,
executing the signal from 2 to 30 days later. We plot the impact of that on the Sharpe
Ratio of the strategy in Figure 27, which places the decay of Financials Quality and
in-line with its Quality counterparts, though he smoothness of the decay is
increased by the portfolio effects of combining different signals across banks and
non-banks together. Up until a one month lag, Financial Value generally decays
more slowly than its Value counterparts, which is conducive to its lower turnover.
4.11 Regime Dependency
Furthermore, we also investigate the extent to which strategy performance is
robust across different regimes. To do this we use our proprietary risk framework,
detailed in Anand (2022a) and Anand (2022b) to conduct a regime-specific
scenario-based stress analysis to calculate the Stressed Sharpe Ratios (SSR) for the
strategies. We estimate the SSR under all possible macroeconomic scenarios,
considering the main macro factors of growth using MSCI World (G), inflation using
the 10-year breakeven (I), and interest rates using the 10-year US Treasury yield (B).
We estimate SSR as the scenario-specific estimated stress return divided by
regime-specific volatility.
Deutsche Bank AG Page 25

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Initially we consider the performance of each strategy in a univariate analysis.
Figure 28 below displays the response of each strategy to changes in inflation,
growth and the US 10-year. We note as general theme that the financials strategies
are less responsive to macro variables. Owner Quality, for example, has a SSR of
0.31 in rising growth environments and 1.13 in falling environments, while
Financials Quality records much more similar SSRs of 0.84 and 0.90 respectively.
Likewise, despite the sector itself responding more to changes in rates, the
financials strategies are in-line with non-financials strategies with respect to
changes in the US 10-year. Indeed, the Financials strategies have the same
directionality as non-financials factors with one exception, Financials Value
performs better in falling inflation, perhaps because of Value banks benefitting
more from the real cost of debt for banks’ customers falling with inflation.
Figure 28:Stressed Sharpe Ratio in Various Macro Regimes
|                    | I>0 I<0   | G>0 G<0   |  B>0  B<0  |
| ------------------ | --------- | --------- | ---------- |
| RF2 Quality        | 0.61 0.75 | 0.19 1.13 | 0.88 0.49  |
| Owner Quality      | 0.29 1.12 | 0.31 1.31 | 1.27 0.11  |
| Financials Quality | 0.73 0.84 | 0.84 0.9  | 1.11 0.32  |
| RF2 Value          | 0.74 0.3  | 0.01 0.96 | 0.16 1.04  |
| Owner Value        | 0.43 0.38 | 0.17 0.69 | -0.15 1.11 |
| Financials Value   | 0.21 0.49 | 0.13 0.53 | -0.14 0.93 |
| Momentum           | 0.26 0.62 | 0.69 0.12 | 1.07 -0.06 |
| Low Beta           | 0.07 0.96 | 0.67 0.28 | 1.68 -0.49 |
Source :Deustche Bank Research, Factset
We consider regimes defined by the interaction of growth and rates in Figure 29
below. Financials Quality aligns more with Owner Quality rather than RF2 Quality
in performing better when rates are falling, G>0;B>0 & G<0;B>0, in which regimes
it records a SSR of 1.25 and 1.23 respectively. Financials Value struggles even more
than non-financials Value in regimes of falling growth and falling rates, but
otherwise behaves largely in-line.
We next consider regimes defined by the interaction of growth and inflation in
Figure 30. We note that Financials Quality is particularly effective in periods of
stagflation, recording a SSR of 1.14, higher than RF2 and Owner quality strategies
(0.84 and 0.30). It also has a higher SSR in response to higher growth and inflation
and higher growth and falling inflation, but underperforms non-financial quality in
falling growth and falling inflation. Financials Value is largely in-line with non-
financial Value, not performing as well in low growth and high or low inflation, but
not suffering as much in response to high growth and falling inflation.
Page 26 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Figure 29: SSR in Growth & Rates Regimes Figure 30: SSR in Growth & Inflation Regimes
G<0;B<0 G>0;B>0 G<0;B>0 G>0;B<0 G>0;I>0 G>0;I<0 G<0;I<0 G<0;I>0
RF2 Quality 0.71 0.2 1.6 0.18 RF2 Quality 0.33 0.26 1.28 0.84
Owner Quality 0.3 0.87 2.01 -0.1 Owner Quality 0.35 0.55 1.73 0.3
Financials Quality -0.05 1.25 1.23 0.58 Financials Quality 0.66 1.33 0.5 1.14
| RF2 Value | 1.42 -0.7 | 0.68 0.44 | RF2 Value | 0.14 -0.27 | 0.77 1.4 |
| --------- | --------- | --------- | --------- | ---------- | -------- |
Owner Value 1.35 -0.84 0.46 0.71 Owner Value 0.2 0.01 0.69 0.9
Financials Value 1.13 -0.66 -0.01 0.57 Financials Value 0.17 0.1 0.53 0.57
| Momentum | -0.43 1.54 | 0.69 0.25  | Momentum | 0.47 1.13 | 0.26 -0.09 |
| -------- | ---------- | ---------- | -------- | --------- | ---------- |
| Low Beta | -0.92 1.84 | 1.35 -0.15 | Low Beta | 0.48 1.45 | 0.15 0.09  |
Source :Deustche Bank Research, Factset Source :Deustche Bank Research, Factset
Finally we consider regimes defined by our global sentiment indicator Natividate et
al (2022), which considers 8 market risk barometers20 and calculates a daily
composite risk sentiment score between 0 and 100. Higher GSI areas (above 67)
reflect risk aversion regimes, while lower values (GSI < 33) reflect calmer market
conditions. Financials Quality performs best in high risk regimes, earning a Sharpe
Ratio of 0.95. This is lower than the Owner Quality high-GSI Sharpe Ratio of 1.36,
but Financials Quality is less sensitive to the regime, performing far better in
medium risk regimes (0.84 vs 0.23). The mirror image is true of Financials Value,
which underperforms Owner Value in low risk regimes (0.80 vs 1.04) but performs
far better in high risk regimes (0.18 vs -0.51).
Figure 31: Quality SR in GSI Regimes Figure 32: Value SR in GSI Regimes
| 1.6 |     |     | 1.2 |     |     |
| --- | --- | --- | --- | --- | --- |
Low
| 1.4 |     |     | 1   |     |     |
| --- | --- | --- | --- | --- | --- |
Medium
0.8
1.2 High
0.6
| o ita 1    |     |     | o ita 0 . 4 |     |     |
| ---------- | --- | --- | ----------- | --- | --- |
| R  e 0 . 8 |     |     | R  e 0 . 2  |     |     |
| p          |     |     | p           |     |     |
| ra         |     |     | ra 0        |     |     |
| h S 0 . 6  |     |     | h           |     |     |
S
| 0.4 |     |     | -0.2 Low |     |     |
| --- | --- | --- | -------- | --- | --- |
-0.4 Medium
0.2
-0.6 High
| 0   |     |     | -0.8 |     |     |
| --- | --- | --- | ---- | --- | --- |
Financials Quality Owner Quality RF2 Quality Financials Value Owner Value RF2 Value
Source : Deustche Bank Research, Factset Source : Deustche Bank Research, Factset
4.12 Recent Market Events
We have been working on this report since before the start of the year21, which has
made the events in the US financial sector since March particularly interesting to
watch. Not only have we seen dramatic volatility in the sector, but the pain has
largely been inflicted on banks that had very little credit risk. In fact, one could argue
that avoiding credit risk was indeed their undoing, with the decisions to take
duration risk instead proving to be fool’s gold. This has supercharged the previously
20 Including the ratio of MSCI Financials to MSCI world.
21 We published preliminary research detailing the efficacy of net capital return yield and net capital pay-
out in early February.
Deutsche Bank AG Page 27

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
referenced debate about mark-to-market losses, AFS and HTM and questioned the
extent to which traditional views of asset and liability duration are appropriate for
bank managers and investors going forward.
This market shock raises inevitable questions for the quant investor regarding the
extent to which new operations or new regulation will change the profitability and
risk dynamics in the sector. Much discussion is now focused on previously ignored
metrics such as the percentage of uninsured deposits or the degree of “earnings at
risk”22from an interest rate shock. We view this discussion as useful in the current
environment, but do not view these dynamics as structural concerns that will
impact the new normal. While there are certain structural changes, most notably
increases in the speed of information dissemination and deposit withdrawal, we
see the key causes in the recent aggressive hiking cycle and the impact of that on
the valuation, rather than the solvency, of liquid investment grade fixed income
securities. As a general point, we warn that it can be foolish to pivot long-term
investment strategies to recently effective alphas. In this specific case, we warn
that moving financial sector selection to interest rate sensitivity might miss the
extent to which performance in any upcoming recessions will be driven by the credit
risk of each bank’s portfolio if defaults begin to materialize in significant numbers.
However, even if such a hiking cycle were to happen again, and regulation had not
changed to prevent the problems of duration risk, we would still view our strategies
with confidence. In Figure 33 below we isolate the performance of our Financials
Quality and Financials Value strategies through March and April 2023 to illustrate
this. Financials Quality rose 4.5% in the turmoil of March and fell 1.2% in April as
concerns of contagion abated. Financials Value rose 2.3% in March and rose
another 2.0% in April, falling during the most dramatic week in March but otherwise
performing well.
Figure 33: Financial Strategy Performance in March & April 2023
1060
Financials Quality
1050
Financials Value
1040
1030
1020
1010
1000
990
980
970
960
Feb 28 Mar 07 Mar 14 Mar 21 Mar 28 Apr 04 Apr 11 Apr 18 Apr 25
Source : Deustche Bank Research, Factset
Analyzing the performance across banks and non-banks, we see the standout was
Value in banks, which rose dramatically.
22 See Robert Armstrong for the Financial Times https://www.ft.com/content/616bd907-0292-4a52-
a4e4-0267cb7def59 or Matt Levine for Bloomberg https://www.bloomberg.com/opinion/
articles/2023-05-04/nobody-trusts-the-banks-now
Page 28 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Figure 34: Quality by Subsector in Mar-Apr 2023 Figure 35: Value by Subsector in Mar-Apr 2023
1080 1300
Banks Quality Banks
Non-Banks Quality 1250 Non-Banks
1060
Combined Combined
1200
1040
1150
1020 1100
1050
1000
1000
980
950
960 900
Feb 28 Mar 07 Mar 14 Mar 21 Mar 28 Apr 04 Apr 11 Apr 18 Apr 25 Feb 28 Mar 07 Mar 14 Mar 21 Mar 28 Apr 04 Apr 11 Apr 18 Apr 25
Source : Deustche Bank Research, Factset Source : Deustche Bank Research, Factset
Breaking down the performance of Banks Value by leg, we see that the ~30%
performance comes not from the long leg, which fell -9.0% during the period where
MSCI Financials fell -5.7%, but from the short leg, which fell -27.8%. In line with the
analysis in section 4.11, we would not argue that Financials Value has a defensive
characteristic, but only that the nature of this particular financial crisis had an
outsized negative impact on ‘growth’ banks, which benefited Financials Value.
Figure 36: Banks Value Long and Short Leg Mar-Apr 2023
1400
Long Short
1300 Long
Short
1200
1100
1000
900
800
700
600
Feb 28 Mar 07 Mar 14 Mar 21 Mar 28 Apr 04 Apr 11 Apr 18 Apr 25
Source : Deustche Bank Research, Factset
This was driven by the positioning of the short leg in some of the highest growth,
highest beta names which collapsed in March. Out of the 15 banks that fell the most
globally, Value was short 7 of them and long 1, including all 4 of the names that fell
more than 50% (see appendix).
Deutsche Bank AG Page 29

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
5. Conclusion
In this edition of Quantcraft we have constructed new fundamental factors for
financials and real estate. Building on academic insights into the valuation and
corporate finance decisions of financials, we have highlighted the accounting and
practical issues with traditional alphas and have constructed new and more
appropriate alphas across both banks and non-bank financials. Rather than trying
to amalgamate GICS classifications, we have used the presence of regulatory
captial as a flag whether the firm is a bank. Our alphas employ smoothing
techniques to cyclical financial data, explicitly reward stability in returns and
capture growth using regulatory capital. We have also shown the extent to which
valuation is driven by capital return and argued that incorporating buybacks and
share issuance is an even more effective signal in financials and real estate than
other sectors.
These strategies have shown their ability to generate their own market-neutral long
short returns through regimes of market risk, growth, rates and inflation. They are
also able to complement traditional non-financial fundamental factors and
multifactor constructions by increasing capacity, providing diversification and
improving performance, alongside lower turnover and slow signal decay.
The recent financial turmoil has highlighted the central role that financial firms play
in the economy, both on a macro and micro level. With increasing scrutiny,
dispersion and consolidation in the sector now almost inevitable, it is time for the
quantitative investor to consider ignoring them no longer.
Page 30 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Appendix
Option Valuation
As mentioned in section 1.3, one way used in the academic literature to
conceptualize the value of a bank is to model the equity value as a call option on the
value of the assets at the strike price of the debt. A popular recent specification was
developed by Adams and Rudolf (2010), which uses a Merton model, matched
maturity marginal funds and the Black-Scholes pricing model.
We combined this approach with the structure used to estimate distance to default
in our Factor investing in Credit Markets report (Gonzalez et al. 2019). This uses a
simple construction of the Merton model with a lower information requirement to
estimate the firm’s default probability, or ‘distance to default’, based on Bharath
and Shumway (2004).
This specifies that the equity value, E, is given by the equation 12 below, where A
is the value of assets, D is the value of debt and T is the time to maturity on the option.
(12)
(cid:3398)(cid:1870)(cid:1846)
(cid:1831)(cid:3404)(cid:1827)(cid:1840) (cid:1856)(cid:883) (cid:3398) (cid:1857) (cid:1830)(cid:1840)(cid:4666)(cid:1856)(cid:884)(cid:4667)
And d1 is given by equation 13 below, while d2 = d1- σ_A √T :
(cid:1827) (cid:884) (13)
ln (cid:3397) (cid:1870)(cid:3397)(cid:882)(cid:484)(cid:887)(cid:2026)(cid:1827) (cid:1846)
(cid:1830)
(cid:1856)(cid:883)(cid:3404)
(cid:2026)(cid:1827) (cid:1846)
Following Bharath and Shumway, we utilize the naïve construction of σ_A as the
weighted average of equity volatility σ_E and debt volatility σ_D, where debt
volatility is proxied as σ_D=0.05*0.25* σ_E. From there we can use the US 2-year
for r, the exponentially weighted standard deviation from our Low Beta strategy for
σ_E and assume a fixed 1-year time to maturity to generate values for E.
We generate a Value alpha using the ratio of this option-implied E to the market cap
of the bank, which is displayed below. The strategy earns a Sharpe Ratio of 0.27,
higher than any other value alpha, albeit while exhibiting significant drawdowns in
crisis periods.
Adding this metric to our Financials Value strategy as a 5th alpha has marginal
benefits, improving the Sharpe ratio to 0.60, while replacing PE (5ym) with the
option-implied valuation metric improves the Sharpe ratio to 0.62, as shown below:
Deutsche Bank AG Page 31

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Figure 37:Banks Option-Implied Valuation Figure 38:Value Augmented with OIV
2500 3000
Option Implied Valuation Option Implied Valuation
2250 2750 Financials Value
2000 2500
2250
1750
2000
1500
1750
1250
1500
1000 1250
750 1000
500 750
2003 2006 2009 2012 2015 2018 2021 2003 2006 2009 2012 2015 2018 2021
Source :Deustche Bank Research, Factset Source :Deustche Bank Research, Factset
We view this of interest to quant researchers in the space, but do not view the
increase the alpha’s trade-off between complexity and performance to be
meritorious of a place in the final strategy.
Furthermore, we note that this metric is a measure of intrinsic valuation rather than
Value. Value as a factor typically compares a price metric to a fundamental metric
in order to gauge the risk or growth of the firm’s future cash flows. There is no
“correct” price to earnings multiple, only higher or lower values that reflect investor
expectations around the firm. In contrast, option-implied valuation does attempt to
estimate the “correct” valuation of the stock, which the price should correct to over
time if the model is good. Assuming the model is unbiased, therefore, the error is
proportional to the equity volatility and the composite strategy approximates
adding a high volatility overlay.
Price to Book
For completeness, we include the performance of Price to Book in Figure 39 below.
In line with economic concerns expressed in the main report, the alpha fails to
generate a performant signal in either banks or non-banks.
Figure 39: Price to Book
2000
Banks
Non-Banks
1750
1500
1250
1000
750
500
2003 2006 2009 2012 2015 2018 2021
Source :Deustche Bank Research, Factset
Page 32 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
|           | CAGR  | Volatility | Sharpe Ratio |     | Max Drawdown | Calmar Ratio |
| --------- | ----- | ---------- | ------------ | --- | ------------ | ------------ |
| Banks     | -0.03 | 11.67      | 0.00         |     | 0.32         | 0.00         |
| Non-Banks | 0.41  | 9.37       | 0.04         |     | 0.38         | 0.01         |
March 2023 Positioning
Below we show their Value ranks of the four banks that fell more than 50% in March
2023 just before the crisis started on March 3rd 2023. 1 represents the lowest value
rank of 31 banks in North America, or 27 in Europe.
The low ranks for each of those four names illustrates the desired ability of the
strategy to identify growth names in the short leg. For example, the signal of CET1
growth in FCFE Yield improved on the signal of PE multiple alone. Similarly, NCR
yield for the 3 US firms was deeply negative, reflecting their recent share issuances,
which in this case were not a signal of future growth opportunities, but reflected a
dependence on outside funding that became a very vulnerable position when
funding became harder to come by.
| Ticker Name               | Region FCFE Yield Rank |     | PE (5ym) Rank | NCR Yield Rank | Implied Growth Rank | Value Rank |
| ------------------------- | ---------------------- | --- | ------------- | -------------- | ------------------- | ---------- |
| SBNY SIGNATURE BANK/NY    | N America              | 3   | 17            | 2              |                     | 2 3        |
| FRC FIRST REPUBLIC BANK   | N America              | 1   | 2             | 3              |                     | 3 1        |
| SIVBQ SVB FINANCIAL GROUP | N America              | 4   | 7             | 1              |                     | 1 2        |
| 717158CREDIT SUISSE GP    | Europe                 | 1   | 2             | 10             |                     | 8 3        |
Source: Deutsche Bank Research, Factset
RF2 Definitions
Our 2nd generation of Equity Cash Factors was launched in 2017 and termed “RF2”.
Designed as pure constructions of the factors, the tables below detail their alphas.
| Alpha                | Numerator                   |     |     | Denominator      |     | Ranking   |
| -------------------- | --------------------------- | --- | --- | ---------------- | --- | --------- |
| Dividend Yield       | DPS (Trailing 12m)          |     |     | Share Price      |     | Ascending |
| Cash Flow to EV      | Operating Cash Flow         |     |     | Enterprise Value |     | Ascending |
| Free Cash Flow to EV | Operating Cash Flow - Capex |     |     | Enterprise Value |     | Ascending |
| EBITDA to EV         | EBITDA                      |     |     | Enterprise Value |     | Ascending |
| EBIT to EV           | EBIT                        |     |     | Enterprise Value |     | Ascending |
| Book Yield           | Book Value per Share        |     |     | Share Price      |     | Ascending |
As in our Financials Value strategy, each alpha is ranked against its region sector
bucket and the ranks are aggregated using the average of the inverse normal cdf
function on the percentile rank. In the case of RF2 Value, price momentum is
orthogonalized  by  regressing  value  scores  against  price  momentum  and
subtracting β multiplied by each stock’s price momentum from its aggregate value
score.  The  strategy  then  equal  weights  the  top  and  bottom  quintile  by
orthogonalized aggregate value score.
| Metric                     | Numerator                          |     | Denominator                                |     |     | Ranking    |
| -------------------------- | ---------------------------------- | --- | ------------------------------------------ | --- | --- | ---------- |
| Asset Turnover Difference  | Change in Net Sales                |     | Change in Total Assets                     |     |     | Ascending  |
| Gross Income over Assets   | Gross Income                       |     | Total Assets                               |     |     | Ascending  |
| Cash Flow Return on Assets | Net Cash from Operating Activities |     | Total Assets                               |     |     | Ascending  |
| Accruals Ratio             | 12m change in Net Operating Assets |     | Absolute Net Income                        |     |     | Descending |
| Percent Accruals Ratio     | 12m change in Net Operating Assets |     | Absolute Net Operating Assets (12m lagged) |     |     | Descending |
Aggregate Quality score is calculated by ranking each firm against its region sector
on each alpha and combining the ranks using the average of the inverse normal cdf
Deutsche Bank AG Page 33

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
function. No orthogonalization is done, and the top and bottom quintiles are equal
weighted. However, the bottom quintile is allocated less capital in proportion to the
ratio of volatilities of the long and short leg, calculated using the exponentially
weighted variances and covariances of the stocks in each leg.
Our Owner Series strategies rebuilds the traditional definition of earnings by adding
back R&D, growth capex and growth acquisitions to free cash flow. It then
reconstructs book using Olhson's clean surplus equation and uses those
definitions of earnings and book to reconstruct traditional Quality and Value
strategies. For more details, see Leng et al (2019) and Leng et al (2020).
Page 34 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Bibliography
Adams, M. and Rudolf, M. (2011), A New Approach to the Valuation of Banks,
Available at http://www.whu.edu/cms/fileadmin/redaktion/LS-Finanzen/
publications/rudolf/articles/Adams-Rudolf-2010-08.pdf.
Anand, V. (2021), Inflation, Stagflation? Relax, Deutsche Bank Quantcraft, 22 June
2021.
Anandarajan, A. and McCarthy, C. and Hasan, I. (2006), "The Use of Loan Loss
Provisions for Capital Management, Earnings Management and Signalling By
Australian Banks.", Bank of Finland Research Discussion Paper No. 23/2006,
Available at SSRN: https://ssrn.com/abstract=1019949.
Artmann, S., P. Finter, A. Kempf, S. Koch, and E. Theissen (2012), The Cross-Section
of German Stock Returns: New Data and New Evidence, Schmalenbach Business
review : Sbr, 64, 2043.
Asness, C.S., Frazzini, A. & Pedersen (2019), L.H. Quality minus junk. Rev Account
Stud 24, 34–112 (2019). https://doi.org/10.1007/s11142-018-9470-2.
Bharath, S. T. and Shumway, T. (2004), Forecasting Default with the Kmv-Merton
Model (December 17, 2004), AFA 2006 Boston Meetings Paper, Available at SSRN:
https://ssrn.com/abstract=637342
Bischof, J. and Laux, C. and Leuz, C. (2021), Accounting for Financial Stability: Bank
Disclosure and Loss Recognition in the Financial Crisis (May 19, 2021), SAFE
Working Paper No. 283, Available at SSRN: https://ssrn.com/abstract=3644284.
Bouwman, Christa H. S. and Kim, Hwagyun and Shin, Sang-Ook (Simon), Bank
Capital and Bank Stock Performance (August 17, 2018). Mays Business School
Research Paper No. 3007364, Available at SSRN: https://ssrn.com/
abstract=3007364 or http://dx.doi.org/10.2139/ssrn.3007364.
Damodaran, A. (2012), Investment valuation: tools and techniques for determining
the value of any asset, Wiley Finance Series, Third Edition.
European Central Bank, "Guidance to banks on non-performing loans", European
Central Bank Banking Supervision, March 2017, available at https://
www.bankingsupervision.europa.eu/ecb/pub/pdf/guidance_on_npl.en.pdf.
Fama, E. F. and French, K. R. (2014), A Five-Factor Asset Pricing Model (September
2014). Fama-Miller Working Paper, Available at SSRN: https://ssrn.com/
abstract=2287202.
Fredriksson, O. and Frykstrom, N. (2019), Bad loans and their effects on banks and
financial stability, Sveriges Riksbank Economic Commentary, March 2019,
available at www.riksbank.se.
Gomez, C. A. G., Byrne, R., O'Connell, S., and Yasenovets, I. (2022), Strategic M&A
in US banking: Creating value in uncertain times, McKinsey & Company, Nov 2022,
available at https://www.mckinsey.com/industries/financial-services/our-insights/
Deutsche Bank AG Page 35

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
strategic-m-and-a-in-us-banking-creating-value-in-uncertain-times.
Gonzalez, J., Natividade, C., and Anand, V. (2019), Time to Cross the Bridge: Factor
Investing in Credit Markets, Deutsche Bank Quantcraft, 03 May 2019.
Hanauer, M. X., C. Kaserer, and M. S. Rapp (2011), Risikofaktoren und
Multifaktormodelle fuer den Deutschen Aktienmarkt (Risk Factors and Multi-
Factor Models for the German Stock Market), CEFS Working Paper Series, No.
2011-01.
Ilmanen, A., Chandra, S., and Maloney, T., 2017 Capital Market Assumptions For
Major Asset Classes - Technical Appendix: Equity Expected Return Methodology,
AQR Alternative Thinking (2017).
Leng, R., Ward, P., Zhang, G., Tentes, A., and Mesomeris, S. (2019), Value Anatomy,
Deutsche Bank Signal Processing, 18 Feb 2019.
Leng, R. (2020), Invest In it Like You Own it, Deutsche Bank Quantcraft, 14 Sept
2020.
Natividade, C. (2022), Our Global Sentiment Indicator: 10-year anniversary,
Deutsche Bank Quantative Musing, 10 March 2022.
Rappaport, A. and Sirower, M. (1999), "Stock or Cash?: The Trade-Offs for Buyers
and Sellers in Mergers and Acquisitions", Harvard Business Review, November–
December 1999.
Ward, P., Shah, R., Tentes, A.r, Lakhani, K., Lock, D., Singh, A. and Mesomeris, S.
(2019), Building Fundamental Factors for Banks, Deutsche Bank Signal Processing,
08 Jan 2019.
Ziegler, A., M. Schroeder, A. Schulz, and R. Stehle (2007), Multifaktormodelle zur
Erklaerung deutscher Aktienrenditen: Eine empirische Analyse, Schmalenbachs
Zeitschrift fuerr betriebswirtschaftliche Forschung, 59, 355-389.
Page 36 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Appendix 1
Important Disclosures
*Other information available upon request
*Prices are current as of the end of the previous trading session unless otherwise indicated and are sourced from local
exchanges via Reuters, Bloomberg and other vendors . Other information is sourced from Deutsche Bank, subject companies,
and other sources. For further information regarding disclosures relevant to Deutsche Bank Research, please visit our global
disclosure look-up page on our website at https://research.db.com/Research/Disclosures/FICCDisclosures. Aside from within
this report, important risk and conflict disclosures can also be found at https://research.db.com/Research/Disclosures/
Disclaimer. Investors are strongly encouraged to review this information before investing.
Analyst Certification
The views expressed in this report accurately reflect the personal views of the undersigned lead analyst(s). In addition, the
undersigned lead analyst(s) has not and will not receive any compensation for providing a specific recommendation or view
in this report. Clayton Gillespie.
Deutsche Bank AG Page 37

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Additional Information
The information and opinions in this report were prepared by Deutsche Bank AG or one of its affiliates (collectively 'Deutsche
Bank'). Though the information herein is believed to be reliable and has been obtained from public sources believed to be
reliable, Deutsche Bank makes no representation as to its accuracy or completeness. Hyperlinks to third-party websites in this
report are provided for reader convenience only. Deutsche Bank neither endorses the content nor is responsible for the
accuracy or security controls of those websites.
If you use the services of Deutsche Bank in connection with a purchase or sale of a security that is discussed in this report, or
is included or discussed in another communication (oral or written) from a Deutsche Bank analyst, Deutsche Bank may act as
principal for its own account or as agent for another person.
Deutsche Bank may consider this report in deciding to trade as principal. It may also engage in transactions, for its own account
or with customers, in a manner inconsistent with the views taken in this research report. Others within Deutsche Bank,
including strategists, sales staff and other analysts, may take views that are inconsistent with those taken in this research
report. Deutsche Bank issues a variety of research products, including fundamental analysis, equity-linked analysis,
quantitative analysis and trade ideas. Recommendations contained in one type of communication may differ from
recommendations contained in others, whether as a result of differing time horizons, methodologies, perspectives or
otherwise. Deutsche Bank and/or its affiliates may also be holding debt or equity securities of the issuers it writes on. Analysts
are paid in part based on the profitability of Deutsche Bank AG and its affiliates, which includes investment banking, trading
and principal trading revenues.
Opinions, estimates and projections constitute the current judgment of the author as of the date of this report. They do not
necessarily reflect the opinions of Deutsche Bank and are subject to change without notice. Deutsche Bank provides liquidity
for buyers and sellers of securities issued by the companies it covers. Deutsche Bank research analysts sometimes have
shorter-term trade ideas that may be inconsistent with Deutsche Bank's existing longer-term ratings. Some trade ideas for
equities are listed as Catalyst Calls on the Research Website (https://research.db.com/Research/) , and can be found on the
general coverage list and also on the covered company’s page. A Catalyst Call represents a high-conviction belief by an analyst
that a stock will outperform or underperform the market and/or a specified sector over a time frame of no less than two weeks
and no more than three months. In addition to Catalyst Calls, analysts may occasionally discuss with our clients, and with
Deutsche Bank salespersons and traders, trading strategies or ideas that reference catalysts or events that may have a near-
term or medium-term impact on the market price of the securities discussed in this report, which impact may be directionally
counter to the analysts' current 12-month view of total return or investment return as described herein. Deutsche Bank has
no obligation to update, modify or amend this report or to otherwise notify a recipient thereof if an opinion, forecast or estimate
changes or becomes inaccurate. Coverage and the frequency of changes in market conditions and in both general and
company-specific economic prospects make it difficult to update research at defined intervals. Updates are at the sole
discretion of the coverage analyst or of the Research Department Management, and the majority of reports are published at
irregular intervals. This report is provided for informational purposes only and does not take into account the particular
investment objectives, financial situations, or needs of individual clients. It is not an offer or a solicitation of an offer to buy or
sell any financial instruments or to participate in any particular trading strategy. Target prices are inherently imprecise and a
product of the analyst’s judgment. The financial instruments discussed in this report may not be suitable for all investors, and
investors must make their own informed investment decisions. Prices and availability of financial instruments are subject to
change without notice, and investment transactions can lead to losses as a result of price fluctuations and other factors. If a
financial instrument is denominated in a currency other than an investor's currency, a change in exchange rates may adversely
affect the investment. Past performance is not necessarily indicative of future results. Performance calculations exclude
transaction costs, unless otherwise indicated. Unless otherwise indicated, prices are current as of the end of the previous
trading session and are sourced from local exchanges via Reuters, Bloomberg and other vendors. Data is also sourced from
Deutsche Bank, subject companies, and other parties.
The Deutsche Bank Research Department is independent of other business divisions of the Bank. Details regarding our
organizational arrangements and information barriers we have to prevent and avoid conflicts of interest with respect to our
research are available on our website (https://research.db.com/Research/) under Disclaimer.
Macroeconomic fluctuations often account for most of the risks associated with exposures to instruments that promise to pay
fixed or variable interest rates. For an investor who is long fixed-rate instruments (thus receiving these cash flows), increases
in interest rates naturally lift the discount factors applied to the expected cash flows and thus cause a loss. The longer the
maturity of a certain cash flow and the higher the move in the discount factor, the higher will be the loss. Upside surprises in
inflation, fiscal funding needs, and FX depreciation rates are among the most common adverse macroeconomic shocks to
receivers. But counterparty exposure, issuer creditworthiness, client segmentation, regulation (including changes in assets
holding limits for different types of investors), changes in tax policies, currency convertibility (which may constrain currency
conversion, repatriation of profits and/or liquidation of positions), and settlement issues related to local clearing houses are
also important risk factors. The sensitivity of fixed-income instruments to macroeconomic shocks may be mitigated by
indexing the contracted cash flows to inflation, to FX depreciation, or to specified interest rates – these are common in
emerging markets. The index fixings may – by construction – lag or mis-measure the actual move in the underlying variables
they are intended to track. The choice of the proper fixing (or metric) is particularly important in swaps markets, where floating
coupon rates (i.e., coupons indexed to a typically short-dated interest rate reference index) are exchanged for fixed coupons.
Funding in a currency that differs from the currency in which coupons are denominated carries FX risk. Options on swaps
(swaptions) the risks typical to options in addition to the risks related to rates movements.
Derivative transactions involve numerous risks including market, counterparty default and illiquidity risk. The appropriateness
Page 38 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
of these products for use by investors depends on the investors' own circumstances, including their tax position, their
regulatory environment and the nature of their other assets and liabilities; as such, investors should take expert legal and
financial advice before entering into any transaction similar to or inspired by the contents of this publication. The risk of loss
in futures trading and options, foreign or domestic, can be substantial. As a result of the high degree of leverage obtainable
in futures and options trading, losses may be incurred that are greater than the amount of funds initially deposited – up to
theoretically unlimited losses. Trading in options involves risk and is not suitable for all investors. Prior to buying or selling an
option, investors must review the 'Characteristics and Risks of Standardized Options”, at http://www.optionsclearing.com/
about/publications/character-risks.jsp. If you are unable to access the website, please contact your Deutsche Bank
representative for a copy of this important document.
Participants in foreign exchange transactions may incur risks arising from several factors, including the following: (i) exchange
rates can be volatile and are subject to large fluctuations; (ii) the value of currencies may be affected by numerous market
factors, including world and national economic, political and regulatory events, events in equity and debt markets and changes
in interest rates; and (iii) currencies may be subject to devaluation or government-imposed exchange controls, which could
affect the value of the currency. Investors in securities such as ADRs, whose values are affected by the currency of an
underlying security, effectively assume currency risk.
Unless governing law provides otherwise, all transactions should be executed through the Deutsche Bank entity in the
investor's home jurisdiction. Aside from within this report, important conflict disclosures can also be found at https://
research.db.com/Research/ on each company’s research page. Investors are strongly encouraged to review this information
before investing.
Deutsche Bank (which includes Deutsche Bank AG, its branches and affiliated companies) is not acting as a financial adviser,
consultant or fiduciary to you or any of your agents (collectively, “You” or “Your”) with respect to any information provided in
this report. Deutsche Bank does not provide investment, legal, tax or accounting advice, Deutsche Bank is not acting as your
impartial adviser, and does not express any opinion or recommendation whatsoever as to any strategies, products or any other
information presented in the materials. Information contained herein is being provided solely on the basis that the recipient
will make an independent assessment of the merits of any investment decision, and it does not constitute a recommendation
of, or express an opinion on, any product or service or any trading strategy.
The information presented is general in nature and is not directed to retirement accounts or any specific person or account type,
and is therefore provided to You on the express basis that it is not advice, and You may not rely upon it in making Your decision.
The information we provide is being directed only to persons we believe to be financially sophisticated, who are capable of
evaluating investment risks independently, both in general and with regard to particular transactions and investment
strategies, and who understand that Deutsche Bank has financial interests in the offering of its products and services. If this
is not the case, or if You are an IRA or other retail investor receiving this directly from us, we ask that you inform us immediately.
In July 2018, Deutsche Bank revised its rating system for short term ideas whereby the branding has been changed to Catalyst
Calls (“CC”) from SOLAR ideas; the rating categories for Catalyst Calls originated in the Americas region have been made
consistent with the categories used by Analysts globally; and the effective time period for CCs has been reduced from a
maximum of 180 days to 90 days.
United States: Approved and/or distributed by Deutsche Bank Securities Incorporated, a member of FINRA, NFA and SIPC.
Analysts located outside of the United States are employed by non-US affiliates that are not subject to FINRA regulations.
European Economic Area (exc. United Kingdom): Approved and/or distributed by Deutsche Bank AG, a joint stock
corporation with limited liability incorporated in the Federal Republic of Germany with its principal office in Frankfurt am Main.
Deutsche Bank AG is authorized under German Banking Law and is subject to supervision by the European Central Bank and
by BaFin, Germany’s Federal Financial Supervisory Authority.
United Kingdom: Approved and/or distributed by Deutsche Bank AG acting through its London Branch at Winchester House,
1 Great Winchester Street, London EC2N 2DB. Deutsche Bank AG in the United Kingdom is authorised by the Prudential
Regulation Authority and is subject to limited regulation by the Prudential Regulation Authority and Financial Conduct
Authority. Details about the extent of our authorisation and regulation are available on request.
Hong Kong SAR: Distributed by Deutsche Bank AG, Hong Kong Branch, except for any research content relating to futures
contracts within the meaning of the Hong Kong Securities and Futures Ordinance Cap. 571. Research reports on such futures
contracts are not intended for access by persons who are located, incorporated, constituted or resident in Hong Kong. The
author(s) of a research report may not be licensed to carry on regulated activities in Hong Kong, and if not licensed, do not hold
themselves out as being able to do so. The provisions set out above in the 'Additional Information' section shall apply to the
fullest extent permissible by local laws and regulations, including without limitation the Code of Conduct for Persons Licensed
or Registered with the Securities and Futures Commission. This report is intended for distribution only to 'professional
investors' as defined in Part 1 of Schedule of the SFO. This document must not be acted or relied on by persons who are not
professional investors. Any investment or investment activity to which this document relates is only available to professional
investors and will be engaged only with professional investors.
India: Prepared by Deutsche Equities India Private Limited (DEIPL) having CIN: U65990MH2002PTC137431 and registered
office at 14th Floor, The Capital, C-70, G Block, Bandra Kurla Complex, Mumbai (India) 400051. Tel: + 91 22 7180 4444. It is
registered by the Securities and Exchange Board of India (SEBI) as a Stock broker bearing registration no.: INZ000252437;
Deutsche Bank AG Page 39

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
Merchant Banker bearing SEBI Registration no.: INM000010833 and Research Analyst bearing SEBI Registration no.:
INH000001741. DEIPL’s Compliance / Grievance officer is Ms. Rashmi Poddar (Tel: +91 22 7180 4929, email ID:
complaints.deipl@db.com). Registration granted by SEBI and certification from NISM in no way guarantee performance of
DEIPL or provide any assurance of returns to investors. Investment in securities market are subject to market risks. Read all
the related documents carefully before investing. DEIPL may have received administrative warnings from the SEBI for
breaches of Indian regulations. Deutsche Bank and/or its affiliate(s) may have debt holdings or positions in the subject
company. With regard to information on associates, please refer to the “Shareholdings” section in the Annual Report at:
https://www.db.com/ir/en/annual-reports.htm.
Japan: Approved and/or distributed by Deutsche Securities Inc.(DSI). Registration number - Registered as a financial
instruments dealer by the Head of the Kanto Local Finance Bureau (Kinsho) No. 117. Member of associations: JSDA, Type II
Financial Instruments Firms Association and The Financial Futures Association of Japan. Commissions and risks involved in
stock transactions - for stock transactions, we charge stock commissions and consumption tax by multiplying the transaction
amount by the commission rate agreed with each customer. Stock transactions can lead to losses as a result of share price
fluctuations and other factors. Transactions in foreign stocks can lead to additional losses stemming from foreign exchange
fluctuations. We may also charge commissions and fees for certain categories of investment advice, products and services.
Recommended investment strategies, products and services carry the risk of losses to principal and other losses as a result
of changes in market and/or economic trends, and/or fluctuations in market value. Before deciding on the purchase of financial
products and/or services, customers should carefully read the relevant disclosures, prospectuses and other documentation.
'Moody's', 'Standard Poor's', and 'Fitch' mentioned in this report are not registered credit rating agencies in Japan unless
Japan or 'Nippon' is specifically designated in the name of the entity. Reports on Japanese listed companies not written by
analysts of DSI are written by Deutsche Bank Group's analysts with the coverage companies specified by DSI. Some of the
foreign securities stated on this report are not disclosed according to the Financial Instruments and Exchange Law of Japan.
Target prices set by Deutsche Bank's equity analysts are based on a 12-month forecast period..
Korea: Distributed by Deutsche Securities Korea Co.
South Africa: Deutsche Bank AG Johannesburg is incorporated in the Federal Republic of Germany (Branch Register Number
in South Africa: 1998/003298/10).
Singapore: This report is issued by Deutsche Bank AG, Singapore Branch (One Raffles Quay #18-00 South Tower Singapore
048583, 65 6423 8001), which may be contacted in respect of any matters arising from, or in connection with, this report.
Where this report is issued or promulgated by Deutsche Bank in Singapore to a person who is not an accredited investor, expert
investor or institutional investor (as defined in the applicable Singapore laws and regulations), they accept legal responsibility
to such person for its contents.
Taiwan: Information on securities/investments that trade in Taiwan is for your reference only. Readers should independently
evaluate investment risks and are solely responsible for their investment decisions. Deutsche Bank research may not be
distributed to the Taiwan public media or quoted or used by the Taiwan public media without written consent. Information on
securities/instruments that do not trade in Taiwan is for informational purposes only and is not to be construed as a
recommendation to trade in such securities/instruments. Deutsche Securities Asia Limited, Taipei Branch may not execute
transactions for clients in these securities/instruments.
Qatar: Deutsche Bank AG in the Qatar Financial Centre (registered no. 00032) is regulated by the Qatar Financial Centre
Regulatory Authority. Deutsche Bank AG - QFC Branch may undertake only the financial services activities that fall within the
scope of its existing QFCRA license. Its principal place of business in the QFC: Qatar Financial Centre, Tower, West Bay, Level
5, PO Box 14928, Doha, Qatar. This information has been distributed by Deutsche Bank AG. Related financial products or
services are only available only to Business Customers, as defined by the Qatar Financial Centre Regulatory Authority.
Russia: The information, interpretation and opinions submitted herein are not in the context of, and do not constitute, any
appraisal or evaluation activity requiring a license in the Russian Federation.
Kingdom of Saudi Arabia: Deutsche Securities Saudi Arabia (DSSA) is a closed joint stock company authorized by the Capital
Market Authority of the Kingdom of Saudi Arabia with a license number (No. 37-07073) to conduct the following business
activities: Dealing, Arranging, Advising, and Custody activities. DSSA registered office is Faisaliah Tower, 17th Floor, King
Fahad Road - Al Olaya District Riyadh, Kingdom of Saudi Arabia P.O. Box 301806.
United Arab Emirates: Deutsche Bank AG in the Dubai International Financial Centre (registered no. 00045) is regulated by
the Dubai Financial Services Authority. Deutsche Bank AG - DIFC Branch may only undertake the financial services activities
that fall within the scope of its existing DFSA license. Principal place of business in the DIFC: Dubai International Financial
Centre, The Gate Village, Building 5, PO Box 504902, Dubai, U.A.E. This information has been distributed by Deutsche Bank
AG. Related financial products or services are available only to Professional Clients, as defined by the Dubai Financial Services
Authority.
Australia and New Zealand: This research is intended only for 'wholesale clients' within the meaning of the Australian
Corporations Act and New Zealand Financial Advisors Act, respectively. Please refer to Australia-specific research disclosures
and related information at https://www.dbresearch.com/PROD/RPS_EN-PROD/PROD0000000000521304.xhtml . Where
research refers to any particular financial product recipients of the research should consider any product disclosure statement,
prospectus or other applicable disclosure document before making any decision about whether to acquire the product. In
Page 40 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
18 May 2023
Quantcraft
preparing this report, the primary analyst or an individual who assisted in the preparation of this report has likely been in contact
with the company that is the subject of this research for confirmation/clarification of data, facts, statements, permission to use
company-sourced material in the report, and/or site-visit attendance. Without prior approval from Research Management,
analysts may not accept from current or potential Banking clients the costs of travel, accommodations, or other expenses
incurred by analysts attending site visits, conferences, social events, and the like. Similarly, without prior approval from
Research Management and Anti-Bribery and Corruption (“ABC”) team, analysts may not accept perks or other items of value
for their personal use from issuers they cover.
Additional information relative to securities, other financial products or issuers discussed in this report is available upon
request. This report may not be reproduced, distributed or published without Deutsche Bank's prior written consent.
Backtested, hypothetical or simulated performance results have inherent limitations. Unlike an actual performance record
based on trading actual client portfolios, simulated results are achieved by means of the retroactive application of a backtested
model itself designed with the benefit of hindsight. Taking into account historical events the backtesting of performance also
differs from actual account performance because an actual investment strategy may be adjusted any time, for any reason,
including a response to material, economic or market factors. The backtested performance includes hypothetical results that
do not reflect the reinvestment of dividends and other earnings or the deduction of advisory fees, brokerage or other
commissions, and any other expenses that a client would have paid or actually paid. No representation is made that any trading
strategy or account will or is likely to achieve profits or losses similar to those shown. Alternative modeling techniques or
assumptions might produce significantly different results and prove to be more appropriate. Past hypothetical backtest results
are neither an indicator nor guarantee of future returns. Actual results will vary, perhaps materially, from the analysis.
The method for computing individual E,S,G and composite ESG scores set forth herein is a novel method developed by the
Research department within Deutsche Bank AG, computed using a systematic approach without human intervention.
Different data providers, market sectors and geographies approach ESG analysis and incorporate the findings in a variety of
ways. As such, the ESG scores referred to herein may differ from equivalent ratings developed and implemented by other ESG
data providers in the market and may also differ from equivalent ratings developed and implemented by other divisions within
the Deutsche Bank Group. Such ESG scores also differ from other ratings and rankings that have historically been applied in
research reports published by Deutsche Bank AG. Further, such ESG scores do not represent a formal or official view of
Deutsche Bank AG.
It should be noted that the decision to incorporate ESG factors into any investment strategy may inhibit the ability to participate
in certain investment opportunities that otherwise would be consistent with your investment objective and other principal
investment strategies. The returns on a portfolio consisting primarily of sustainable investments may be lower or higher than
portfolios where ESG factors, exclusions, or other sustainability issues are not considered, and the investment opportunities
available to such portfolios may differ. Companies may not necessarily meet high performance standards on all aspects of ESG
or sustainable investing issues; there is also no guarantee that any company will meet expectations in connection with
corporate responsibility, sustainability, and/or impact performance.
Copyright © 2023 Deutsche Bank AG
Deutsche Bank AG Page 41

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
David Folkerts-Landau
Group Chief Economist and Global Head of Research
|     | Pam Finelli |     | Steve Pollard |     | Jim Reid |     | Tim Rokossa |
| --- | ----------- | --- | ------------- | --- | -------- | --- | ----------- |
Global Chief Operating Officer  Global Head of Company Global Head of Head of Germany
Research Research and Sales Macro and Thematic Research Research
|     | Gerry Gallagher |     | Matthew Barnard |     | Peter Milliken |     | Debbie Jones |
| --- | --------------- | --- | --------------- | --- | -------------- | --- | ------------ |
Head of European Head of Americas Head of APAC Global Head of
Company Research Company Research Company Research Company Research ESG
|     | Sameer Goel |     | Francis Yared |     | George Saravelos |     | Peter Hooper |
| --- | ----------- | --- | ------------- | --- | ---------------- | --- | ------------ |
Global Head of EM & APAC Global Head of Rates Research Global Head of FX Research Vice-Chair of Research
Research
International Production Locations
Deutsche Bank AG Deutsche Bank AG Deutsche Bank AG Deutsche Securities Inc.
Deutsche Bank Place Equity Research Filiale Hongkong 2-11-1 Nagatacho
Level 16 Mainzer Landstrasse 11-17 International Commerce Centre, Sanno Park Tower
Corner of Hunter & Phillip Streets 60329 Frankfurt am Main 1 Austin Road West,Kowloon, Chiyoda-ku, Tokyo 100-6171
| Sydney, NSW 2000 |     | Germany |     | Hong Kong |     | Japan |     |
| ---------------- | --- | ------- | --- | --------- | --- | ----- | --- |
Australia Tel: (49) 69 910 00 Tel: (852) 2203 8888 Tel: (81) 3 5156 6000
Tel: (61) 2 8258 1234
| Deutsche Bank AG          |     | Deutsche Bank Securities Inc. |     |     |     |     |     |
| ------------------------- | --- | ----------------------------- | --- | --- | --- | --- | --- |
| 1 Great Winchester Street |     | The Deutsche Bank Center      |     |     |     |     |     |
| London EC2N 2EQ           |     | 1 Columbus Circle             |     |     |     |     |     |
| United Kingdom            |     | New York, NY 10019            |     |     |     |     |     |
| Tel: (44) 20 7545 8000    |     | Tel: (1) 212 250 2500         |     |     |     |     |     |