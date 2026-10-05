Deutsche Bank
Research
Europe Quantitative Strategy Date
Global 2 5 January 2023
Quantcraft
The End of the Tail
Ganchi Zhang, Ph.D.
This is the forty-fourth edition of our Quantcraft series. This periodical outlines new
Quantitative Strategist
trading and analytical models across different asset classes.
+44-20-754-53736
This report presents a framework for using vanilla put options to hedge against tail
risk. In particular, we cover its measurement, optimisation, and portfolio Research Team
Vrate Anand
construction.
Clayton Gillespie
Caio Natividade
n We specifically look at the carry and convexity components of individual Gianpaolo Tomasi
options and design utility functions that balance these two factors in order Ganchi Zhang
to choose the optimal structure. Blaz Zlicar
n We also investigate an alternative method for calculating option carry and
propose an empirical four-factor model for analysing the spot-vol dynamics
in prolonged tail stress scenarios.
n We suggest using a conditional hedging mechanism for delta hedging in
order to maximise tail protection and minimise loss, while also allowing for
cost-effective profit-taking.
n After extensive testing, we conclude that the proposed tail hedging
programs are flexible and effective for all-weather portfolio hedging and
can be applied in various market drawdown scenarios.
The authors of this report wish to acknowledge the invaluable contribution made by
Wai-Chung Ip, an employee of Evalueserve, a subsidiary of Deutsche Bank of
research support services, in the preparation of this report.
Deutsche Bank Securities Inc.
Note to U.S. investors: US regulators have not approved most foreign listed stock index futures and options for US investors.
Eligible investors may be able to get exposure through over-the-counter products. Deutsche Bank does and seeks to do
business with companies covered in its research reports. Thus, investors should be aware that the firm may have a conflict of
interest that could affect the objectivity of this report. Investors should consider this report as only a single factor in making
their investment decision. DISCLOSURES AND ANALYST CERTIFICATIONS ARE LOCATED IN APPENDIX 1.MCI (P)
097/10/2022.
77TT22ssee33rr00OOtt66kkwwooPPaa
TMG
60:25:61
3202/10/52
:no
detubirtsiD
Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
7T2se3r0Ot6kwoPa

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
Table Of Contents
1. Framework Design.........................................................3
1.1 Defining the utility function.........................................................................4
1.2 Modelling carry............................................................................................4
1.3 Modelling convexity.....................................................................................6
1.4 Conditional delta hedging..........................................................................10
2. Backtested Results.......................................................12
2.1 Ex-post valuation metrics..........................................................................12
2.2 Lambda optimisation.................................................................................12
2.3 Strategy performance................................................................................13
3. Conclusion....................................................................18
4. Appendices...................................................................19
Appendix A: Standard carry calculation..........................................................19
Appendix B: Alternative carry calculation........................................................20
5. Bibliography.................................................................21
Page 2 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
1. Framework Design
Tail risk hedging programmes using options have earned their place in institutional
portfolios thanks to their ability to preserve and redeploy capital at times of major
economic uncertainty. That said, optimal implementation is challenging for a
number of reasons:
n Carry cost is expensive. Investors need to strike the right balance between
'certainty' and 'bleed'; the more that one focusses on hedging certainty, by
maximising convexity and minimising basis risk, the more lenient one has
to be on carry costs.
n Timing is difficult. While it is widely agreed that trying to time the next crash
is futile, bleed-averse investors inadvertently favour tactical rather than
strategic implementation of tail hedge programmes. But path dependence
impacts the effectiveness of vanilla options in protecting against 'peak-to-
trough' drawdowns, as these events can occur at any time and over any
horizon. (Israelov, 2019). Path dependence often reduces the efficiency of
tactical programmes.
n Finding the right tenors and strikes is difficult. Short-dated puts are more
sensitive to time decay than long-dated puts, and they also benefit less from
spikes in implied volatility (Pande et al., 2019). On the other hand, they are
more reactive to market moves and therefore have a higher likelihood of
becoming in-the-money (ITM).
In this report, we revisit the long-standing challenge of hedging portfolio tail risk in
a systematic manner and propose a unified framework to address it. Using SPX puts
as an example, we explore the trade-off between 'carry' and 'convexity', and we
delve into the details of their measurement, optimisation, and portfolio
construction. Additionally, we introduce a conditional delta hedging strategy
designed to maximise optionality, minimise bleed, and take profit in a cost-effective
manner.
While we have primarily focused on SPX puts in this report, we believe that our
framework can be applied to other asset classes and serves the general purpose of
tail risk hedging. Unless otherwise noted, our asset pool consists of out-of-the-
money (OTM) puts with delta strikes between 10 delta and 40 delta and option
tenors from 3 months to 18 months. All positions are held over a three-month
period, so that the shortest contract matches the horizon of scenario shocks (three
months) 1. That said, the portfolio is tranched daily, which adds adaptivity 2. Other
additions, such as dynamic rebalancing, multi-market coverage and the inclusion
of spread options and pure volatility products will be considered in future research.
1 A tranche is a sub portfolio, the sum of which comprises the final portfolio. Tranches differ by their
rebalance dates. For example, we can create 65 sub-portfolios (tranches), each of which is rebalanced
one day apart from the others. This allows for daily adaptivity while also controlling for turnover and
maintaining the medium-term nature of the portfolio.
2 First, it serves as a mechanism to prevent long-dated options from becoming too far out-of-the-money
(OTM) as the market moves higher. Second, our carry calculation relies on an accurate estimate of future
realised volatility, which is easier to forecast over a three-month period. Third, the optimisation step is
greatly simplified because we fix the holding period. However, our framework can be customised to
accept a dynamic shortfall, which can be determined algorithmically or specified by the end investor.
Deutsche Bank Securities Inc. Page 3

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
1.1 Defining the utility function
To start, we define a utility function that captures the two most important aspects
of put options: carry and convexity. Carry refers to the expected cost of holding a put
option, while convexity refers to the profit and loss in a stress scenario where there
is a significant change in the underlying asset over a three-month period. For each
possible decision set, we evaluate two different utility functions:
n Ratio formulation: Utility minimise = - carry / convexity.
n Lambda formulation3: Utility maximise = λ carry + (1-λ) convexity.
In our opinion, both of these approaches have their own advantages. The Ratio
formulation allows for a direct optimisation of the carry-convexity trade-off, but it
can sometimes produce corner solutions. On the other hand, the Lambda
formulation produces more balanced optimisation results, but it requires the
calibration of the blending parameter λ. Now that we have defined the utility
function, we will outline how to model each element in the framework.
1.2 Modelling carry
The carry component appears when we decompose the P&L of a delta-hedged
option position4. That is, delta-hedged P&L = carry component + volatility impact,
where a standard formulation states that:
n Carry component = Gamma P&L + Theta P&L
n Vol impact = Vega P&L + Vanna P&L + Volga P&L
Under Black-Scholes assumptions, we can show that carry is proportional to the
difference between realised volatility (RV) and implied volatility (IV)5, scaled by the
option vega (see Appendix A: Standard carry calculation ). It is a well-known fact
that every asset class exhibits a volatility risk premium6, meaning that the implied
volatility of an asset tends to be higher than its realised volatility over time. This
means that when we hold a long option position, we usually experience a negative
carry. However, in situations where there is a significant increase in realised
volatility, such as during market disruptions, the sign may flip to positive.
1.2.1 Alternative carry calculation
It is well known that the standard formulation of carry has two major limitations.
Firstly, it requires specific assumptions about the underlying volatility dynamics
when performing ex-ante calculations. Secondly, it fails to take into account the
profit and loss transfers between the Gamma and Vega blocks 7, resulting in
overlapping sources of P&L (Daviaud and Mukhopadhyay, 2022). To resolve these
issues, Daviaud and Mukhopadhyay (2022) proposed an alternative formulation to
3 Both carry and convexity are z-score normalised, and the blending weight λ is between 0 and 1.
4 A delta-hedged option gives a position for which profitability is determined by volatility without
exposure to directional risk.
5 As Bennett (2014) argues, when considering the carry earned or lost when delta hedging an option, it
is the difference between the realised volatility (RV) and the implied volatility (IV) that is important. This
is because the Gamma of an option is proportional to 1/IV; therefore, if volatility doubles, the Gamma
is halved.
6 According to Ang et al. (2018), volatility risk premium (VRP) is the compensation that investors receive
for providing protection against market losses. It can be thought of as a type of insurance, and, as with
any insurance, the provider (underwriter) seeks a risk premium in return for taking on this risk.
7 According to Daviaud and Mukhopadhyay (2022), if the implied volatility (IV) suddenly increases, the
Page 4 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
decompose the delta-hedged P&L. In this new approach, carry is composed of a
Volatility premium term8and a Gamma covariance term 9(See Figure 1). We refer
readers to Appendix B: Alternative carry calculation for a review of this alternative
formulation.
Figure 1: Standard and alternative formulations for estimating carry
| Method |     |     | Standard |     |     | Alternative (Daviaud et al. '22) |     |     |
| ------ | --- | --- | -------- | --- | --- | -------------------------------- | --- | --- |
Carry component = Gamma P&L + Theta P&L Carry component = Volatility premium P&L + Gamma covariance P&L
Vol Impact = Vega P&L + Vanna P&L + Volga P&L Vol Impact = Vega P&L + dGamma P&L+ Residual drift P&L
Ex-post P&L Decomposition (cid:1499)(cid:2026)(cid:3047) (cid:3045) (cid:2026)(cid:2868)
|     |                                                                                                                                  |                                | (cid:2870)                                                   |                                                      |     | (cid:1842)(cid:428)(cid:1838)(cid:4670)(cid:2868)(cid:481)(cid:3047)(cid:4671)(cid:3404) | (cid:1872)(cid:1985) (cid:3397) (cid:2026)(cid:3047)          | (cid:3045) (cid:3398)(cid:2026)(cid:2868) |
| --- | -------------------------------------------------------------------------------------------------------------------------------- | ------------------------------ | ------------------------------------------------------------ | ---------------------------------------------------- | --- | ---------------------------------------------------------------------------------------- | ------------------------------------------------------------- | ----------------------------------------- |
|     |                                                                                                                                  |                                | (cid:2879)(cid:3045)(cid:3047)(cid:883)(cid:2034) (cid:1842) | (cid:2870) (cid:2870)                                |     |                                                                                          | (cid:884)                                                     |                                           |
|     | (cid:1842)(cid:428)(cid:1838)(cid:4670)(cid:3047)(cid:481)(cid:3047)(cid:2878)(cid:3031)(cid:3047)(cid:4671)(cid:3404)(cid:1857) |                                | (cid:2870) (cid:1856)(cid:1845)                              | (cid:3398)(cid:2026) (cid:1845) (cid:1856)(cid:1872) |     |                                                                                          |                                                               |                                           |
|     |                                                                                                                                  |                                | (cid:2870)(cid:884)(cid:2034)(cid:1845)                      | (cid:2870)                                           |     | (cid:1872)(cid:2025)                                                                     | (cid:1499) (cid:1856)(cid:1845)                               |                                           |
|     | (cid:2879)(cid:3045)(cid:3047)                                                                                                   | (cid:2034)(cid:1842)           | (cid:883)(cid:2034) (cid:1842)                               | (cid:2034) (cid:1842)                                |     | (cid:3397) (cid:1845)(cid:1872)(cid:1856)(cid:1857)(cid:1874)(cid:1985)                  | (cid:1845)(cid:1872)(cid:1856)(cid:1857)(cid:1874) (cid:2870) |                                           |
|     | (cid:3397)(cid:1857)                                                                                                             | (cid:1856)(cid:2026)(cid:3397) | (cid:2870)(cid:1856)(cid:2026) (cid:3397)                    | (cid:1856)(cid:1845)(cid:481)(cid:2026)              |     | (cid:884)                                                                                | (cid:1845)                                                    | (cid:1856)(cid:1873)                      |
|     |                                                                                                                                  | (cid:2034)(cid:2026)           | (cid:884)(cid:2034)(cid:1845)                                | (cid:2034)(cid:2026)(cid:2034)(cid:1845)             |     | (cid:2879)(cid:3045)(cid:3047)(cid:2026)(cid:3047)(cid:3397)(cid:2026)(cid:2868)         |                                                               |                                           |
1. Fully path dependent on price and volatility dynamics. 1. Less path dependen(cid:3397)t (cid:1857)but req u ir(cid:3047)e a(cid:2021)n(cid:3047) e(cid:2026)s(cid:3047)ti(cid:3398)ma(cid:2026)t(cid:2868)e o(cid:3397)f G(cid:1867)(cid:1872)a(cid:1860)m(cid:1857)m(cid:1870)(cid:1871)a covariance (Covariance
(cid:884) (cid:2026)
between Gamma and instantaneous realized variance).
Characteristics 2. P&L transfer is likely to occur between Gamma and Vega P&L. 2. Volatility premium (realised vol - implied vol) is directly observable.
3. This formulation disentangles the P&L transfers between Gamma and Vega
blocks.
(Constant Vega) Assume constant vol surface and vega term (Vol-Premium + Gamm-Cov) Release the assumption of constant vol surface
Ex-ante Carry Calculation
|     |     |                                                                                                                                                                                                                                                  |                                                                                                          |     | (cid:1831)(cid:3004)(cid:3028)(cid:3045) | (cid:3045) (cid:3052) (cid:4670)(cid:2868)(cid:481)(cid:3047) (cid:4671)    |                                                                                                                   |                                                               |
| --- | --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------- | --- | ---------------------------------------- | --------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
|     |     | (cid:1831)(cid:3004)(cid:3028) (cid:3045)(cid:3045) (cid:3052) (cid:1841)                                                                                                                                                                        | (cid:1868) (cid:1872)(cid:1861)(cid:1867) (cid:1866) (cid:4670) (cid:2868)(cid:481)(cid:3047) (cid:4671) |     |                                          | (cid:1841) (cid:1868) (cid:3045) (cid:1872) (cid:1861)(cid:1867) (cid:1866) |                                                                                                                   |                                                               |
|     |     | (cid:2868)                                                                                                                                                                                                                                       | (cid:3047) (cid:3045) (cid:3028) (cid:3047)(cid:3040)                                                    |     |                                          | (cid:1499) (cid:2026)(cid:3047) (cid:3397) (cid:2026) (cid:2868)            | (cid:3045) (cid:1872)(cid:2025)                                                                                   | (cid:1499) (cid:1856) (cid:1845)                              |
|     |     | (cid:3404) (cid:1874) (cid:3398)                                                                                                                                                                                                                 | (cid:1874) (cid:2026) (cid:3047) (cid:3398) (cid:2026) (cid:2868) (cid:481)(cid:3047)                    |     | (cid:3404)                               | (cid:1872) (cid:1985) (cid:2868) (cid:2026)                                 | (cid:3047) (cid:3398)(cid:2026)(cid:2868) (cid:3397) (cid:1845)(cid:1872)(cid:1856)(cid:1857)(cid:1874)(cid:1985) | (cid:1845)(cid:1872)(cid:1856)(cid:1857)(cid:1874) (cid:2870) |
|     |     | (cid:3398)(cid:1834)(cid:1877)(cid:1868)(cid:1867)(cid:1872)(cid:1860)(cid:1857)(cid:1872)(cid:1861)(cid:1855)(cid:1853)(cid:1864)(cid:1846)(cid:1870)(cid:1853)(cid:1856)(cid:1861)(cid:1866)(cid:1859)(cid:1829)(cid:1867)(cid:1871)(cid:1872) |                                                                                                          |     |                                          | (cid:884)                                                                   | (cid:884)                                                                                                         | (cid:1845) (cid:1856)(cid:1873)                               |
Source : Deutsche Bank Quantitative Strategy
(cid:3398)(cid:1834)(cid:1877)(cid:1868)(cid:1867)(cid:1872)(cid:1860)(cid:1857)(cid:1872)(cid:1861)(cid:1855)(cid:1853)(cid:1864)(cid:1846)(cid:1870)(cid:1853)(cid:1856)(cid:1861)(cid:1866)(cid:1859)(cid:1829)(cid:1867)(cid:1871)(cid:1872)
In Figure 2, we utilise both formulations to examine the ex-post carry profile of a
9-month at-the-money put option in two distinct periods: Normal (Sep 2019) and
Covid (Jan 2020). When examining the left chart, we see that the dynamics of the
carry components appear to be consistent between the standard and alternative
formulations during normal market conditions. However, when examining the
right-hand side, we observe that the carry component tends to be significantly
higher in the alternative formulation during a stress scenario.
Figure 2: Ex-post carry in two different periods – Normal (Sep '19) and Covid (Jan '20)
Normal (Sep '19) Covid (Jan '20)
2 400
0 350
-2 300
-4 250
-6 200
-8 150
-10 100
-12 50
-14 0
-50
| Standard | Alternative |     |     |     |     | Standard | Alternative |     |
| -------- | ----------- | --- | --- | --- | --- | -------- | ----------- | --- |
Source : Deutsche Bank Quantitative Strategy
vega term will record a gain. However, the increased IV also means that the threshold for the gamma
term to generate profits becomes higher, resulting in a worsening of the future profit and loss prospects
for that block.
8  This term is equal to the volatility premium times a scaling factor.
9  Gamma covariance is defined as the covariance between dollar Gamma and realised variance. It can
be thought of as a corrective term to disentangle the transfers between Gamma and Vega P&L.
Deutsche Bank Securities Inc. Page 5

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
1.2.2 Realised volatility modelling
HAR model
As we proceed to the ex-ante calculation of carry, it becomes apparent that both
formulations require reasonable forecasts of future realised volatility in order to be
(cid:3017)
effective. To do that, we apply a Heterogeneous Autoregressive (HAR) model (Corsi,
2009),10 aiming to forecast future realised volatility based on average historical where(cid:1877) (cid:3047)(cid:3404)(cid:2020)is (cid:3397)the(cid:3533) ave(cid:2038)r (cid:3013) a (cid:3284) g(cid:1877)(cid:3364)e (cid:3047) (cid:2879) va (cid:3013)(cid:3284) lu(cid:3397)e o(cid:2035)f (cid:3047) between
(cid:3036)(cid:2880)(cid:2869)
volatility11over different horizons. Compared to constant volatility models12, HAR- (cid:1877)(cid:3364)(cid:3047)(cid:2879)(cid:3013)(cid:3284) and (cid:1877)(cid:3047)
based forecasting models provide better accuracy, as evident in the lower (cid:1872)(cid:1853)(cid:1866)(cid:1856)(cid:1872)(cid:3398)(cid:1838)(cid:3036)(cid:481) (cid:1838)(cid:3036)(cid:1488)(cid:4670)(cid:883)(cid:1865)(cid:481)(cid:884)(cid:1865)(cid:481)(cid:885)(cid:1865)(cid:4671)
prediction error shown in Figure 3.
Figure 3: HAR-based models provide improved forecasting accuracy
0.09
r
o
r
r E 0.07
d
e
r 0.05
a
u
q
S 0.03
n
a
e
M 0.01
1 2 3 4 5 6 7 8 9 10 11 12
Forward month
HAR Constant Vol
Source : Deutsche Bank Quantitative Strategy
1.2.3 Ex-ante Gamma covariance
In order to calculate ex-ante carry using the alternative method, we need to know
the future path of the Gamma covariance, which represents the relationship
between dollar Gamma and realised variance. To estimate this value, we use a
calendar-based approach and examine the Gamma covariance of an option
contract with the same maturity and delta strike from three months ago, over the
past three-month period 13.
1.3 Modelling convexity
We now turn our attention to estimating convexity and making decisions based on
that. The goal here is to find the option that provides the maximum convexity
protection for a given tail stress scenario. As is common in stress testing, a tail stress
scenario can be either an instantaneous shock or a horizon shock (Cotoi and
Stamicar, 2017). Instantaneous stress tests apply shifts to spot changes without
taking into account the aging of the portfolio, meaning we do not consider the effect
of theta decay. In contrast, stress tests applied over a time horizon are more
10 The HAR model incorporates information over different interval sizes and models the long-memory
behaviour of volatility in a simple and parsimonious way (Corsi, 2009).
11 We compute the historical volatility using an exponentially weighted moving average (EWMA) with a
decay factor of 0.97. This is the default setting in the original J.P. Morgan RiskMetrics model
(Longerstaey and Spencer, 1996), equivalent to a 22-day half-life.
12 The simple constant volatility model assumes that the future realised volatility is the same as the current
historical volatility.
13 We apply a 21-day half-life decay to capture the most recent trend.
Page 6 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
realistic, since markets do not usually decline over a single day but rather over a
period of time. In this research, we will use the latter approach and define a
protractive tail stress scenario as a large shock (e.g. 20%) in the SPX over a three-
month horizon14. The resulting stress P&L using a Black–Scholes model is
represented as:
(1)
(cid:3046)(cid:3047)(cid:3045)(cid:3032)(cid:3046)(cid:3046)(cid:3032)(cid:3031) (cid:3046)(cid:3047)(cid:3045)(cid:3032)(cid:3046)(cid:3046)(cid:3032)(cid:3031)
(cid:1831)(cid:3004)(cid:3042)(cid:3041)(cid:3049)(cid:3032)(cid:3051)(cid:3036)(cid:3047)(cid:3052) (cid:1841)(cid:1868)(cid:1872)(cid:1861)(cid:1867)(cid:1866) (cid:2871)(cid:3040) (cid:3404)(cid:1828)(cid:1845)(cid:1842)(cid:1870)(cid:1861)(cid:1855)(cid:1857) (cid:1832)(cid:2868)(cid:481)(cid:3021)(cid:2879)(cid:2871)(cid:3040) (cid:481)(cid:2026)(cid:2868)(cid:481)(cid:3021)(cid:2879)(cid:2871)(cid:3040) (cid:3398)(cid:1828)(cid:1845)(cid:1842)(cid:1870)(cid:1861)(cid:1855)(cid:1857) (cid:1832)(cid:2868)(cid:481)(cid:3021)(cid:481)(cid:2026)(cid:2868)(cid:481)(cid:3021)
n F 0,T : forward price at the option maturity (T)
n σ 0,T : implied volatility at the option maturity (T)
n F 0,T-3mStressed: forward price at T-3m multiplied by (1- shock size)
n σ 0,T-3mStressed: stressed implied volatility at T-3m
At the selection date (t=0), all elements are evaluated. By altering the shock size, we
are able to create multiple scenarios.
Figure 4: Market-implied return distribution
0.004
0.0035
0.003
0.0025
0.002
5thpercentile
0.0015
0.001
0.0005
0
% % % % % % % % % % % % % % % % % % % % %
0 7 4 1 8 5 2 9 6 3 0 3 6 9 2 5 8 1 4 7 0
3 2 2 2 1 1 1 - - - 1 1 1 2 2 2 3
- - - - - - -
Returns
Source : Deutsche Bank Quantitative Strategy
Figure 4 shows the risk-neutral density for the S&P 500 over a three-month period.
As the chart demonstrates, on average, a 20% shock corresponds to the fifth
percentile of the market-implied return distribution.
1.3.1 Spot-vol dynamics
Linear approximation of implied volatility
In Equation 1, in order to calculate the ex-ante convexity, we need to estimate the dynamics (Derman and Miller, 2016)
stressed implied volatility , σ 0,T-3mstressed , after a three-month period for a given delta
Heuristic Spot-vol Dynamics
strike and maturity. This is a challenging task that requires assumptions about how
Sticky Strike
the implied volatility smile will change over time. Historically, various sticky
heuristics have been used to approximate the dynamics of the volatility surface Sticky Moneyness (cid:557)(cid:1845)(cid:481)(cid:1837) (cid:3404)(cid:557)(cid:2868)(cid:3398)(cid:2010)(cid:4666)(cid:1837)(cid:3398)(cid:1845)(cid:2868)(cid:4667)
using sticky strike, sticky moneyness, and sticky local volatility (Derman and Miller, Sticky Local Volatility (cid:557)(cid:1845)(cid:481)(cid:1837) (cid:3404)(cid:557)(cid:2868)(cid:3398)(cid:2010)(cid:4666)(cid:1837)(cid:3398)(cid:1845)(cid:4667)
2016). These approaches aim to provide a linear approximation of the volatility
(cid:557)(cid:1845)(cid:481)(cid:1837) (cid:3404)(cid:557)(cid:2868)(cid:3398)(cid:2010)(cid:4666)(cid:1837)(cid:3397)(cid:1845)(cid:3398)(cid:884)(cid:1845)(cid:2868)(cid:4667)
14 Since we include theta impacts in our calculation, the convexity P&L can become negative for a short
maturity option when that put option is likely to expire out-of-the-money. We exclude these options in
our analysis.
Deutsche Bank Securities Inc. Page 7

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
surface. However, we argue that these heuristics are strongly market dependent
and regime specific.
Figure 5 displays the three-month skew stickiness ratio 15(SSR) for the SPX, and it
shows that the volatility regime for the SPX is a combination of sticky strike and
sticky local volatility. We have found that the SSR ratio is higher during crisis periods
(when it is more closely aligned with sticky local vol) and lower during rally and
range-bound periods (when it is more closely aligned with sticky strike).
Figure 5: Skew stickiness ratio for SPX
2.5 2010 flash crash Volmageddon Covid
2
1.5
1
0.5
0
2005 2007 2009 2011 2013 2015 2017 2019 2021
Sticky Moneyness Sticky Strike Sticky Local Volatility
Source : Deutsche Bank Quantitative Strategy
1.3.2 Four-factor model
Since there is no single heuristic that accurately captures the dynamics between
the spot price and volatility, we have chosen to model this relationship using an
empirical four-factor model that includes:
n ATM vol: 50 delta IV
n Delta Skew16: (25 delta put IV- 25 delta call IV) / 50 delta IV
n Butterfly: (25 delta put IV+ 25 delta call IV) / 2 - 50 delta IV
n Term slope: 12m ATM IV -1m ATM IV
More specifically, we follow a three-step process to estimate the stress impact.
Step 1: We use an AR(1) model and include SPX returns (r) as the exogenous
15 Bergomi (2009) introduced a skew stickiness ratio to identify volatility regimes. It indicates the rate of
change in the ATM volatility predicted by skew and price return. SSR = 0 under sticky moneyness, SSR
= 1 under sticky strike and SSR = 2 under sticky local vol. The implementation detail of this ratio can be
found in Sepp (2012).
16 We normalise the Risk Reversal (RR) by the ATM vol to obtain a 'pure' measure of skew, as suggested
by Bennett (2014).
Page 8 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
variable to establish a relation between each factor and spot move 17.
(cid:3004)(cid:3042)(cid:3041)(cid:3049)(cid:3032)(cid:3051)(cid:3036)(cid:3047)(cid:3052) (cid:1841)(cid:1868)(cid:1872)(cid:1861)(cid:1867)(cid:1866)
(cid:1874)(cid:1867)(cid:1864)(cid:3028)(cid:3047)(cid:3040)(cid:481)(cid:3047)(cid:3404)(cid:2020)(cid:3049)(cid:3042)(cid:3039)(cid:3397)(cid:1853)(cid:3049)(cid:3042)(cid:3039)(cid:1874)(cid:1867)(cid:1864)(cid:3028)(cid:3047)(cid:3040)(cid:481)(cid:3047)(cid:2879)(cid:2869)(cid:3397)(cid:1854)(cid:3049)(cid:3042)(cid:3039)(cid:1870)(cid:3047)(cid:3397)(cid:1857)(cid:3049)(cid:3042)(cid:3039) (2)
(cid:1871)(cid:1863)(cid:1857)(cid:1875)(cid:3047)(cid:3404)(cid:2020)(cid:3046)(cid:3038)(cid:3032)(cid:3050)(cid:3397)(cid:1853)(cid:3046)(cid:3038)(cid:3032)(cid:3050)(cid:1871)(cid:1863)(cid:1857)(cid:1875)(cid:3047)(cid:2879)(cid:2869)(cid:3397)(cid:1854)(cid:3046)(cid:3038)(cid:3032)(cid:3050)(cid:1870)(cid:3047)(cid:3397)(cid:1857)(cid:3046)(cid:3038)(cid:3032)(cid:3050)
(cid:1858)(cid:1864)(cid:1877)(cid:3047)(cid:3404)(cid:2020)(cid:3033)(cid:3039)(cid:3052)(cid:3397)(cid:1853)(cid:3033)(cid:3039)(cid:3052)(cid:1858)(cid:1864)(cid:1877)(cid:3047)(cid:2879)(cid:2869)(cid:3397)(cid:1854)(cid:3033)(cid:3039)(cid:3052)(cid:1870)(cid:3047)(cid:3397)(cid:1857)(cid:3033)(cid:3039)(cid:3052)
(cid:1871)(cid:1864)(cid:1867)(cid:1868)(cid:1857)(cid:3047)(cid:3404)(cid:2020)(cid:3046)(cid:3039)(cid:3042)(cid:3043)(cid:3032)(cid:3397)(cid:1853)(cid:3046)(cid:3039)(cid:3042)(cid:3043)(cid:3032)(cid:1871)(cid:1864)(cid:1867)(cid:1868)(cid:1857)(cid:3047)(cid:2879)(cid:2869)(cid:3397)(cid:1854)(cid:3046)(cid:3039)(cid:3042)(cid:3043)(cid:3032)(cid:1870)(cid:3047)(cid:3397)(cid:1857)(cid:3046)(cid:3039)(cid:3042)(cid:3043)(cid:3032)
If we examine the regression coefficients for ATM vol, we can see that it generally
has a negative relationship with spot returns. If there is a negative shock to the spot
price, this will result in an increase in volatility.
Step 2: We model the delta vol in terms of different factors. This step estimates the
factor exposures of each delta vol18.
(cid:1871)(cid:1864)(cid:1867)(cid:1868)(cid:1857)(cid:3047) (cid:2020)(cid:3046)(cid:3039)(cid:3042)(cid:3043)(cid:3032) (cid:3046)(cid:3039)(cid:3042)(cid:3043)(cid:3032)(cid:1871)(cid:1864)(cid:1867)(cid:1868)(cid:1857)(cid:3047) (cid:2869) (cid:1854)(cid:3046)(cid:3039)(cid:3042)(cid:3043)(cid:3032) (cid:3047) (cid:3046)(cid:3039)(cid:3042)(cid:3043)(cid:3032) (3)
(cid:1874)(cid:1867)(cid:1864)(cid:3031)(cid:3032)(cid:3039)(cid:3047)(cid:3028)(cid:481)(cid:3047)(cid:3404)(cid:2020)(cid:3031)(cid:3032)(cid:3039)(cid:3047)(cid:3028)(cid:3397) (cid:1853)(cid:3031)(cid:3032)(cid:3039)(cid:3047)(cid:3028)(cid:1874)(cid:1867)(cid:1864)(cid:3028)(cid:3047)(cid:3040)(cid:481)(cid:3047)(cid:3397)(cid:1854)(cid:3031)(cid:3032)(cid:3039)(cid:3047)(cid:3028)(cid:1871)(cid:1863)(cid:1857)(cid:1875)(cid:3047)
(cid:3397)(cid:1855)(cid:3031)(cid:3032)(cid:3039)(cid:3047)(cid:3028)(cid:1858)(cid:1864)(cid:1877)(cid:3047)(cid:3397)(cid:1856)(cid:3031)(cid:3032)(cid:3039)(cid:3047)(cid:3028)(cid:1871)(cid:1864)(cid:1867)(cid:1868)(cid:1857)(cid:3047)(cid:3397) (cid:1857)(cid:3031)(cid:3032)(cid:3039)(cid:3047)(cid:3028)
The loading to each factor can vary significantly over time, as shown in Figure 6 .
Figure 6: Factor exposures of 4m 40 delta put IV
1.2
1
0.8
0.6
0.4
0.2
0
-0.2
-0.4
2005 2007 2009 2011 2013 2015 2017 2019 2021
ATM vol (L) Skew (L) Fly (R) Slope (R)
Source : Deutsche Bank Quantitative Strategy
Step 3: We apply a shock to the spot price and propagate it to the delta vol. We have
observed that the delta vol tends to increase after the shock to the spot price (Figure
7), and its percentage increase is lower when we are in the market downturn (Figure
8). Looking at Figure 8, we also observe that the shorter-maturity tenors tend to be
more sensitive to the spot shock.
17 We recognise that in order to ensure a sufficient number of samples, our four-factor model has been
calibrated using daily returns. This is based on the assumption that cross-sectional ranking will not
change. As an alternative, we propose gathering 60 sets of 3-month non-overlapping returns, with the
start date of each set being shifted by one day. By calibrating each set individually and averaging the
regression coefficients, we can match the 3-month holding frequency. However, this method may be
subject to more noise and estimation error due to the smaller number of data points.
18 The lookback widow is 125 days.
Deutsche Bank Securities Inc. Page 9

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
Figure 7: Shift in vol after a 20% shock (4m 40P) Figure 8: Pct. increase in vol after a 20% shock
0.8 1.4
0.7 1.2
0.6
1
0.5
0.8
0.4
0.6
0.3
0.2 0.4
0.1 0.2
0 0
2005 2007 2009 2011 2013 2015 2017 2019 2021 2005 2007 2009 2011 2013 2015 2017 2019 2021
4m 40P Shift after a 20% Shock 4m 40P 9m 40P 12m 40P
Source : Deutsche Bank Quantitative Strategy Source : Deutsche Bank Quantitative Strategy
1.4 Conditional delta hedging
Having defined how to choose the optimal option for our stress scenarios, we now
move on to the final step: delta hedging. Delta hedging practices typically focus on
cost minimisation (Whaley and Wilmott, 1997), alpha capture (Natividade et al.,
2017) or the maximisation of optionality. We favour the latter here, as it seeks a
balance between being unhedged when convexity is most needed and hedged
when it is not. Our conditional delta hedging mechanism is depicted schematically
in Figure 9. This approach allows us to adjust the level of hedge according to market
conditions, providing both cost efficiency and reactive protection. Depending on
the delta strike, we define five segments of hedging activity:
1. delta < 48 delta (OTM): We fully hedge our position;
2. 48 delta ≤ delta ≤ 52 delta (ITM): We partially hedge our position;
3. 52 delta < delta < 78 delta (ITM): We don't hedge our position;
4. 78 delta ≤ delta ≤ 82 delta (ITM): We partially hedge our position;
5. delta > 82 delta (deep ITM): We fully hedge our position for profit taking.
Note that for delta strikes that are close to the kick-in (delta = 50 delta) and kick-out
19(delta = 80 delta) points, we apply a sigmoid function to smooth out the
transition20.
19 Kick-out point is a user defined threshold for profit taking.
20 The delta references were chosen based on intuition.
Page 10 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
Figure 9: Conditional delta hedging mechanism
1.4
OTM ITM
a
tle 1.2
D
la
n 1 Partially hedged
ig
irO0.8
/
a
tle D 0.6 Fully hedged Fully hedged
la
n o0.4 (profittaking)
itid
Fully unhedged
n o0.2
C
0
10 13 15 18 21 24 26 29 32 35 37 40 43 45 48 51 54 56 59 62 65 67 70 73 75 78 81 84 86 89 92 95 97100
Strike (delta)
Source : Deutsche Bank Quantitative Strategy
Figure 10 shows the performance 21of a 1y 25 delta put strategy when comparing
monthly returns to the S&P 500 under various hedging scenarios 22. As the chart
illustrates, our conditional hedging approach provides convexity at the left tail,
while also preserving crisis gains more effectively during market recovery periods
due to the ability of conditional delta hedging to lock in most of the gains.
Figure 10: Hedging performance at the tails
7%
5%
s
n
r u 3%
t
e
r y 1%
g
e
t -1%
a
r
t
S -3%
-5%
-15%-13%-10% -8% -5% -3% -1% 2% 4% 7% 9% 12% 14%
Spot shock
Unhedged Fully hedged Conditionally hedged
Source : Deutsche Bank Quantitative Strategy
21 For the purpose of visualisation, we have used a second-order polynomial that is suitable for plotting
the monthly strategy returns.
22 Every day, we buy a 1y 25 delta put option with 1/180 of total notional and hold each position for 9
months.
Deutsche Bank Securities Inc. Page 11

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
2. Backtested Results
In the following section, we conduct a series of backtests using our proposed tail
risk hedging framework.
2.1 Ex-post valuation metrics
In order to evaluate the effectiveness of various strategies, we have applied two
performance metrics to our backtests, including:
n Ex-post convexity/carry: We calculate the ratio of ex-post convexity to ex-
post carry, where ex-post convexity is the average annualised strategy
returns when SPX returns are less than the 10th percentile, and ex-post
carry is the average annualised strategy returns when SPX returns are
greater than the 10th percentile.
n Payoff ratio: We calculate the ratio between average positive strategy
returns and average negative strategy returns.
Note that we use biweekly returns23and compute the absolute value of each ratio.
A larger score indicates better performance of the strategy. During the backtests,
we select positions on a daily basis from January 2006 to September 2022,
targeting a constant notional investment in our option portfolio over time.
Additionally, we apply a cost spread on each position based on the option tenor, as
defined in Figure 11.
Figure 11: Cost spread for SPX options
SPX Option Tenor SPX Option Type SPX Option Cost Spread
0 to 4 months Monthly expiries OptionVega * max (20%, 0.8 * OptionIV)
5 to 9 months Monthly expiries OptionVega * max (25%, 1.0 * OptionIV)
9 to 18 months Quarterly expiries OptionVega * max (30%, 1.2 * OptionIV)
Source : Deutsche Bank Quantitative Strategy
2.2 Lambda optimisation
As previously mentioned in Section 1.1 Defining the utility function, the Lambda
utility function allows for complete flexibility in determining the balance between
carry and convexity, but requires the calibration of the blending parameter λ. In this
section, we discuss two different approaches for determining its value:
n Constant Lambda: We determine the optimal Lambda value based on the
ex-post convexity/carry ratio. As depicted in Figure 12, the ex-post strategy
profile for different values of Lambda exhibits an "efficient frontier" on
which there is a point with the maximum ex-post convexity/carry ratio.
23 We do not need to restrict ourselves to a 3-month interval when analysing ex-post utilities and features
such as ex-post convexity/carry. Even though the holding period is set at 3 months, the delta hedging
mechanism is structured in a way that it will already take profits before the end of the holding period.
For the S&P 500 index, the longest period of consecutive declines typically lasts for approximately two
weeks.
Page 12 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
n Regime Lambda: We set Lambda to be regime dependent, such that its
value depends on the level of our global sentiment indicator (GSI)24. In other
words, λ = 1- GSI/100. When GSI is high, we assign more weight to
convexity, and when GSI is low, we assign more weight to carry.
Figure 12: Ex-post convexity and carry profile
1.4%
y 1.2%
t ix (cid:644)= 0.55
e 1.0%
v
n (cid:644)= 0.72
o c 0.8%
t
s
o 0.6%
p
-
x
e 0.4%
0.2%
-0.25% -0.20% -0.15% -0.10%
ex-post carry
Alternative Standard
Source : Deutsche Bank Quantitative Strategy
2.3 Strategy performance
To evaluate the effectiveness of using alternative carry calculations, we first
conduct a strategy backtest that only maximises carry and ignores convexity. As
shown in Figure 13, we find that alternative carry calculations have a higher ex-post
convexity/carry ratio, meaning that they incur a lower cost for the same amount of
convexity gained.
Figure 13: Annualised ex-post carry and convexity when only maximising carry
16
14
12
10
8
6
4
2
0
-2
-4
ex-post convexity (%) ex-post carry (%) Ratio
Alternative Standard
Source : Deutsche Bank Quantitative Strategy
24 To gauge the current state of market sentiment, Chen and Natividade (2012) introduced Deutsche
Bank's Global Sentiment Indicator (GSI). It aims to adapt quickly to turbulent periods by aggregating
11 barometers of risk across asset classes, and is bounded between 0 and 100. A high GSI value
indicates a high-risk regime, available on Bloomberg as DBCAGSII Index.
Deutsche Bank Securities Inc. Page 13

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
Next, we incorporate the convexity component and optimise the utility function
using both the Ratio and Lambda formulations. In Figure 14, we observe that:
When using the Ratio formulation, the standard carry calculation leads to
n
a better ex-post convexity/carry ratio, compared to the alternative method.
n Regime-dependent Lambda formulation seems to generate a much higher
ex-post convexity and payoff ratio when using an alternative carry
calculation.
Figure 14: Comparing proposed tail-risk hedging strategies
|     |     | Alternative |     |     | Standard |     |
| --- | --- | ----------- | --- | --- | -------- | --- |
Ratio Lambda (Regime) Lambda (Constant) Ratio Lambda (Regime) Lambda (Constant)
| ex-post convexity       | 30.2% | 32.2% | 29.5% | 27.2% | 25.9% | 26.6% |
| ----------------------- | ----- | ----- | ----- | ----- | ----- | ----- |
| ex-post carry           | -5.2% | -5.2% | -4.8% | -4.2% | -4.7% | -4.4% |
| ex-post convexity/carry | 5.8   | 6.3   | 6.1   | 6.4   | 5.5   | 6.1   |
| Payoff ratio            | 2.2   | 2.2   | 2.2   | 1.8   | 1.7   | 1.8   |
Source : Deutsche Bank Quantitative Strategy
Figure 15 displays the performance statistics for two commonly used portfolio
hedgers - 1m and 1y 25 delta puts25– with different delta hedging programs. We
observe that:
n Despite the significant reduction in carry cost, the ex-post convexity/carry
ratio decreases as we transition from a delta unhedged to a fully delta-
hedged portfolio.
Options with a short-dated tenor tend to have a higher payoff ratio, largely
n
due to their smaller average loss.
| n Conditional  | delta  hedging  | programs  strike  | a  balance  between  | the  |     |     |
| -------------- | --------------- | ----------------- | -------------------- | ---- | --- | --- |
convexity and carry profiles.
Figure 15: Comparing traditional tail-risk hedging strategies
|     |     | 1y 25 delta |     |     | 1m 25 delta |     |
| --- | --- | ----------- | --- | --- | ----------- | --- |
Unhedged Conditionally hedged Fully hedged Unhedged Conditionally hedged Fully hedged
| ex-post convexity       | 57.2% | 15.6% | 8.3%  | 38.7% | 14.8% | 5.2%  |
| ----------------------- | ----- | ----- | ----- | ----- | ----- | ----- |
| ex-post carry           | -9.3% | -2.6% | -1.6% | -6.5% | -2.9% | -1.7% |
| ex-post convexity/carry | 6.1   | 5.9   | 5.0   | 6.0   | 5.1   | 3.0   |
| Payoff ratio            | 1.5   | 1.6   | 1.5   | 3.1   | 3.0   | 1.9   |
Source : Deutsche Bank Quantitative Strategy
Figure 16 illustrates the average annualised returns of different strategies across
various buckets of the SPX return distribution. It can be seen that, although the 1-
year 25 delta put has a favourable ex-post convexity/carry ratio, it tends to incur
significant losses when the SPX is in a market rally phase.
25 We buy puts on a daily basis with equal notional amounts. We then hold positions until maturity for 1m
options, and close the positions after 9 months for 1y options.
| Page 14 |     |     |     |     | Deutsche Bank Securities Inc. |     |
| ------- | --- | --- | --- | --- | ----------------------------- | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
Figure 16: Average strategy returns across various buckets of the SPX return
distribution
80%
s
n
ru 60%
te
r y 40%
g e
ta 20%
rts
0%
 d
e
s-20% ila
u n-40%
n
A-60%
| 5 10 15 | 20 25 30 35 | 40 45 50 55 | 60 65 70 75 | 80 85 90 95 100 |
| ------- | ----------- | ----------- | ----------- | --------------- |
percentile of SPX biweekly returns
| Alternative (Ratio)         |     | Standard (Ratio)         |     |     |
| --------------------------- | --- | ------------------------ | --- | --- |
| Alternative (Regime Lambda) |     | Standard (Regime Lambda) |     |     |
| 1y 25D (unhedged)           |     | 1m 25D (unhedged)        |     |     |
Source : Deutsche Bank Quantitative Strategy
In Figure 17, we calculate the average optimal delta strike and tenor, and investigate
what type of put option is likely to be selected by each method. As we can see from
the chart,
n Alternative carry calculations tend to select put options with higher delta
strikes, likely due to the fact that they take into account the option smile,
while the standard approach assumes a flat implied volatility surface.
n The regime-dependent Lambda formulation tends to choose put options
with shorter tenors, which highlights that regime-based approaches tend
to look for options with higher Gamma, and thus adapt more quickly to
market changes.
Figure 17: Selected optimal delta strike and tenor by different strategies
10.0 Standard
Alternative
9.5
(Ratio)
| 9.0 |     |     |     | (Constant) |
| --- | --- | --- | --- | ---------- |
)h
8.5
t
| n 8.0 |     | Standard   |     |              |
| ----- | --- | ---------- | --- | ------------ |
| o     |     |            |     | Alternative  |
| m 7.5 |     | (Constant) |     |              |
| ( r   |     |            |     | (Ratio)      |
o 7.0
n
| e 6.5 | Standard  |              |     |     |
| ----- | --------- | ------------ | --- | --- |
| T     |           | Alternative  |     |     |
| 6.0   | (Regime)  |              |     |     |
| 5.5   |           | (Regime)     |     |     |
5.0
| 25  | 30  | 35  | 40  | 45  |
| --- | --- | --- | --- | --- |
Delta Strike (D)
Source : Deutsche Bank Quantitative Strategy
Deutsche Bank Securities Inc. Page 15

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
Figure 18 illustrates the average optimal delta strike and tenor over time, with the
color bar indicating the range of delta strikes from 10 delta put to 40 delta put. It
seems that the optimal tenor changes significantly over time, and standard carry
calculations tend to choose deep OTM puts more frequently compared to
alternative carry calculations.
Figure 18: Selected optimal delta strike and tenor over time
Source : Deutsche Bank Quantitative Strategy
Figure 19 illustrates historical cumulative returns for various strategies. If we
examine the left side of the figure, we can see that over the long term, long put
strategies tend to incur losses due to their carry costs. However, during market
downturns, these strategies may provide a significant payout. If we focus on the
right side of Figure 19, which represents the period between 2020 and 2022, we
observe that traditional put buying programs with long tenors seemed to do well
during the Covid crash, but they significantly underperformed in 2022 compared to
short tenors26. This emphasises the importance of being able to adapt to different
market conditions, and we have found that using a regime lambda formulation has
shown good performance in various market conditions.
26 As noted in Anand et al. (2022), the underperformance of traditional put strategies in 2022 may be linked
to a decrease in skew and a disruption in the relationship between the spot price and volatility.
Page 16 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
Figure 19: Cumulative portfolio returns
1300 2006-2022 1180 2020-2022
1200
1130
1100
1080
1000
1030
900
800 980
700 930
600 880
01/2006 01/2009 01/2012 01/2015 01/2018 01/2021 12/2019 05/2020 10/2020 03/2021 08/2021 01/2022 06/2022
Alternative (Ratio) Standard (Ratio) Alternative (Ratio) Standard (Ratio)
Alternative (Regime Lambda) Standard (Regime Lambda) Alternative (Regime Lambda) Standard (Regime Lambda)
1y 25D (unhedged) 1m 25D (unhedged) 1y 25D (unhedged) 1m 25D (unhedged)
Source : Deutsche Bank Quantitative Strategy
By setting the pricing grid with delta strikes ranging from 10 delta to 40 delta and
option tenors from 3 months to 18 months, we can visualise our utility function
(Section 1.1 Defining the utility function) under different market conditions. Figure
20 illustrates the contour plot of utility values during two distinct periods: the
Normal (Early '19) and Covid (Early '20) periods, with global optima highlighted in
red, which demonstrates that the regime-dependent Lambda formulation tends to
favour put options with shorter tenors during the normal period, while the Ratio
formulation tends to select put options with longer tenors during the stress period.
Figure 20: Contour plot of utility values during Normal (Early '19) and Covid (Early '20) periods
September 2019 March 2020
Source : Deutsche Bank Quantitative Strategy
Overall, we have found strong evidence that alternative carry calculations result in
a better carry profile compared to standard carry calculations, and using regime
adaptive utility functions can achieve good performance in a variety of market
conditions.
Deutsche Bank Securities Inc. Page 17

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
3. Conclusion
This report presents a unified framework for tail risk hedging using vanilla put
options, covering its measurement, optimisation, and portfolio construction.
Specifically, we examine the carry and convexity components of the put options
and design utility functions that optimise the carry-convexity trade-off.
Upon examining option carry, we identify that the standard calculation has
limitations in terms of its dependence on specific assumptions about the
underlying price and volatility dynamics, as well as its inability to consider P&L
transfers between the Gamma and Vega blocks. In light of these limitations, we
investigate the alternative formulation for decomposing the delta-hedged P&L.
In modeling the convexity component, we consider its value by calculating the
impact of a prolonged tail stress scenario. In order to establish spot-volatility
dynamics, we propose an empirical four-factor model without explicitly making
assumptions about the underlying heuristics.
When it comes to delta hedging, we consider a conditional hedging mechanism
that is designed to maximise tail protection, minimise bleed, and take profit in a
cost-effective manner. We argue that this approach provides convexity at the left
tail while preserving crisis gains more effectively.
After conducting extensive backtests, we have determined that our proposed tail
hedging programmes are highly flexible and strike the right balance between carry
and convexity. Our findings also suggest that these approaches are suitable for use
in all-weather portfolio hedging and can be applied in various market drawdown
scenarios.
Page 18 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
4. Appendices
Appendix A: Standard carry calculation
Here, we derive the standard formula for carry calculation.
Using the Black-Scholes equation and put-call parity, we can show that the delta
hedged put P&L from t to t+Δt is computed as:
We know that
(cid:883) (cid:2870)
(cid:1842)(cid:428)(cid:1838)(cid:3047)(cid:483)(cid:3047)(cid:2878)(cid:959)(cid:3047) (cid:3404) (cid:1985) (cid:1986)(cid:1845) (cid:3397)(cid:2016)(cid:1986)(cid:1872)
(cid:884) (cid:2870) (cid:2870)
(cid:1874) (cid:3404) (cid:1845) (cid:2026)(cid:1986)(cid:1872)(cid:1985)
(cid:883) (cid:2870) (cid:883) (cid:1986)(cid:1845) (cid:883) (cid:2870) (cid:2870)
(cid:3404) (cid:1985)(cid:1845) (cid:1986)(cid:1872)(cid:3398) (cid:2026) (cid:1845) (cid:1985)(cid:1986)(cid:1872) (cid:883) (cid:2870) (cid:2870)
(cid:884) (cid:1986)(cid:1872) (cid:1845) (cid:884) (cid:2016) (cid:3406) (cid:3398) (cid:2026) (cid:1845) (cid:1985)
(cid:884)
(cid:883) (cid:2870) (cid:2870) (cid:883) (cid:2870) (cid:2870)
(cid:3404) (cid:1985)(cid:1845) (cid:2026)(cid:3019)(cid:1986)(cid:1872)(cid:3398) (cid:2026) (cid:1845) (cid:1985)(cid:1986)(cid:1872)
(cid:884) (cid:884)
(cid:883) (cid:2870)
(cid:3404) (cid:1985)(cid:1845) (cid:2026)(cid:3019) (cid:3397)(cid:2026) (cid:2026)(cid:3019) (cid:3398)(cid:2026) (cid:1986)(cid:1872)
(cid:884)
where v is Vega, θ is Theta, Γ is Gamma, S is spot, σ is realised volatility and σ is
R
implied volatility. If we assume σ is similar to σ, such that (σ +σ)≈2σ, we get
R R
(cid:2870)
(cid:1842)(cid:428)(cid:1838)(cid:3047)(cid:483)(cid:3047)(cid:2878)(cid:959)(cid:3047) (cid:3404) (cid:1985)(cid:1845) (cid:2026) (cid:2026)(cid:3019) (cid:3398)(cid:2026) (cid:1986)(cid:1872) (cid:3404) (cid:1874) (cid:2026)(cid:3019) (cid:3398)(cid:2026)
and,
(cid:1842)(cid:428)(cid:1838)(cid:2868)(cid:483)(cid:3047) (cid:3404) (cid:1842)(cid:428)(cid:1838)(cid:882)(cid:483)(cid:3021) (cid:3398)(cid:1842)(cid:428)(cid:1838)(cid:3047)(cid:483)(cid:1846) (cid:3404) (cid:4666)(cid:1874)(cid:2868)(cid:3398)(cid:1874)(cid:3047)(cid:4667) (cid:2026)(cid:3019) (cid:3398)(cid:2026)
In practice, we often assume a flat implied volatility surface such that σ = σ .
ATM
Deutsche Bank Securities Inc. Page 19

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
Appendix B: Alternative carry calculation
Daviaud and Mukhopadhyay (2022) proposed an alternative formulation to
decompose the P&L of a delta-hedged options portfolio between trade inception (t
= 0) and an arbitrary time t.
If we only focus on the carry component and set t = 0. For any t in (0,T) we have: Note now that for any functions f,g,
(cid:3047)
(cid:883)
(cid:3505)(cid:1858) (cid:1873) (cid:1859) (cid:1873) (cid:1856)(cid:1873)
(cid:1831)(cid:3004)(cid:3028)(cid:3045)(cid:3045)(cid:3052) (cid:4670)(cid:2868)(cid:481)(cid:3047)(cid:4671) (cid:1872) (cid:2868)
(cid:1841)(cid:1868)(cid:1872)(cid:1861)(cid:1867)(cid:1866) (cid:3047)
(cid:3047) (cid:883)
(cid:883) (cid:1499) (cid:1856) (cid:1845) (cid:2870) (cid:3404)(cid:1858)(cid:1859)(cid:1191) (cid:1191)(cid:3397) (cid:3505) (cid:1858) (cid:1873) (cid:3398)(cid:1858)(cid:1191) (cid:1859) (cid:1873) (cid:3398)(cid:1859)(cid:1191) (cid:1856)(cid:1873)
(cid:3404) (cid:3505) (cid:542) (cid:2870) (cid:3398)(cid:2026)(cid:2868)(cid:1856)(cid:1873) (cid:1872) (cid:2868)
|     | (cid:884) (cid:2868)           | (cid:1845)                       |                                         |                       |                       |                                                      |                                 |                                                              |
| --- | ------------------------------ | -------------------------------- | --------------------------------------- | --------------------- | --------------------- | ---------------------------------------------------- | ------------------------------- | ------------------------------------------------------------ |
|     |                                | (cid:3047)                       | (cid:3047)                              |                       |                       |                                                      |                                 |                                                              |
|     | (cid:883)                      | (cid:1499)(cid:1856) (cid:1845)  | (cid:883) (cid:2870)                    | (cid:1499)            |                       |                                                      |                                 |                                                              |
|     | (cid:3404) (cid:3505)(cid:542) | (cid:2870) (cid:3398)            | (cid:2026)(cid:2868)(cid:3505)(cid:542) | (cid:1856)(cid:1873)  |                       |                                                      |                                 |                                                              |
|     | (cid:884) (cid:2868)           | (cid:1845)                       | (cid:884) (cid:2868)                    |                       |                       |                                                      |                                 |                                                              |
|     |                                | (cid:3047)                       |                                         | (cid:3047)            |                       |                                                      |                                 | (cid:3047)                                                   |
|     | (cid:883)                      | (cid:883) (cid:1499) (cid:1856)  | (cid:1845)                              | (cid:883)             | (cid:1499) (cid:1499) | (cid:1856) (cid:1845) (cid:1856) (cid:1845)          | (cid:883)                       | (cid:2870) (cid:1499)                                        |
|     | (cid:3404) (cid:1872)          | (cid:542) (cid:3505) (cid:2870)  | (cid:1856)(cid:1873)(cid:3397)          | (cid:3505) (cid:542)  | (cid:3398)(cid:542)   | (cid:2870) (cid:3398) (cid:2870)                     | (cid:1856)(cid:1873) (cid:3398) | (cid:2026)(cid:2868)(cid:3505)(cid:542) (cid:1856)(cid:1873) |
|     | (cid:884)                      | (cid:1872) (cid:2868) (cid:1845) | (cid:1856)(cid:1873)                    | (cid:1872) (cid:2868) | (cid:1845)            | (cid:1856)(cid:1873) (cid:1845) (cid:1856)(cid:1873) | (cid:884)                       | (cid:2868)                                                   |
(cid:3045)
|     |                                | (cid:1499)(cid:2026)(cid:3047) (cid:3397)(cid:2026)(cid:2868) | (cid:3045)                                          | (cid:1872)(cid:2025) | (cid:1499)                                                    | (cid:1856) (cid:1845)                                         |     |     |
| --- | ------------------------------ | ------------------------------------------------------------- | --------------------------------------------------- | -------------------- | ------------------------------------------------------------- | ------------------------------------------------------------- | --- | --- |
|     | (cid:1872)(cid:1985)(cid:2868) |                                                               | (cid:2026)(cid:3047) (cid:3398)(cid:2026)(cid:2868) |                      |                                                               |                                                               |     |     |
|     | (cid:3404)                     |                                                               |                                                     | (cid:3397)           | (cid:1845)(cid:1872)(cid:1856)(cid:1857)(cid:1874) (cid:1985) | (cid:1845)(cid:1872)(cid:1856)(cid:1857)(cid:1874) (cid:2870) |     |     |
|     |                                | (cid:884)                                                     |                                                     | (cid:884)            |                                                               | (cid:1845) (cid:1856)(cid:1873)                               |     |     |
where Γ* = e-rtS2Γ is the discounted dollar gamma, σrt is the realised volatility at time
t, σ  is the option implied volatility at inception, ρ is the sample correlation between
0
the discounted dollar Gamma and the instantaneous realised variance, and the
| expected value of Γ* (Γ* |     |     | ) is equal to v |     | /(σ T) at t= 0, where v |     |  is option vega. |     |
| ------------------------ | --- | --- | --------------- | --- | ----------------------- | --- | ---------------- | --- |
|                          |     |     | 0               |     | 0 0                     |     | 0                |     |
As we can see from the equation, this carry calculation consists of two components
–  Volatility premium and Gamma covariance. The first term is equal to the volatility
premium times a scaling factor, while the second term is equal to the sample
covariance between the discounted dollar Gamma and the instantaneous realised
variance.
Page 20 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
5. Bibliography
Ang, I., Israelov, R., Sullivan, R. and Tummala, H. (2018) "Understanding the
Volatility Risk Premium," AQR.
Anand, V., Gillespie, C., Natividade, C., Tomasi, G., Zhang, G. and Zlicar, B. (2022)
"Global Factor Monitor: Defensive Strategies in 2022," Deutsche Bank Research.
Bennett, C. (2014) "Volatility Trading: Trading Volatility, Correlation, Term Structure
and Skew."
Bergomi, L. (2009) "Smile Dynamics IV," RISK, 94-100.
Chen, K. and Natividade, C. (2012) "Switching Styles," Deutsche Bank Research.
Corsi, F. (2009) "A Simple Approximate Long-Memory Model of Realized Volatility,"
Journal of Financial Econometrics, 7, 174–196.
Cotoi, I. and Stamicar, R. (2017) "Stress Testing Best Practices," Axioma In-Practice
Series.
Daviaud, O. and Mukhopadhyay, A. (2022) "Linking the Performance of Vanilla
Options to the Volatility Premium," Available at SSRN: https://ssrn.com/
abstract=3921076.
Derman, E. and Miller, M. B. (2016) "The Volatility Smile," Wiley.
Israelov, R. (2019) "Pathetic Protection: The Elusive Benefits of Protective Puts," The
Journal of Alternative Investments, 21(3), 6-33.
Longerstaey, J. and Spencer, M. (1996) "RiskMetricsTM—Technical Document,"
J.P.Morgan/Reuters, Fourth Edition.
Natividade, C., Stanescu, S., Anand, V., Ward, P., Carter, S., Finelli, P., Mesomeris,
S. (2017) "Volatility Risk Premium: New Dimensions," Derivatives Spotlight,
Deutsche Bank Markets Research, 2017.
Pande, V., Lucas, G., Shao, T., Tang, Y., Costa, M. and Draho, J. (2019) "Exploring
Systematic Hedging Strategies for Equity Portfolios," Chief Investment Office
GWM, UBS.
Sepp, A. (2012) "Beta stochastic volatility model," Financial Engineering
Workshop.
Whalley, A. E. and Wilmott, P. (1997) "An Asymptotic Analysis of an Optimal
Hedging Model for Option Pricing with Transaction Costs," Mathematical Finance,
7 (3), 307–324.
Deutsche Bank Securities Inc. Page 21

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
Appendix 1
Important Disclosures
*Other information available upon request
*Prices are current as of the end of the previous trading session unless otherwise indicated and are sourced from local
exchanges via Reuters, Bloomberg and other vendors . Other information is sourced from Deutsche Bank, subject companies,
and other sources. For disclosures pertaining to recommendations or estimates made on securities other than the primary
subject of this research, please see the most recently published company report or visit our global disclosure look-up page on
our website at https://research.db.com/Research/Disclosures/EquityResearchDisclosures. Aside from within this report,
important risk and conflict disclosures can also be found at https://research.db.com/Research/Disclosures/Disclaimer.
Investors are strongly encouraged to review this information before investing.
Analyst Certification
The views expressed in this report accurately reflect the personal views of the undersigned lead analyst(s). In addition, the
undersigned lead analyst(s) has not and will not receive any compensation for providing a specific recommendation or view
in this report. Ganchi Zhang.
Page 22 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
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
Deutsche Bank Securities Inc. Page 23

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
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
Hong Kong SAR: Distributed by Deutsche Bank AG, Hong Kong Branch except for any research content relating to futures
contracts within the meaning of the Hong Kong Securities and Futures Ordinance Cap. 571. Research reports on such futures
contracts are not intended for access by persons who are located, incorporated, constituted or resident in Hong Kong. The
author(s) of a research report may not be licensed to carry on regulated activities in Hong Kong and, if not licensed, do not hold
themselves out as being able to do so. The provisions set out above in the 'Additional Information' section shall apply to the
fullest extent permissible by local laws and regulations, including without limitation the Code of Conduct for Persons Licensed
or Registered with the Securities and Futures Commission. This report is intended for distribution only to 'professional
investors' as defined in Part 1 of Schedule of the SFO. This document must not be acted or relied on by persons who are not
professional investors. Any investment or investment activity to which this document relates is only available to professional
investors and will be engaged only with professional investors.
India: Prepared by Deutsche Equities India Private Limited (DEIPL) having CIN: U65990MH2002PTC137431 and registered
office at 14th Floor, The Capital, C-70, G Block, Bandra Kurla Complex Mumbai (India) 400051. Tel: + 91 22 7180 4444. It is
registered by the Securities and Exchange Board of India (SEBI) as a Stock broker bearing registration no.: INZ000252437;
Page 24 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
Merchant Banker bearing SEBI Registration no.: INM000010833 and Research Analyst bearing SEBI Registration no.:
INH000001741. DEIPL may have received administrative warnings from the SEBI for breaches of Indian regulations. Deutsche
Bank and/or its affiliate(s) may have debt holdings or positions in the subject company. With regard to information on
associates, please refer to the “Shareholdings” section in the Annual Report at: https://www.db.com/ir/en/annual-
reports.htm.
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
preparing this report, the primary analyst or an individual who assisted in the preparation of this report has likely been in contact
with the company that is the subject of this research for confirmation/clarification of data, facts, statements, permission to use
company-sourced material in the report, and/or site-visit attendance. Without prior approval from Research Management,
Deutsche Bank Securities Inc. Page 25

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
25 January 2023
Quantcraft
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
Deutsche Bank AG. It should be noted that the decision to incorporate ESG factors into any investment strategy may inhibit
the ability to participate in certain investment opportunities that otherwise would be consistent with your investment objective
and other principal investment strategies. The returns on a portfolio consisting primarily of sustainable investments may be
lower or higher than portfolios where ESG factors, exclusions, or other sustainability issues are not considered, and the
investment opportunities available to such portfolios may differ. Companies may not necessarily meet high performance
standards on all aspects of ESG or sustainable investing issues; there is also no guarantee that any company will meet
expectations in connection with corporate responsibility, sustainability, and/or impact performance.
Copyright © 2023 Deutsche Bank AG
Page 26 Deutsche Bank Securities Inc.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:33+00:00. DO NOT REDISTRIBUTE
David Folkerts-Landau
Group Chief Economist and Global Head of Research
Pam Finelli Steve Pollard Anthony Klarman Jim Reid Tim Rokossa
Global Chief Operating  Global Head of Company Global Head of Global Head of Head of Germany
Officer Research Research and Sales Debt Research Macro and Thematic  Research
Research
| Gerry Gallagher | Matthew Barnard | Peter Milliken | Debbie Jones |
| --------------- | --------------- | -------------- | ------------ |
Head of European Head of Americas Head of APAC Global Head of
Company Research Company Research Company Research Company Research ESG
| Sameer Goel | Francis Yared | George Saravelos | Peter Hooper |
| ----------- | ------------- | ---------------- | ------------ |
Head of APAC Global Head of Rates Research Global Head of FX Research Vice-Chair of Research
Research
International Production Locations
Deutsche Bank AG Deutsche Bank AG Deutsche Bank AG Deutsche Securities Inc.
Deutsche Bank Place Equity Research Filiale Hongkong 2-11-1 Nagatacho
Level 16 Mainzer Landstrasse 11-17 International Commerce Centre, Sanno Park Tower
Corner of Hunter & Phillip Streets 60329 Frankfurt am Main 1 Austin Road West,Kowloon, Chiyoda-ku, Tokyo 100-6171
| Sydney, NSW 2000 | Germany | Hong Kong | Japan |
| ---------------- | ------- | --------- | ----- |
Australia Tel: (49) 69 910 00 Tel: (852) 2203 8888 Tel: (81) 3 5156 6000
Tel: (61) 2 8258 1234
| Deutsche Bank AG          | Deutsche Bank Securities Inc. |     |     |
| ------------------------- | ----------------------------- | --- | --- |
| 1 Great Winchester Street | The Deutsche Bank Center      |     |     |
| London EC2N 2EQ           | 1 Columbus Circle             |     |     |
| United Kingdom            | New York, NY 10019            |     |     |
| Tel: (44) 20 7545 8000    | Tel: (1) 212 250 2500         |     |     |