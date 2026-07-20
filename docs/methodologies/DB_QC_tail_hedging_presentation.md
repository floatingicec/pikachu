Deutsche Bank
Research
The End of the Tail
#PositiveImpact
January 2023
Ganchi Zhang Research Team
ganchi.zhang@db.com
Vivek Anand
Clayton Gillespie
Caio Natividade
Gianpaolo Tomasi
Ganchi Zhang
Blaz Zlicar
DISCLOSURES AND ANALYST CERTIFICATIONS ARE LOCATED IN APPENDIX 1. MCI (P) 097/10/2022. UNTIL 19th MARCH 2021
INCOMPLETE DISCLOSURE INFORMATION MAY HAVE BEEN DISPLAYED, PLEASE SEE APPENDIX 1 FOR FURTHER DETAILS.
TMG
80:34:21
3202/10/13
:no
detubirtsiD
Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
7T2se3r0Ot6kwoPa

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
Table of Contents
| 1. Framework Design     |                                     |                 | 2   |
| ----------------------- | ----------------------------------- | --------------- | --- |
| 2. Modelling Carry      |                                     |                 | 6   |
| 3. Modelling Convexity  |                                     |                 | 9   |
| 4. Results              |                                     |                 | 12  |
| 5. Conclusion           |                                     |                 | 19  |
| Deutsche Bank           | January 2023                        | DB QIS Research |     |
| Research                | Ganchi Zhang |  ganchi.zhang@db.com |                 | 1   |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
1. Introduction
| Deutsche Bank | January 2023                        | DB QIS Research |     |
| ------------- | ----------------------------------- | --------------- | --- |
| Research      | Ganchi Zhang |  ganchi.zhang@db.com |                 | 2   |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
1. Framework Design
Problem statement
Traditional put buying programme is challenging for several reasons:
Carry cost is expensive
Investors need to strike the right balance between 'certainty'and 'bleed’.
The more that one focusses on hedging certainty, by maximising convexity and minimising basis risk, the
more lenient one has to be on carry costs.
Timing is difficult
While it is widely agreed that trying to time the next crash is futile, bleed-averse investors inadvertently
favour tactical rather than strategic implementation of tail hedge programmes.
But path dependence impacts the effectiveness of vanilla options in protecting against 'peak-to-trough'
drawdowns, as these events can occur at any time and over any horizon. Path dependence often reduces
the efficiency of tactical programmes.
Finding the right tenors and strikes is difficult
Short-dated puts are more sensitive to time decay than long-dated puts, and they also benefit less from
spikes in implied volatility.
On the other hand, they are more reactive to market moves and therefore have a higher likelihood of
becoming in-the-money (ITM).
Deutsche Bank January 2023 DB QIS Research
Research Ganchi Zhang | ganchi.zhang@db.com 3

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
1. Framework Design
Optimization Mechanism
We define the Utility Function that we intend to maximise:
Ratio formulation: Utility minimise = -carry / convexity.
Utility
Lambda formulation: Utility maximise  = λcarry + (1-λ) convexity.
where Carryrepresent the expected cost of carry in protection and Convexityis the stressed
option price assuming 20% drawdown in the underlying over a three month horizon.
Approach 1 (Gamma + Theta): Assume constant vol surface and constant vega1
𝜎𝑟
|     |     | 𝐸     | 𝑂𝑝𝑡𝑖𝑜𝑛 |     | =     | 𝑣 −𝑣 | −𝜎  | −𝐻𝑦𝑝𝑜𝑡ℎ𝑒𝑡𝑖𝑐𝑎𝑙𝑇𝑟𝑎𝑑𝑖𝑛𝑔𝐶𝑜𝑠𝑡 |     |     |
| --- | --- | ----- | ------ | --- | ----- | ---- | --- | ------------------------ | --- | --- |
|     |     | 𝐶𝑎𝑟𝑟𝑦 |        |     | [0,𝑡] | 0 𝑡  | 𝑡 0 |                          |     |     |
Carry
Approach 2 (Volatility premium + Gamma covariance): Release the assumption of constant vol
surface2,3
|       |        |       |     | 𝜎𝑟 +𝜎 |     |     | 𝑡𝜌      |       | 𝑑 𝑆  |                          |
| ----- | ------ | ----- | --- | ----- | --- | --- | ------- | ----- | ---- | ------------------------ |
|       |        |       | 𝑡𝛤∗ | 𝑡     | 0   | 𝜎𝑟  |         | 𝛤∗    |      |                          |
| 𝐸     | 𝑂𝑝𝑡𝑖𝑜𝑛 |       | =   |       |     | −𝜎  | + 𝑠𝑡𝑑𝑒𝑣 | 𝑆𝑡𝑑𝑒𝑣 |      | −𝐻𝑦𝑝𝑜𝑡ℎ𝑒𝑡𝑖𝑐𝑎𝑙𝑇𝑟𝑎𝑑𝑖𝑛𝑔𝐶𝑜𝑠𝑡 |
| 𝐶𝑎𝑟𝑟𝑦 |        | [0,𝑡] |     | 0 2   |     | 𝑡 0 | 2       |       | 𝑆2𝑑𝑢 |                          |
We reprice the market data with a large shock (e.g. 20%) in the SPX over a three month
horizon:
Convexity
𝐹𝑠𝑡𝑟𝑒𝑠𝑠𝑒𝑑,𝜎𝑠𝑡𝑟𝑒𝑠𝑠𝑒𝑑
|     | 𝐸         | 𝑂𝑝𝑡𝑖𝑜𝑛 |     | =   | 𝐵𝑆𝑃𝑟𝑖𝑐𝑒 |        |        | −𝐵𝑆𝑃𝑟𝑖𝑐𝑒 |     | 𝐹 ,𝜎    |
| --- | --------- | ------ | --- | --- | ------- | ------ | ------ | -------- | --- | ------- |
|     | 𝐶𝑜𝑛𝑣𝑒𝑥𝑖𝑡𝑦 |        |     | 3𝑚  |         | 0,𝑇−3𝑚 | 0,𝑇−3𝑚 |          |     | 0,𝑇 0,𝑇 |
We select delta strikes ranging from 10 delta put to 40 delta put and option tenors from 3 months to 18 months, but only holdfor 3
months. We focus on vanilla put options in this exercise.
Deutsche Bank 1. Gamma-Theta P&L can be derived into Vega representation. January 2023 DB QIS Research
Research 2. Assume a 3-month holding period, i.e, t=3M. Ganchi Zhang |  ganchi.zhang@db.com 4
3. We examine the Gamma covariance of an option contract with the same maturity and delta strike from three months ago, over thepast three-month period.

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
1. Framework Design
Conditional Delta Hedging
Delta hedging practices typically focus on cost
7%
minimisation, alpha capture or the maximisation of
| optionality. We favour the latter here, as it seeks a balance  |     | 5%  |     |     |     |     |
| -------------------------------------------------------------- | --- | --- | --- | --- | --- | --- |
s
| between being unhedged when convexity is most needed  | n   |     |     |     |     |     |
| ----------------------------------------------------- | --- | --- | --- | --- | --- | --- |
r 3%
| and hedged when it is not. | u   |     |     |     |     |     |
| -------------------------- | --- | --- | --- | --- | --- | --- |
t e
r  y 1%
g
| We suggest using a conditional hedging mechanismfor  | e   |     |     |     |     |     |
| ---------------------------------------------------- | --- | --- | --- | --- | --- | --- |
t a-1%
| delta hedging in order to maximise tail protection and  | r   |     |     |     |     |     |
| ------------------------------------------------------- | --- | --- | --- | --- | --- | --- |
t S
| minimise loss, while also allowing for cost-effective profit- |     | -3% |     |     |     |     |
| ------------------------------------------------------------- | --- | --- | --- | --- | --- | --- |
taking.
-5%
|     |     | -15%-13%-10% | -8% -5% -3% | -1% 2% 4% | 7% 9% 12% | 14% |
| --- | --- | ------------ | ----------- | --------- | --------- | --- |
Note that for delta strikes that are close to the kick-in (delta  Spot shock
= 50) and kick-out (delta = 80) points, we apply a sigmoid
function to smooth out the transition.
|     |     | Unhedged | Fully hedged | Conditionally hedged |     |     |
| --- | --- | -------- | ------------ | -------------------- | --- | --- |
1.4
a
|     | OTM |     | ITM |     |     |     |
| --- | --- | --- | --- | --- | --- | --- |
t le1.2
D
 la
Partially hedged
n 1
ig
ir
O
0.8
 /
 a
t le0.6
| D   | Fully hedged |     |     | Fully hedged  |     |     |
| --- | ------------ | --- | --- | ------------- | --- | --- |
 la
(profittaking)
n0.4
o
it
| id  |     | Fully unhedged |     |     |     |     |
| --- | --- | -------------- | --- | --- | --- | --- |
n0.2
o
C
0
-0.10-0.14-0.17-0.21-0.25-0.28-0.32-0.35-0.39-0.43-0.46-0.50-0.54-0.57-0.61-0.65-0.68-0.72-0.75-0.79-0.83-0.86-0.90-0.94-0.97
Delta Strike
| Deutsche Bank |     |     | January 2023 | DB QIS Research |     |     |
| ------------- | --- | --- | ------------ | --------------- | --- | --- |
Source: DB CIB Research
| Research |     |     | Ganchi Zhang |  ganchi.zhang@db.com |     |     | 5   |
| -------- | --- | --- | ----------------------------------- | --- | --- | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
2. Modelling Carry
| Deutsche Bank | January 2023                        | DB QIS Research |     |
| ------------- | ----------------------------------- | --------------- | --- |
| Research      | Ganchi Zhang |  ganchi.zhang@db.com |                 | 6   |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
2. Modelling Carry
Computing Ex-ante Carry
|     |     |     |     | Standard |     |     |     |     |     | Alternative (Daviaudet al. ’22)4 |     |     |     |     |     |
| --- | --- | --- | --- | -------- | --- | --- | --- | --- | --- | -------------------------------- | --- | --- | --- | --- | --- |
Method
Carry component = Gamma P&L + Theta P&L Carry component = Volatility premium P&L + Gamma
covariance P&L
Vol Impact = Vega P&L + Vanna P&L + Volga P&L Vol Impact = Vega P&L + dGamma P&L+ Residual drift P&L
𝜎𝑟
+𝜎
| Ex-post P&L   |       |          |     |      | 1𝜕2𝑃 |      |         |     |     |         | 𝑡𝛤∗ | 𝑡        | 0 𝜎𝑟 |     |     |
| ------------- | ----- | -------- | --- | ---- | ---- | ---- | ------- | --- | --- | ------- | --- | -------- | ---- | --- | --- |
|               |       |          |     |      |      |      |         |     | 𝑃&𝐿 |         | =   |          |      | −𝜎  |     |
|               | 𝑃&𝐿   |          | =   | 𝑒−𝑟𝑡 |      | 𝑑 𝑆  | −𝜎2𝑆2𝑑𝑡 |     |     | [0,𝑡]   |     |          | 2 𝑡  | 0   |     |
| Decomposition |       | [𝑡,𝑡+𝑑𝑡] |     |      | 2𝜕𝑆2 |      |         |     |     |         |     |          |      |     |     |
|               |       |          |     |      |      |      |         |     |     | 𝑡𝜌      |     |          | 𝑑 𝑆  |     |     |
|               |       |          | 𝜕𝑃  | 1𝜕2𝑃 |      | 𝜕2𝑃  |         |     |     |         |     |          |      |     |     |
|               | +𝑒−𝑟𝑡 |          |     |      |      |      |         |     |     | + 𝑆𝑡𝑑𝑒𝑣 |     | 𝛤∗ 𝑆𝑡𝑑𝑒𝑣 |      |     |     |
|               |       |          | 𝑑𝜎  | +    | 𝑑 𝜎  | +    | 𝑑 𝑆,𝜎   |     |     |         |     |          | 𝑆2𝑑𝑢 |     |     |
|               |       |          | 𝜕𝜎  | 2𝜕𝑆2 |      | 𝜕𝜎𝜕𝑆 |         |     |     | 2       |     |          |      |     |     |
𝜎 +𝜎
|     |     |     |     |     |     |     |     |     |       | 𝑡   | 0   |     |            |     |     |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | ----- | --- | --- | --- | ---------- | --- | --- |
|     |     |     |     |     |     |     |     |     | +𝑒−𝑟𝑡 |     |     | 𝜈 𝜎 | −𝜎 +𝑜𝑡ℎ𝑒𝑟𝑠 |     |     |
|     |     |     |     |     |     |     |     |     |       |     |     | 𝑡 𝑡 | 0          |     |     |
2𝜎
𝑡
1. Fully path dependent on price and volatility  1. Less path dependent but require an estimate of Gamma
dynamics. covariance (Covariance between Gamma and instantaneous
realized variance).
Characteristics 2. P&L transfer is likely to occur between Gamma  2. Volatility premium (realised vol -implied vol) is directly
and Vega P&L. observable.
3. This formulation disentangles the P&L transfers between
Gamma and Vega blocks.
(Constant Vega) Assume constant vol surface  (Vol-Premium + Gamm-Cov) Release the assumption of
and vega term constant vol surface
𝐸 𝑂𝑝𝑡𝑖𝑜𝑛
|                |     |       |        |       |     |     | 𝐶𝑎𝑟𝑟𝑦 |     |     | [0,𝑡] |     |     |     |     |     |
| -------------- | --- | ----- | ------ | ----- | --- | --- | ----- | --- | --- | ----- | --- | --- | --- | --- | --- |
| Ex-ante Carry  |     | 𝐸     | 𝑂𝑝𝑡𝑖𝑜𝑛 |       |     |     |       |     |     |       |     |     |     |     |     |
|                |     | 𝐶𝑎𝑟𝑟𝑦 |        | [0,𝑡] |     |     |       |     | 𝜎𝑟  |       |     |     |     |     |     |
|                |     |       |        |       |     |     |       |     | +𝜎  |       |     | 𝑡𝜌  |     |     | 𝑑 𝑆 |
Calculation = 𝑣 −𝑣 𝜎 𝑟 −𝜎 𝑎 𝑡𝑚 = 𝑡𝛤 ∗ 𝑡 0 𝜎 𝑟 −𝜎 + 𝑆𝑡𝑑𝑒𝑣 𝛤∗ 𝑆𝑡𝑑𝑒𝑣
|     |     | 0   | 𝑡   | 𝑡   | 0 ,𝑡 |     |     | 0   |     | 𝑡   | 0   |     |     |     |      |
| --- | --- | --- | --- | --- | ---- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---- |
|     |     |     |     |     |      |     |     |     | 2   |     |     | 2   |     |     | 𝑆2𝑑𝑢 |
−𝐻𝑦𝑝𝑜𝑡ℎ𝑒𝑡𝑖𝑐𝑎𝑙𝑇𝑟𝑎𝑑𝑖𝑛𝑔𝐶𝑜𝑠𝑡
−𝐻𝑦𝑝𝑜𝑡ℎ𝑒𝑡𝑖𝑐𝑎𝑙𝑇𝑟𝑎𝑑𝑖𝑛𝑔𝐶𝑜𝑠𝑡
Deutsche Bank 4. Daviaud, O. and Mukhopadhyay, A., Linking the performance of vanilla options to the volatility  January 2023 DB QIS Research
Research premium (2022) Ganchi Zhang |  ganchi.zhang@db.com 7

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
2. Modelling Carry
Ex-post P&L Analysis
Formulation Comparison
Normal (Sep '19)
We compare both formulations in two different periods –
2
Normal (Early ’19) and Covid (Early ’20)
0
• The dynamics of carry components seem to be -2
-4
consistent between the standard and alternative
-6
formulations during normal market conditions.
-8
• The carry component tends to be higher in the -10
alternative formulation, especially under the stress -12
-14
scenario.
Realisedvolatility modelling - Heterogeneous
Autoregressive Model (HAR) Standard Alternative
• It aims to forecast future realised volatility based on
average historical volatility over different horizons.
Covid (Jan '20)
• HAR based forecasting models provide better
accuracy, as evident in the lower prediction error. 400
350
300
250
Ex-ante Gamma covariance
200
To calculate ex-ante carry using the alternative method, 150
100
we examine the Gamma covariance of an option contract
50
with the same maturity and delta strike from three
0
months ago, over the past three-month period.
-50
Standard Alternative
Deutsche Bank January 2023 DB QIS Research
Source: DB CIB Research
Research Ganchi Zhang | ganchi.zhang@db.com 8

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
3. Modelling Convexity
| Deutsche Bank | January 2023                        | DB QIS Research |     |
| ------------- | ----------------------------------- | --------------- | --- |
| Research      | Ganchi Zhang |  ganchi.zhang@db.com |                 | 9   |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
3. Modelling Convexity
Spot Vol Dynamics
Methodologies
To calculate the ex-ante convexity, we need to estimate the 3-
|     |     |     |     |     |     | Heuristic |     | Spot-vol Dynamics |     |     |     |
| --- | --- | --- | --- | --- | --- | --------- | --- | ----------------- | --- | --- | --- |
month stressed implied vol:
|           |        |           |                     |          |         | Sticky Strike    |     | Σ 𝑆,𝐾 | = Σ −𝛽(𝐾−𝑆  | )   |     |
| --------- | ------ | --------- | ------------------- | -------- | ------- | ---------------- | --- | ----- | ----------- | --- | --- |
|           |        |           | 𝐹𝑠𝑡𝑟𝑒𝑠𝑠𝑒𝑑,𝝈𝒔𝒕𝒓𝒆𝒔𝒔𝒆𝒅 |          |         |                  |     |       | 0           | 0   |     |
| 𝐸         | 𝑂𝑝𝑡𝑖𝑜𝑛 | = 𝐵𝑆𝑃𝑟𝑖𝑐𝑒 |                     | −𝐵𝑆𝑃𝑟𝑖𝑐𝑒 | 𝐹 ,𝜎    |                  |     |       |             |     |     |
| 𝐶𝑜𝑛𝑣𝑒𝑥𝑖𝑡𝑦 |        | 3𝑚        | 0,𝑇−3𝑚 𝟎,𝑻−𝟑𝒎       |          | 0,𝑇 0,𝑇 |                  |     |       |             |     |     |
|           |        |           |                     |          |         |                  |     | Σ 𝑆,𝐾 | = Σ −𝛽(𝐾−𝑆) |     |     |
|           |        |           |                     |          |         | Sticky Moneyness |     |       | 0           |     |     |
Various sticky heuristics have been used to approximate the
|     |     |     |     |     |     | Sticky Local Volatility |     | Σ 𝑆,𝐾 | = Σ −𝛽(𝐾+𝑆−2𝑆 | )   |     |
| --- | --- | --- | --- | --- | --- | ----------------------- | --- | ----- | ------------- | --- | --- |
dynamics of the volatility surface. However, they are strongly  0 0
market dependent and regime specific.
We see that the volatility regime for the SPX is a combination
of sticky strike and sticky local volatility.
|                                                            |     |     |     |     |     | 2.5 | 2010 flash crash |     | Volmageddon | Covid |     |
| ---------------------------------------------------------- | --- | --- | --- | --- | --- | --- | ---------------- | --- | ----------- | ----- | --- |
| To accurately capture the dynamics between the spot price  |     |     |     |     |     | 2   |                  |     |             |       |     |
and volatility, we have chosen to model this relationship using
| an empirical four-factor model that includes: |     |     |     |     |     | 1.5 |     |     |     |     |     |
| --------------------------------------------- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
1
• ATM vol: 50 delta IV
• Delta Skew: (25 delta put IV-25 delta call IV) / 50 delta IV
0.5
• Butterfly: (25 delta put IV+ 25 delta call IV) / 2 -50 delta IV
| • Term slope: 12m ATM IV -1m ATM IV |     |     |     |     |     | 0         |                  |      |               |           |     |
| ----------------------------------- | --- | --- | --- | --- | --- | --------- | ---------------- | ---- | ------------- | --------- | --- |
|                                     |     |     |     |     |     | 2005 2007 | 2009 2011        | 2013 | 2015 2017     | 2019 2021 |     |
|                                     |     |     |     |     |     |           | Sticky Moneyness |      | Sticky Strike |           |     |
Sticky Local Volatility
| Deutsche Bank |     |     |     |     |     |     | January 2023 | DB QIS Research |     |     |     |
| ------------- | --- | --- | --- | --- | --- | --- | ------------ | --------------- | --- | --- | --- |
Source: DB CIB Research
| Research |     |     |     |     |     |     | Ganchi Zhang |  ganchi.zhang@db.com |     |     |     | 10  |
| -------- | --- | --- | --- | --- | --- | --- | ----------------------------------- | --- | --- | --- | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
3. Modelling Convexity
Spot Vol Dynamics
Step 1: We use an AR(1) model and include SPX price
Shift in vol after a 20% shock (4m 40P)
returns (r) as the exogenous variable to establish a relation
0.8
between each factor and spot move:
0.7
0.6
|     |     | 𝑣𝑜𝑙   | = 𝜇 | +𝑎  | 𝑣𝑜𝑙 |         | +𝑏  | 𝑟 +𝑒      |     |     |     |     |     |     |
| --- | --- | ----- | --- | --- | --- | ------- | --- | --------- | --- | --- | --- | --- | --- | --- |
|     |     | 𝑎𝑡𝑚,𝑡 |     | 𝑣𝑜𝑙 | 𝑣𝑜𝑙 | 𝑎𝑡𝑚,𝑡−1 |     | 𝑣𝑜𝑙 𝑡 𝑣𝑜𝑙 |     |     |     |     |     |     |
0.5
|     | 𝑠𝑘𝑒𝑤 |     | = 𝜇  | +𝑎  | 𝑠𝑘𝑒𝑤 |     | +𝑏   | 𝑟 +𝑒   |     |     |     |     |     |     |
| --- | ---- | --- | ---- | --- | ---- | --- | ---- | ------ | --- | --- | --- | --- | --- | --- |
|     |      | 𝑡   | 𝑠𝑘𝑒𝑤 |     | 𝑠𝑘𝑒𝑤 | 𝑡−1 | 𝑠𝑘𝑒𝑤 | 𝑡 𝑠𝑘𝑒𝑤 |     |     |     |     |     |     |
0.4
|     |       | 𝑓𝑙𝑦 | = 𝜇   | +𝑎  | 𝑓𝑙𝑦   | +𝑏  | 𝑟     | +𝑒      |     |     |     |     |     |     |
| --- | ----- | --- | ----- | --- | ----- | --- | ----- | ------- | --- | --- | --- | --- | --- | --- |
|     |       |     | 𝑡     | 𝑓𝑙𝑦 | 𝑓𝑙𝑦   | 𝑡−1 | 𝑓𝑙𝑦 𝑡 | 𝑓𝑙𝑦     | 0.3 |     |     |     |     |     |
|     | 𝑠𝑙𝑜𝑝𝑒 | =   | 𝜇     | +𝑎  | 𝑠𝑙𝑜𝑝𝑒 |     | +𝑏    | 𝑟 +𝑒    | 0.2 |     |     |     |     |     |
|     |       | 𝑡   | 𝑠𝑙𝑜𝑝𝑒 |     | 𝑠𝑙𝑜𝑝𝑒 | 𝑡−1 | 𝑠𝑙𝑜𝑝𝑒 | 𝑡 𝑠𝑙𝑜𝑝𝑒 |     |     |     |     |     |     |
0.1
0
Step 2: We model the delta vol in terms of different factors.
|     |     |     |     |     |     |     |     |     | 2005 2007 | 2009 2011 | 2013 2015 | 2017 2019 | 2021 |     |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --------- | --------- | --------- | --------- | ---- | --- |
This step estimates the factor exposures of each delta vol:
|     |     |         |     |       |       |       |     |         |     | 4m 40P | Shift after a 20% Shock |     |     |     |
| --- | --- | ------- | --- | ----- | ----- | ----- | --- | ------- | --- | ------ | ----------------------- | --- | --- | --- |
|     | 𝑣𝑜𝑙 |         | = 𝜇 |       | + 𝑎   | 𝑣𝑜𝑙   | +𝑏  | 𝑠𝑘𝑒𝑤    |     |        |                         |     |     |     |
|     |     | 𝑑𝑒𝑙𝑡𝑎,𝑡 |     | 𝑑𝑒𝑙𝑡𝑎 | 𝑑𝑒𝑙𝑡𝑎 | 𝑎𝑡𝑚,𝑡 |     | 𝑑𝑒𝑙𝑡𝑎 𝑡 |     |        |                         |     |     |     |
|     |     |         | +𝑐  | 𝑓𝑙𝑦   | +𝑑    | 𝑠𝑙𝑜𝑝𝑒 |     | + 𝑒     |     |        |                         |     |     |     |
|     |     |         |     | 𝑑𝑒𝑙𝑡𝑎 | 𝑡     | 𝑑𝑒𝑙𝑡𝑎 | 𝑡   | 𝑑𝑒𝑙𝑡𝑎   |     |        |                         |     |     |     |
Pct. increase in vol after a 20% shock
1.4
Step 3: We apply a shock to the spot price and propagate it
1.2
to the delta vol.
1
We observed that:
0.8
0.6
• The delta vol tends to increase after the shock to the spot
0.4
price and its percentage increase is lower when we are in
| the market downturn. |     |     |     |     |     |     |     |     | 0.2 |     |     |     |     |     |
| -------------------- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
0
• The shorter-maturity tenors tend to be more sensitive to  2005 2007 2009 2011 2013 2015 2017 2019 2021
the spot shock.
|               |     |     |     |     |     |     |     |     |     | 4m 40P       | 9m  40P         | 12m  40P |     |     |
| ------------- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ------------ | --------------- | -------- | --- | --- |
| Deutsche Bank |     |     |     |     |     |     |     |     |     | January 2023 | DB QIS Research |          |     |     |
Source: DB CIB Research
| Research |     |     |     |     |     |     |     |     |     | Ganchi Zhang |  ganchi.zhang@db.com |     |     |     | 11  |
| -------- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ----------------------------------- | --- | --- | --- | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
4. Results
| Deutsche Bank | January 2023                        | DB QIS Research |     |
| ------------- | ----------------------------------- | --------------- | --- |
| Research      | Ganchi Zhang |  ganchi.zhang@db.com |                 | 12  |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
4. Results
Performance Metrics
Ex-post valuation metrics
Annualised ex-post carry and convexity when only
To evaluate the effectiveness of various strategies, we have  maximising carry
applied two performance metrics to our backtests
15
Ex-post convexity/carry: We calculate the ratio of ex-post
10
convexity to ex-post carry, where
5
•
ex-post convexity is the average annualised strategy
returns when SPX returns are less than the 10th percentile
0
• ex-post carry is the average annualised strategy returns
when SPX returns are greater than the 10th percentile.
-5
|     | ex-post convexity (%) |     | ex-post carry (%) |     | Ratio |     |
| --- | --------------------- | --- | ----------------- | --- | ----- | --- |
Payoff ratio: We calculate the ratio between average positive
|     |     |     | Alternative | Standard |     |     |
| --- | --- | --- | ----------- | -------- | --- | --- |
strategy returns and average negative strategy returns.
35.2%
Lambda optimisation
30.2%
|     | y   |     |     | λ= 0.55 |     |     |
| --- | --- | --- | --- | ------- | --- | --- |
t ix25.2%
Constant Lambda: We determine the optimal Lambda value
|     | e   | λ= 0.72 |     |     |     |     |
| --- | --- | ------- | --- | --- | --- | --- |
v
| based on the ex-post convexity/carry ratio. | n20.2% |     |     |     |     |     |
| ------------------------------------------- | ------ | --- | --- | --- | --- | --- |
o
c
 t15.2%
s
| Regime Lambda: We set Lambda to be regime dependent,  | o   |     |     |     |     |     |
| ----------------------------------------------------- | --- | --- | --- | --- | --- | --- |
p10.2%
| such that its value depends on the level of our global  | x - |     |     |     |     |     |
| ------------------------------------------------------- | --- | --- | --- | --- | --- | --- |
e
5.2%
sentiment indicator (GSI).
0.2%
|     | -7.00% | -6.00% | -5.00% | -4.00% | -3.00% | -2.00% |
| --- | ------ | ------ | ------ | ------ | ------ | ------ |
ex-post carry
|               |     |              | Alternative     | Standard |     |     |
| ------------- | --- | ------------ | --------------- | -------- | --- | --- |
| Deutsche Bank |     | January 2023 | DB QIS Research |          |     |     |
Source: DB CIB Research
| Research |     | Ganchi Zhang |  ganchi.zhang@db.com |     |     |     | 13  |
| -------- | --- | ----------------------------------- | --- | --- | --- | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
4. Results
Strategy Performance
We incorporate the convexity component and optimise the
|     |     |     | 1y 25 delta |     |     | 1m 25 delta |     |
| --- | --- | --- | ----------- | --- | --- | ----------- | --- |
utility function using both the Ratio and Lambda
| formulations. |     |          | Conditionally  | Fully  |          | Conditionally  | Fully  |
| ------------- | --- | -------- | -------------- | ------ | -------- | -------------- | ------ |
|               |     | Unhedged | hedged         | hedged | Unhedged | hedged         | hedged |
ex-post
• When using the Ratio formulation, the standard carry
|     | convexity | 57.2% | 15.6% | 8.3% | 38.7% | 14.8% | 5.2% |
| --- | --------- | ----- | ----- | ---- | ----- | ----- | ---- |
calculation leads to a better ex-post convexity/carry
ex-post carry
ratio, compared to the alternative method. -9.3% -2.6% -1.6% -6.5% -2.9% -1.7%
ex-post
|     | convexity/carry | 6.1 | 5.9 | 5.0 | 6.0 | 5.1 | 3.0 |
| --- | --------------- | --- | --- | --- | --- | --- | --- |
• Regime-dependent Lambda formulation seems to
Payoff ratio
generate a much higher ex-post convexity and payoff  1.5 1.6 1.5 3.1 3.0 1.9
ratio when using an alternative carry calculation.
• Despite the significant reduction in carry cost, the ex-
post convexity/carry ratio decreases as we transition
|     |     |     | Alternative |     |     | Standard |     |
| --- | --- | --- | ----------- | --- | --- | -------- | --- |
from a delta unhedged to a fully delta-hedged portfolio.
|     |     |       | Lambda   | Lambda     |       | Lambda   | Lambda     |
| --- | --- | ----- | -------- | ---------- | ----- | -------- | ---------- |
|     |     | Ratio |          |            | Ratio |          |            |
|     |     |       | (Regime) | (Constant) |       | (Regime) | (Constant) |
• Options with a short-dated tenor tend to have a higher
ex-post
payoff ratio, largely due to their smaller average loss. 30.2% 32.2% 29.5% 27.2% 25.9% 26.6%
convexity
|     | ex-post carry | -5.2% | -5.2% | -4.8% | -4.2% | -4.7% | -4.4% |
| --- | ------------- | ----- | ----- | ----- | ----- | ----- | ----- |
• Conditional delta hedging programs strike a balance
ex-post
between the convexity and carry profiles. 5.8 6.3 6.1 6.4 5.5 6.1
convexity/carry
|               | Payoff ratio | 2.2 | 2.2          | 2.2             | 1.8 | 1.7 | 1.8 |
| ------------- | ------------ | --- | ------------ | --------------- | --- | --- | --- |
| Deutsche Bank |              |     | January 2023 | DB QIS Research |     |     |     |
Source: DB CIB Research
| Research |     |     | Ganchi Zhang |  ganchi.zhang@db.com |     |     |     | 14  |
| -------- | --- | --- | ----------------------------------- | --- | --- | --- | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
4. Results
Strategy Performance
80%
We show the average annualised returns of different
s
| strategies across various buckets of the SPX return  | n 60% |     |     |     |     |     |     |     |
| ---------------------------------------------------- | ----- | --- | --- | --- | --- | --- | --- | --- |
r u
t 40%
| distribution. | e   |     |     |     |     |     |     |     |
| ------------- | --- | --- | --- | --- | --- | --- | --- | --- |
r
 y 20%
g
e 0%
t
| • Although the 1-year 25 delta put has a favourable ex- | a -20% |     |     |     |     |     |     |     |
| ------------------------------------------------------- | ------ | --- | --- | --- | --- | --- | --- | --- |
r t
s
| post convexity/carry ratio, it tends to incur significant  |  d -40% |     |     |     |     |     |     |     |
| ---------------------------------------------------------- | ------- | --- | --- | --- | --- | --- | --- | --- |
e -60%
| losses when the SPX is in a market rally phase. | s ila |     |       |       |         |         |       |     |
| ----------------------------------------------- | ----- | --- | ----- | ----- | ------- | ------- | ----- | --- |
|                                                 |       | 5   | 0 5 0 | 5 0 5 | 0 5 0 5 | 0 5 0 5 | 0 5 0 | 5 0 |
|                                                 | u     |     | 1 1 2 | 2 3 3 | 4 4 5 5 | 6 6 7 7 | 8 8 9 | 9 0 |
|                                                 | n     |     |       |       |         |         |       | 1   |
n
|     | A   |     |     | percentile of SPX biweekly returns |     |     |     |     |
| --- | --- | --- | --- | ---------------------------------- | --- | --- | --- | --- |
We calculate the average optimal delta strike and tenor,
and investigate what type of put option is likely to be
selected by each method. Alternative (Ratio) Standard (Ratio)
|     |     | Alternative (Regime Lambda) |     |     | Standard (Regime Lambda) |     |     |     |
| --- | --- | --------------------------- | --- | --- | ------------------------ | --- | --- | --- |
• Alternative carry calculations tend to select put options
|     |     | 1y 25D (unhedged) |     |     | 1m 25D (unhedged) |     |     |     |
| --- | --- | ----------------- | --- | --- | ----------------- | --- | --- | --- |
with higher delta strikes, likely due to the fact that they
take into account the option smile, while the standard
10.0
Standard
approach assumes a flat implied volatility surface. Alternative
9.5
(Ratio)
(Constant)
9.0
•
The regime-dependent Lambda formulation tends to
) h 8.5
choose put options with shorter tenors, which highlights
|     | t n |     |     |     | Standard  |     |     |     |
| --- | --- | --- | --- | --- | --------- | --- | --- | --- |
o 8.0
that regime-based approaches tend to look for options  Alternative
|                                                    | m 7.5 |     |     |     | (Constant) |     |         |     |
| -------------------------------------------------- | ----- | --- | --- | --- | ---------- | --- | ------- | --- |
|                                                    | (     |     |     |     |            |     | (Ratio) |     |
| with higher Gamma, and thus adapt more quickly to  |  r    |     |     |     |            |     |         |     |
o 7.0
n
| market changes. | e   |     |           |     |     |     |     |     |
| --------------- | --- | --- | --------- | --- | --- | --- | --- | --- |
|                 | 6.5 |     | Standard  |     |     |     |     |     |
T
Alternative
|     | 6.0 |     | (Regime) |     |     |     |     |     |
| --- | --- | --- | -------- | --- | --- | --- | --- | --- |
(Regime)
5.5
5.0
|     |     | 25  |     | 30  | 35  | 40  |     | 45  |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
Delta Strike (D)
| Deutsche Bank |     |     | January 2023 |     | DB QIS Research |     |     |     |
| ------------- | --- | --- | ------------ | --- | --------------- | --- | --- | --- |
Source: DB CIB Research
| Research |     |     | Ganchi Zhang |  ganchi.zhang@db.com |     |     |     |     | 15  |
| -------- | --- | --- | ----------------------------------- | --- | --- | --- | --- | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
4. Results
Optimal Delta Strike and Tenor
This illustrates the average optimal delta strike and tenor over time, with the colorbar indicating the range of delta
strikes from 10 delta put to 40 delta put.
It seems that the optimal tenor changes significantly over time, and standard carry calculations tend to choose deep
OTM puts more frequently compared to alternative carry calculations.
| Deutsche Bank | January 2023 | DB QIS Research |     |
| ------------- | ------------ | --------------- | --- |
Source: DB CIB Research
| Research | Ganchi Zhang |  ganchi.zhang@db.com |     | 16  |
| -------- | ----------------------------------- | --- | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
4. Results
Strategy P&L
This illustrates the historical cumulative returns for various strategies.
We see that over the long term, long put strategies tend to incur losses due to their carry costs.
However, during market downturns, these strategies may provide a significant payoff. During 2020-2022, we observe
that traditional put buying programs with long tenors seemed to do well during the Covid crash, but they significantly
underperformed in 2022 compared to short tenors.
This emphasises the importance of being able to adapt to different market conditions, and we have found that using a
regime lambda formulation has shown good performance in various market conditions.
1300
|     |     | 2006-2022 |     |     |     |     | 2020-2022 |     |     |
| --- | --- | --------- | --- | --- | --- | --- | --------- | --- | --- |
1180
1200
1130
1100
1080
1000
1030
900
980
800
| 700     |                     |         |                  |         |         | 930                 |         |                         |         |
| ------- | ------------------- | ------- | ---------------- | ------- | ------- | ------------------- | ------- | ----------------------- | ------- |
| 600     |                     |         |                  |         |         | 880                 |         |                         |         |
|         |                     |         |                  |         |         | 12/2019 05/2020     | 10/2020 | 03/2021 08/2021 01/2022 | 06/2022 |
| 01/2006 | 01/2009             | 01/2012 | 01/2015          | 01/2018 | 01/2021 |                     |         |                         |         |
|         |                     |         |                  |         |         | Alternative (Ratio) |         | Standard (Ratio)        |         |
|         | Alternative (Ratio) |         | Standard (Ratio) |         |         |                     |         |                         |         |
Alternative (Regime Lambda) Standard (Regime Lambda) Alternative (Regime Lambda) Standard (Regime Lambda)
|               |                   |     |                   |     |     | 1y 25D (unhedged) |              | 1m 25D (unhedged) |     |
| ------------- | ----------------- | --- | ----------------- | --- | --- | ----------------- | ------------ | ----------------- | --- |
|               | 1y 25D (unhedged) |     | 1m 25D (unhedged) |     |     |                   |              |                   |     |
| Deutsche Bank |                   |     |                   |     |     |                   | January 2023 | DB QIS Research   |     |
Source: DB CIB Research
| Research |     |     |     |     |     |     | Ganchi Zhang |  ganchi.zhang@db.com |     | 17  |
| -------- | --- | --- | --- | --- | --- | --- | ----------------------------------- | --- | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
4. Results
Visualising Utility
By setting the pricing grid with delta strikes ranging from 10 delta to 40 delta and option tenors from 3 months to 18 months,
we can visualise our utility function under different market conditions.
We show the contour plot of utility values during two distinct periods: the Normal (Early ’19) and Covid (Early ’20) periods, with
global optima highlighted in red, which demonstrates that the regime-dependent Lambda formulation tends to favour put
options with shorter tenors during the normal period, while the Ratio formulation tends to select put options with longer tenors
during the stress period.
September 2019 March 2020
Deutsche Bank January 2023 DB QIS Research
Source: DB CIB Research
Research Ganchi Zhang | ganchi.zhang@db.com 18

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
5. Conclusion
| Deutsche Bank | January 2023                        | DB QIS Research |     |
| ------------- | ----------------------------------- | --------------- | --- |
| Research      | Ganchi Zhang |  ganchi.zhang@db.com |                 | 19  |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
5. Conclusion
This report presents a unified framework for tail risk hedging using vanilla put options, covering its
measurement, optimisation, and portfolio construction.
• Upon examining option carry, we identify several limitations of the standard calculation and consider an
alternative formulation for calculating option carry.
• In modelingthe convexity component, we consider its value by calculating the impact of a prolonged tail
stress scenario.
• We consider a conditional hedging mechanism that is designed to maximise tail protection, minimise
bleed, and take profit in a cost-effective manner.
• Our proposed tail hedging programmes are highly flexible and strike the right balance between carry and
convexity. Our findings also suggest that these approaches are suitable for use in all-weather portfolio
hedging and can be applied in various market drawdown scenarios.
Deutsche Bank January 2023 DB QIS Research
Research Ganchi Zhang | ganchi.zhang@db.com 20

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
Appendix 1
Important Disclosures
*Other information available upon request
*Prices are current as of the end of the previous trading session unless otherwise indicated and are sourced from local exchanges via Reuters, Bloomberg and
other vendors. Other information is sourced from Deutsche Bank, subject companies, and other sources. For disclosures pertainingto recommendations or
estimates made on securities other than the primary subject of this research, please see the most recently published company report or visit our global disclosure
look-up page on our website at https://research.db.com/Research/Disclosures/EquityResearchDisclosures . Aside from within this report, important risk and conflict
disclosures can also be found at https://research.db.com/Research/Disclosures/Disclaimer. Investors are strongly encouraged to review this information before
investing.
Acknowledgements
The authors of this presentation wish to acknowledge the contribution made by Wai-Chung Ip, a member of Evalueserve, a subsidiary of Deutsche Bank of research
support services.
Analyst Certification
The views expressed in this report accurately reflect the personal views of the undersigned lead analyst(s). In addition, the undersigned lead analyst(s) has not and will
not receive any compensation for providing a specific recommendation or view in this report. Ganchi Zhang.
Deutsche Bank January 2023 DB QIS Research
Research Ganchi Zhang | ganchi.zhang@db.com 21
31/01/2023 17:33:29 2010 DB Blue template

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
Additional Information
TheinformationandopinionsinthisreportwerepreparedbyDeutscheBankAGoroneofitsaffiliates(collectively'DeutscheBank').Thoughtheinformationhereinisbelievedtobereliableandhasbeenobtainedfrom
publicsourcesbelievedtobereliable,DeutscheBankmakesnorepresentationastoitsaccuracyorcompleteness.Hyperlinkstothird-partywebsitesinthisreportareprovidedforreaderconvenienceonly.Deutsche
Bankneitherendorsesthecontentnorisresponsiblefortheaccuracyorsecuritycontrolsofthosewebsites.
IfyouusetheservicesofDeutscheBankinconnectionwithapurchaseorsaleofasecuritythatisdiscussedinthisreport,orisincludedordiscussedinanothercommunication(oralorwritten)fromaDeutscheBank
analyst,DeutscheBankmayactasprincipalforitsownaccountorasagentforanotherperson.
DeutscheBankmayconsiderthisreportindecidingtotradeasprincipal.Itmayalsoengageintransactions,foritsownaccountorwithcustomers,inamannerinconsistentwiththeviewstakeninthisresearchreport.
OtherswithinDeutscheBank,includingstrategists,salesstaffandotheranalysts,maytakeviewsthatareinconsistentwiththosetakeninthisresearchreport.DeutscheBankissuesavarietyofresearchproducts,
includingfundamentalanalysis,equity-linkedanalysis,quantitativeanalysisandtradeideas.Recommendationscontainedinonetypeofcommunicationmaydifferfromrecommendationscontainedinothers,whether
asaresultofdifferingtimehorizons,methodologies,perspectivesorotherwise.DeutscheBankand/oritsaffiliatesmayalsobeholdingdebtorequitysecuritiesoftheissuersitwriteson.Analystsarepaidinpartbased
ontheprofitabilityofDeutscheBankAGanditsaffiliates,whichincludesinvestmentbanking,tradingandprincipaltradingrevenues.
Opinions,estimatesandprojectionsconstitutethecurrentjudgmentoftheauthorasofthedateofthisreport.TheydonotnecessarilyreflecttheopinionsofDeutscheBankandaresubjecttochangewithoutnotice.
DeutscheBankprovidesliquidityforbuyersandsellersofsecuritiesissuedbythecompaniesitcovers.DeutscheBankresearchanalystssometimeshaveshorter-termtradeideasthatmaybeinconsistentwithDeutsche
Bank'sexistinglonger-termratings.SometradeideasforequitiesarelistedasCatalystCallsontheResearchWebsite(https://research.db.com/Research/),andcanbefoundonthegeneralcoveragelistandalsoonthe
coveredcompany’spage.ACatalystCallrepresentsahigh-convictionbeliefbyananalystthatastockwilloutperformorunderperformthemarketand/oraspecifiedsectoroveratimeframeofnolessthantwoweeks
andnomorethanthreemonths.InadditiontoCatalystCalls,analystsmayoccasionallydiscusswithourclients,andwithDeutscheBanksalespersonsandtraders,tradingstrategiesorideasthatreferencecatalystsor
eventsthatmayhaveanear-termormedium-termimpactonthemarketpriceofthesecuritiesdiscussedinthisreport,whichimpactmaybedirectionallycountertotheanalysts'current12-monthviewoftotalreturn
orinvestmentreturnasdescribedherein.DeutscheBankhasnoobligationtoupdate,modifyoramendthisreportortootherwisenotifyarecipientthereofifanopinion,forecastorestimatechangesorbecomes
inaccurate.Coverageandthefrequencyofchangesinmarketconditionsandinbothgeneralandcompany-specificeconomicprospectsmakeitdifficulttoupdateresearchatdefinedintervals.Updatesareatthesole
discretionofthecoverageanalystoroftheResearchDepartmentManagement,andthemajorityofreportsarepublishedatirregularintervals.Thisreportisprovidedforinformationalpurposesonlyanddoesnottake
intoaccounttheparticularinvestmentobjectives,financialsituations,orneedsofindividualclients.Itisnotanofferorasolicitationofanoffertobuyorsellanyfinancialinstrumentsortoparticipateinanyparticular
tradingstrategy.Targetpricesareinherentlyimpreciseandaproductoftheanalyst’sjudgment.Thefinancialinstrumentsdiscussedinthisreportmaynotbesuitableforallinvestors,andinvestorsmustmaketheirown
informedinvestmentdecisions.Pricesandavailabilityoffinancialinstrumentsaresubjecttochangewithoutnotice,andinvestmenttransactionscanleadtolossesasaresultofpricefluctuationsandotherfactors.Ifa
financialinstrumentisdenominatedinacurrencyotherthananinvestor'scurrency,achangeinexchangeratesmayadverselyaffecttheinvestment.Pastperformanceisnotnecessarilyindicativeoffutureresults.
Performancecalculationsexcludetransactioncosts,unlessotherwiseindicated.Unlessotherwiseindicated,pricesarecurrentasoftheendoftheprevioustradingsessionandaresourcedfromlocalexchangesvia
Reuters,Bloombergandothervendors.DataisalsosourcedfromDeutscheBank,subjectcompanies,andotherparties.
TheDeutscheBankResearchDepartmentisindependentofotherbusinessdivisionsoftheBank.Detailsregardingourorganizationalarrangementsandinformationbarrierswehavetopreventandavoidconflictsof
interestwithrespecttoourresearchareavailableonourwebsite(https://research.db.com/Research/)underDisclaimer.
Macroeconomicfluctuationsoftenaccountformostoftherisksassociatedwithexposurestoinstrumentsthatpromisetopayfixedorvariableinterestrates.Foraninvestorwhoislongfixed-rateinstruments(thus
receivingthesecashflows),increasesininterestratesnaturallyliftthediscountfactorsappliedtotheexpectedcashflowsandthuscausealoss.Thelongerthematurityofacertaincashflowandthehigherthemove
inthediscountfactor,thehigherwillbetheloss.Upsidesurprisesininflation,fiscalfundingneeds,andFXdepreciationratesareamongthemostcommonadversemacroeconomicshockstoreceivers.Butcounterparty
exposure, issuer creditworthiness, client segmentation, regulation (including changes in assets holding limits for different types of investors), changes in tax policies, currency convertibility (which may constrain
currency conversion, repatriation of profits and/or liquidation of positions), and settlement issues related to local clearing houses are also important risk factors. The sensitivity of fixed-income instruments to
macroeconomicshocksmaybemitigatedbyindexingthecontractedcashflowstoinflation,toFXdepreciation,ortospecifiedinterestrates–thesearecommoninemergingmarkets.Theindexfixingsmay–by
construction–lagormis-measuretheactualmoveintheunderlyingvariablestheyareintendedtotrack.Thechoiceoftheproperfixing(ormetric)isparticularlyimportantinswapsmarkets,wherefloatingcouponrates
(i.e.,couponsindexedtoatypicallyshort-datedinterestratereferenceindex)areexchangedforfixedcoupons.FundinginacurrencythatdiffersfromthecurrencyinwhichcouponsaredenominatedcarriesFXrisk.
Optionsonswaps(swaptions)theriskstypicaltooptionsinadditiontotherisksrelatedtoratesmovements.
Derivative transactions involve numerous risks including market, counterparty default and illiquidity risk. The appropriateness of these products foruse by investors depends onthe investors' owncircumstances,
includingtheirtaxposition,theirregulatoryenvironmentandthenatureoftheirotherassetsandliabilities;assuch,investorsshouldtakeexpertlegalandfinancialadvicebeforeenteringintoanytransactionsimilartoor
inspiredbythecontentsofthispublication.Theriskoflossinfuturestradingandoptions,foreignordomestic,canbesubstantial.Asaresultofthehighdegreeofleverageobtainableinfuturesandoptionstrading,
lossesmaybeincurredthataregreaterthantheamountoffundsinitiallydeposited–uptotheoreticallyunlimitedlosses.Tradinginoptionsinvolvesriskandisnotsuitableforallinvestors.Priortobuyingorsellingan
option,investorsmustreviewthe'CharacteristicsandRisksofStandardizedOptions”,athttp://www.optionsclearing.com/about/publications/character-risks.jsp.Ifyouareunabletoaccessthewebsite,pleasecontact
yourDeutscheBankrepresentativeforacopyofthisimportantdocument.
Participantsinforeignexchangetransactionsmayincurrisksarisingfromseveralfactors,includingthefollowing:(i)exchangeratescanbevolatileandaresubjecttolargefluctuations;(ii)
thevalueofcurrenciesmaybeaffectedbynumerousmarketfactors,includingworldandnationaleconomic,politicalandregulatoryevents,eventsinequityanddebtmarketsandchanges
ininterestrates;and(iii)currenciesmaybesubjecttodevaluation orgovernment-imposedexchangecontrols,whichcouldaffectthevalueof thecurrency.Investorsin securitiessuchas
ADRs,whosevaluesareaffectedbythecurrencyofanunderlyingsecurity,effectivelyassumecurrencyrisk.
Deutsche Bank January 2023 DB QIS Research
Research Ganchi Zhang | ganchi.zhang@db.com 22

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
Unlessgoverninglawprovidesotherwise,alltransactionsshouldbeexecutedthroughtheDeutscheBankentityintheinvestor'shomejurisdiction.Asidefromwithinthisreport,importantconflictdisclosurescanalso
befoundathttps://research.db.com/Research/oneachcompany’sresearchpage.Investorsarestronglyencouragedtoreviewthisinformationbeforeinvesting.
DeutscheBank(whichincludesDeutscheBankAG,itsbranchesandaffiliatedcompanies)isnotactingasafinancialadviser,consultantorfiduciarytoyouoranyofyouragents(collectively,“You”or“Your”)with
respecttoanyinformationprovidedinthisreport.DeutscheBankdoesnotprovideinvestment,legal,taxoraccountingadvice,DeutscheBankisnotactingasyourimpartialadviser,anddoesnotexpressanyopinion
orrecommendationwhatsoeverastoanystrategies,productsoranyotherinformationpresentedinthematerials.Informationcontainedhereinisbeingprovidedsolelyonthebasisthattherecipientwillmakean
independentassessmentofthemeritsofanyinvestmentdecision,anditdoesnotconstitutearecommendationof,orexpressanopinionon,anyproductorserviceoranytradingstrategy.
Theinformationpresentedisgeneralinnatureandisnotdirectedtoretirementaccountsoranyspecificpersonoraccounttype,andisthereforeprovidedtoYouontheexpressbasisthatitisnotadvice,andYoumay
notrelyuponitinmakingYourdecision.Theinformationweprovideisbeingdirectedonlytopersonswebelievetobefinanciallysophisticated,whoarecapableofevaluatinginvestmentrisksindependently,bothin
generalandwithregardtoparticulartransactionsandinvestmentstrategies,andwhounderstandthatDeutscheBankhasfinancialinterestsintheofferingofitsproductsandservices.Ifthisisnotthecase,orifYou
areanIRAorotherretailinvestorreceivingthisdirectlyfromus,weaskthatyouinformusimmediately.
InJuly2018,DeutscheBankreviseditsratingsystemforshorttermideaswherebythebrandinghasbeenchangedtoCatalystCalls(“CC”)fromSOLARideas;theratingcategoriesforCatalystCallsoriginatedinthe
AmericasregionhavebeenmadeconsistentwiththecategoriesusedbyAnalystsglobally;andtheeffectivetimeperiodforCCshasbeenreducedfromamaximumof180daysto90days.
UnitedStates:Approvedand/ordistributedbyDeutscheBankSecuritiesIncorporated,amemberofFINRA,NFAandSIPC.AnalystslocatedoutsideoftheUnitedStatesareemployedbynon-USaffiliatesthatarenot
subjecttoFINRAregulations.
EuropeanEconomicArea(exc.UnitedKingdom):Approvedand/ordistributedbyDeutscheBankAG,ajointstockcorporationwithlimitedliabilityincorporatedintheFederalRepublicofGermanywithitsprincipal
officeinFrankfurtamMain.DeutscheBankAGisauthorizedunderGermanBankingLawandissubjecttosupervisionbytheEuropeanCentralBankandbyBaFin,Germany’sFederalFinancialSupervisoryAuthority.
UnitedKingdom:Approvedand/ordistributedbyDeutscheBankAGactingthroughitsLondonBranchatWinchesterHouse,1GreatWinchesterStreet,LondonEC2N2DB.DeutscheBankAGintheUnitedKingdomis
authorisedbythePrudentialRegulationAuthorityandissubjecttolimitedregulationbythePrudentialRegulationAuthorityandFinancialConductAuthority.Detailsabouttheextentofourauthorisationandregulation
areavailableonrequest.
HongKongSAR:DistributedbyDeutscheBankAG,HongKongBranch,exceptforanyresearchcontentrelatingtofuturescontractswithinthemeaningoftheHongKongSecuritiesandFuturesOrdinanceCap.571.
Researchreportsonsuchfuturescontractsarenotintendedforaccessbypersonswhoarelocated,incorporated,constitutedorresidentinHongKong.Theauthor(s)ofaresearchreportmaynotbelicensedtocarry
onregulated activities inHongKong, and ifnot licensed,donot holdthemselves out as being able todoso. The provisions set out above inthe 'Additional Information' section shall apply to the fullest extent
permissiblebylocallawsandregulations,includingwithoutlimitationtheCodeofConductforPersonsLicensedorRegisteredwiththeSecuritiesandFuturesCommission.Thisreportisintendedfordistributiononly
to'professionalinvestors'asdefinedinPart1ofScheduleoftheSFO.Thisdocumentmustnotbeactedorreliedonbypersonswhoarenotprofessionalinvestors.Anyinvestmentorinvestmentactivitytowhichthis
documentrelatesisonlyavailabletoprofessionalinvestorsandwillbeengagedonlywithprofessionalinvestors.
India:PreparedbyDeutscheEquitiesIndiaPrivateLimited(DEIPL)havingCIN:U65990MH2002PTC137431andregisteredofficeat14thFloor,TheCapital,C-70,GBlock,BandraKurlaComplexMumbai(India)400051.
Tel:+912271804444.ItisregisteredbytheSecuritiesandExchangeBoardofIndia(SEBI)asaStockbrokerbearingregistrationno.:INZ000252437;MerchantBankerbearingSEBIRegistrationno.:INM000010833
andResearchAnalystbearingSEBIRegistrationno.:INH000001741.DEIPLmayhavereceivedadministrativewarningsfromtheSEBIforbreachesofIndianregulations.DeutscheBankand/oritsaffiliate(s)mayhave
debtholdingsorpositionsinthesubjectcompany.Withregardtoinformationonassociates,pleaserefertothe“Shareholdings”sectionintheAnnualReportat:https://www.db.com/ir/en/annual-reports.htm.
Japan:Approvedand/ordistributedbyDeutscheSecuritiesInc.(DSI).Registrationnumber-RegisteredasafinancialinstrumentsdealerbytheHeadoftheKantoLocalFinanceBureau(Kinsho)No.117.Memberof
associations:JSDA,TypeIIFinancialInstrumentsFirmsAssociationandTheFinancialFuturesAssociationofJapan.Commissionsandrisksinvolvedinstocktransactions-forstocktransactions,wechargestock
commissionsandconsumptiontaxbymultiplyingthetransactionamountbythecommissionrateagreedwitheachcustomer.Stocktransactionscanleadtolossesasaresultofsharepricefluctuationsandother
factors.Transactionsinforeignstockscanleadtoadditionallossesstemmingfromforeignexchangefluctuations.Wemayalsochargecommissionsandfeesforcertaincategoriesofinvestmentadvice,productsand
services.Recommendedinvestmentstrategies,productsandservicescarrytheriskoflossestoprincipalandotherlossesasaresultofchangesinmarketand/oreconomictrends,and/orfluctuationsinmarketvalue.
Before deciding on the purchase of financial products and/or services, customers should carefully read the relevant disclosures, prospectuses and other documentation. 'Moody's', 'Standard Poor's', and 'Fitch'
mentionedinthisreportarenotregisteredcreditratingagenciesinJapanunlessJapanor'Nippon'isspecificallydesignatedinthenameoftheentity.ReportsonJapaneselistedcompaniesnotwrittenbyanalystsof
DSIarewrittenbyDeutscheBankGroup'sanalystswiththecoveragecompaniesspecifiedbyDSI.SomeoftheforeignsecuritiesstatedonthisreportarenotdisclosedaccordingtotheFinancialInstrumentsand
ExchangeLawofJapan.TargetpricessetbyDeutscheBank'sequityanalystsarebasedona12-monthforecastperiod..
Korea:DistributedbyDeutscheSecuritiesKoreaCo.
SouthAfrica:DeutscheBankAGJohannesburgisincorporatedintheFederalRepublicofGermany(BranchRegisterNumberinSouthAfrica:1998/003298/10).
Deutsche Bank January 2023 DB QIS Research
Research Ganchi Zhang | ganchi.zhang@db.com 23

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:34+00:00. DO NOT REDISTRIBUTE
Singapore:ThisreportisissuedbyDeutscheBankAG,SingaporeBranch(OneRafflesQuay#18-00SouthTowerSingapore048583,6564238001),whichmaybecontactedinrespectofanymattersarisingfrom,orin
connectionwith,thisreport.WherethisreportisissuedorpromulgatedbyDeutscheBankinSingaporetoapersonwhoisnotanaccreditedinvestor,expertinvestororinstitutionalinvestor(asdefinedintheapplicable
Singaporelawsandregulations),theyacceptlegalresponsibilitytosuchpersonforitscontents.
Taiwan:Informationonsecurities/investmentsthattradeinTaiwanisforyourreferenceonly.Readersshouldindependentlyevaluateinvestmentrisksandaresolelyresponsiblefortheirinvestmentdecisions.Deutsche
Bank research may not be distributed to the Taiwan public media orquoted or used by the Taiwan public media without written consent. Information on securities/instruments that do not trade in Taiwan is for
informationalpurposesonlyandisnottobeconstruedasarecommendationtotradeinsuchsecurities/instruments.DeutscheSecuritiesAsiaLimited,TaipeiBranchmaynotexecutetransactionsforclientsinthese
securities/instruments.
Qatar:DeutscheBankAGintheQatarFinancialCentre(registeredno.00032)isregulatedbytheQatarFinancialCentreRegulatoryAuthority.DeutscheBankAG-QFCBranchmayundertakeonlythefinancialservices
activitiesthatfallwithinthescopeofitsexistingQFCRAlicense.ItsprincipalplaceofbusinessintheQFC:QatarFinancialCentre,Tower,WestBay,Level5,POBox14928,Doha,Qatar.Thisinformationhasbeen
distributedbyDeutscheBankAG.RelatedfinancialproductsorservicesareonlyavailableonlytoBusinessCustomers,asdefinedbytheQatarFinancialCentreRegulatoryAuthority.
Russia:Theinformation,interpretationandopinionssubmittedhereinarenotinthecontextof,anddonotconstitute,anyappraisalorevaluationactivityrequiringalicenseintheRussianFederation.
KingdomofSaudiArabia:DeutscheSecuritiesSaudiArabia(DSSA)isaclosedjointstockcompanyauthorizedbytheCapitalMarketAuthorityoftheKingdomofSaudiArabiawithalicensenumber(No.37-07073)to
conductthefollowingbusinessactivities:Dealing,Arranging,Advising,andCustodyactivities.DSSAregisteredofficeisatFaisaliahTower,17thfloor,KingFahadRoad-AlOlayaDistrictRiyadh,KingdomofSaudi
ArabiaP.O.Box301806.
UnitedArabEmirates:DeutscheBankAGintheDubaiInternationalFinancialCentre(registeredno.00045)isregulatedbytheDubaiFinancialServicesAuthority.DeutscheBankAG-DIFCBranchmayonlyundertake
thefinancialservicesactivitiesthatfallwithinthescopeofitsexistingDFSAlicense.PrincipalplaceofbusinessintheDIFC:DubaiInternationalFinancialCentre,TheGateVillage,Building5,POBox504902,Dubai,
U.A.E.ThisinformationhasbeendistributedbyDeutscheBankAG.RelatedfinancialproductsorservicesareavailableonlytoProfessionalClients,asdefinedbytheDubaiFinancialServicesAuthority.
AustraliaandNewZealand:Thisresearchisintendedonlyfor"wholesaleclients"withinthemeaningoftheAustralianCorporationsActandNewZealandFinancialAdvisorsAct,respectively.PleaserefertoAustralian
specific researchdisclosures and related informationat https://www.dbresearch.com/PROD/RPS_EN-PROD/PROD0000000000521304.xhtml.Where researchrefers toany particular financial product recipients of the
researchshouldconsideranyproductdisclosurestatement,prospectusorotherapplicabledisclosuredocumentbeforemakinganydecisionaboutwhethertoacquiretheproduct.Inpreparingthisreport,theprimary
analystoranindividualwhoassistedinthepreparationofthisreporthaslikelybeenincontactwiththecompanythatisthesubjectofthisresearchforconfirmation/clarificationofdata,facts,statements,permissionto
use company-sourced material in the report, and/or site-visit attendance. Without prior approval from Research Management, analysts may not accept from current orpotential Banking clients the costs of travel,
accommodations,orotherexpenses incurredbyanalystsattendingsite visits,conferences,socialevents,andthelike.Similarly,withoutpriorapprovalfromResearchManagement andAnti-BriberyandCorruption
(“ABC”)team,analystsmaynotacceptperksor otheritemsofvaluefortheirpersonalusefromissuerstheycover.
Additionalinformationrelativetosecurities,otherfinancialproductsorissuersdiscussedinthisreportisavailableuponrequest.Thisreportmaynotbereproduced,distributedorpublishedwithoutDeutscheBank'sprior
writtenconsent.
Backtested, hypothetical or simulated performance results have inherent limitations. Unlike an actual performance record based on trading actual client portfolios, simulated results are achieved by means of the
retroactiveapplicationofabacktestedmodelitselfdesignedwiththebenefitofhindsight.Takingintoaccounthistoricaleventsthebacktestingofperformancealsodiffersfromactualaccountperformancebecausean
actualinvestmentstrategymaybeadjustedanytime,foranyreason,includingaresponsetomaterial,economicormarketfactors.Thebacktestedperformanceincludeshypotheticalresultsthatdonotreflectthe
reinvestmentofdividendsandotherearningsorthedeductionofadvisoryfees,brokerageorothercommissions,andanyotherexpensesthataclientwouldhavepaidoractuallypaid.Norepresentationismadethatany
trading strategy or account will or is likely to achieve profits or losses similar to those shown. Alternative modeling techniques or assumptions might produce significantly different results and prove to be more
appropriate.Pasthypotheticalbacktestresultsareneitheranindicatornorguaranteeoffuturereturns.Actualresultswillvary,perhapsmaterially,fromtheanalysis.
ThemethodforcomputingindividualE,S,GandcompositeESGscoressetforthhereinisanovelmethoddevelopedbytheResearchdepartmentwithinDeutscheBankAG,computedusingasystematicapproach
withouthumanintervention.Differentdataproviders,marketsectorsandgeographiesapproachESGanalysisandincorporatethefindingsinavarietyofways.Assuch,theESGscoresreferredtohereinmaydifferfrom
equivalentratingsdevelopedandimplementedbyotherESGdataprovidersinthemarketandmayalsodifferfromequivalentratingsdevelopedandimplementedbyotherdivisionswithintheDeutscheBankGroup.Such
ESGscoresalsodifferfromotherratingsandrankingsthathavehistoricallybeenappliedinresearchreportspublishedbyDeutscheBankAG.Further,suchESGscoresdonotrepresentaformalorofficialviewof
DeutscheBankAG.
It should be noted that the decision to incorporate ESG factors into any investment strategy may inhibit the ability to participate in certain investment opportunities that otherwise would be consistent with your
investmentobjectiveandotherprincipalinvestmentstrategies.ThereturnsonaportfolioconsistingprimarilyofsustainableinvestmentsmaybelowerorhigherthanportfolioswhereESGfactors,exclusions,orother
sustainabilityissuesarenotconsidered,andtheinvestmentopportunitiesavailabletosuchportfoliosmaydiffer.CompaniesmaynotnecessarilymeethighperformancestandardsonallaspectsofESGorsustainable
investingissues;thereisalsonoguaranteethatanycompanywillmeetexpectationsinconnectionwithcorporateresponsibility,sustainability,and/orimpactperformance.
Copyright©2023DeutscheBankAG
Deutsche Bank January 2023 DB QIS Research
Research Ganchi Zhang | ganchi.zhang@db.com 24