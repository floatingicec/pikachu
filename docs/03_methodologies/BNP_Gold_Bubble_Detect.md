FOCUS
Detecting bubbles: A case study with gold
Gold’s dramatic surge over the last year has led us to
BNP PARIBAS GLOBAL MARKETS APP:
explore how to model this price action beyond our current
SCAN THE QR CODE TO READ OUR PUBLICATIONS ON OUR MOBILE APP
framework of valuation metrics, CTA data and positioning
measures. In this paper we explore and calibrate a model
KEY MESSAGES
for detecting and trading bubbles. The aim is to detect
both when a bubble is forming and when it is likely to
We explore the concept of modelling bubbles, starting
burst to guide how exposure to the asset class (gold in
with a focus on gold given its dramatic price rise over
this case) might be increased or moderated to best effect.
the last 12 months.
Modelling bubbles: We implement a common model for
We apply a model known as LPPLS to gold’s price
What is saying currently for gold? It
bubbles called Log-Periodic Power Law Singularity
action. This measures the extent to which price action appears in a bubble, but not yet one
fits a mathematical equation for a bubble. (LPPLS). The model works by fitting to the daily price of that can be confidently identified to
an asset a mathematical equation that defines bubble burst. We make conclusion based on
This is a computationally intensive model to fit. We price action. Multiple variations of these bubble equations the LPPLS confidence indicator
calibrate the model based on maximising profitability of are fitted to the data. The higher the number of equations currently at 0.64. To put into a
historical context, there have been
a trading strategy and using a surrogate regression that have a good fit, the higher the ‘confidence’ that the
four occasions over the past 20 years
tree model for the hyperparameterisation. asset is in a bubble. When this confidence is very high, it when gold has shown the same or
has been shown to be a leading signal that the bubble greater amount of bubble behaviour.
Our framework results in three states: No bubble, early-
On only two of these occasions the
may be about to burst, or at least pause its expansion.
stage bubble and late-stage bubble. After the recent gold price declined by more than 4%
decline, gold rests in the no bubble stage, suggesting As a result, we think the LPPLS Confidence Indicator over the following month. Based on
scope for further gains. (CI) can be used to inform trading decisions based on this analysis it appears that it is too
soon to predict a bursting of a bubble
where an asset lies between the no-bubble, early-stage that may cause a re-coupling with our
Fig. 1: Bubble Confidence Indicator for gold
bubble or late-stage bubble categories (Figure 2). fair-value measures for gold.
The challenge of fitting the model: We extend the
current literature by implementing hyperparameterisation
of the model based on the profitability of a trading model
(rather than based on a statistical fit). We use a surrogate
regression tree model to reduce the computation time of
the calibration from several weeks of run-time to several
days. In less technical terms, we calibrated the
specification of the model for gold using a second model
to predict which specification would deliver the best
trading performance.
Sources: Bloomberg, Macrobond, BNP Paribas.
Gold appears in a no bubble stage: The LPPLS
Fig. 2: Conditional gold strategy Sharpe ratio
Confidence Indicator, which currently stands at 0,
Confidence
CI ≤0.1 CI >0.1 – ≤0.7 CI >0.7 signals that gold is in the “no-bubble” phase of the cycle,
indicator (CI)
leading the model to favor a long position. Since the start
Bubble stage No bubble Early-stage Late-stage of March2026, a sell-off in gold has driven the LPPLS
confidence score down from an extreme value of 1 to the
Conditional
0.27 1.84 -0.53
Sharpe ratio present 0, indicating that the bubble has likely burst. As
The CI splits gold price behavior into three regimes:a neutral phase market conditions develop, the indicator will continue to
(CI<0.1) where a long-only strategy delivers a Sharpe of 0.27, an update, providing a real-time view of whether bubble
‘early-stage bubble’ regime (0.1<CI≤0.7) that boosts the Sharpe to 1.84
dynamics are re-forming.
and a ‘late-stage bubble’ (CI>0.7) where crash risk sharply rises and
Sharpe turns negative, falling to −0.53. Source: BNP Paribas.
Enrico Stanga, Macro Quant Analyst | BNP Paribas Portugal Branch | Michael Sneyd, Head of Cross-Asset and Macro Quantitative
& Derivatives Strategy | BNP Paribas London Branch | Nuno Deus Silvestre, EQD Quantitative Strategist | BNP Paribas Portugal
Branch | Oleksandr Tsymbalov, Macro Quantitative Strategist and Head of Quant Analysts . Please refer to important information at
the end of the report and MAR disclosures.
FOCUS 27/03/2026 1

Detecting bubbles through price behaviour
Our approach for detecting bubbles leverages the work of  Fig. 1: LPPLS model equation
| Qun  Zhang,  | Qunzhi  |     | Zhang  | and  | Didier  Sornette,   |     |     |     |     |
| ------------ | ------- | --- | ------ | ---- | ------------------- | --- | --- | --- | --- |
−𝑡|𝑚
published in Early Warning Signals of Financial Crises  𝐸[ln𝑝(𝑡)]= 𝐴+𝐵|𝑡
𝑐
with  Multi-Scale  Quantile  Regressions of  Log-Periodic  −𝑡|𝑚cos
|     |     |     |     |     |     |     | +𝐶 |𝑡 | 𝜔ln 𝑡 −𝑡 |     |
| --- | --- | --- | --- | --- | --- | --- | ----- | -------- | --- |
|     |     |     |     |     |     |     | 1 𝑐   | 𝑐        |     |
Power Law Singularities (2016). This paper provides a  −𝑡|𝑚sin
|     |     |     |     |     |     |     | +𝐶 2 |𝑡 𝑐 | 𝜔ln 𝑡 𝑐 −𝑡 |     |
| --- | --- | --- | --- | --- | --- | --- | --------- | ---------- | --- |
framework for detecting bubbles in assets based on their
| price  action.  | The  | model  | works  | by  | drawing  | on  the  |     |     |     |
| --------------- | ---- | ------ | ------ | --- | -------- | -------- | --- | --- | --- |
Where:
tendency for asset prices in a bubble regime to repeat
▪ 𝐴 gives the terminal log-price at the critical time 𝑡
| certain behaviours: |     |     |     |     |     |     |     |     | 𝑐   |
| ------------------- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
▪ 𝐵 controls the amplitude of the power law
| ▪ Building  | momentum:  |     | A   | bubble  | is  most  | clearly  |     |     |     |
| ----------- | ---------- | --- | --- | ------- | --------- | -------- | --- | --- | --- |
acceleration
defined as an upward move in price as momentum
builds. The rise of the asset price attracts further
▪ 𝐶 controls the log-periodic oscillations
asset flows, which pushes the asset price up further.
A positive feedback loop is created.  Sources: BNP Paribas. Check the appendix for the full model equation.
| ▪ Periodic  | oscillation:  |     | Another  | defining  | feature  | of  |     |     |     |
| ----------- | ------------- | --- | -------- | --------- | -------- | --- | --- | --- | --- |
bubbles  can  be  found  in  short  periods  of  price  Fig. 2: Illustrative chart to show LPPLS-based theoretical
bubble pattern
drawdown, creating mini boom-bust cycles. Typical
Increasing frequency of cycles
| price  | behaviour  | in  | bubbles  | is  that  | the  peaks  | and  |     |     |     |
| ------ | ---------- | --- | -------- | --------- | ----------- | ---- | --- | --- | --- |
troughs of these cycles become more pronounced,
and the frequency of the cycles increases, until a
‘critical time’ at which the bubble can no longer be
sustained.
e
c
| Mathematically this process is described in the equation  |     |     |     |     |     | irP |     |     |     |
| --------------------------------------------------------- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
in Figure 1. An illustrative example is shown in Figure 2.
The LPPLS approach fits this equation many times, over
different time horizons. Within each lookback window,
(set at 120, 90 and 60-days by default, but optimised in
| our model), the equation above is fitted to determine  |     |     |     |     |     |     |     | Time |     |
| ------------------------------------------------------ | --- | --- | --- | --- | --- | --- | --- | ---- | --- |
whether the price action can be explained by typical
Sources: BNP Paribas.
| bubble behaviour. The output is the LPPLS Confidence |     |     |     |     |     |     |     |     |     |
| ---------------------------------------------------- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
Indicator,  which  is  based  on  the  proportion  of  these  Fig. 3: Example of fits of LPPLS equations for gold
models that can suitably explain the price action.
8.5
| How to use the LPPLS Confidence |     |     |     |     |  Indicator (CI):  |     |     |     |     |
| ------------------------------- | --- | --- | --- | --- | ----------------- | --- | --- | --- | --- |
8
We use the CI to signal which stage of the bubble cycle
| an  asset  | is  currently  |     | in,  which  | then  | forms  | neutral,  |     |     |     |
| ---------- | -------------- | --- | ----------- | ----- | ------ | --------- | --- | --- | --- |
7.5
overweight or underweight recommendations as noted on
| the previous page. We also observe that when gold has  |     |     |     |     |     | 7   |     |     |     |
| ------------------------------------------------------ | --- | --- | --- | --- | --- | --- | --- | --- | --- |
been in a bubble, our other traditional model outputs –
6.5
based on short-term valuations and positioning – show
| less predictability.  |     |     |     |     |     | 6   |     |     |     |
| --------------------- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
The usefulness of the indicator can be summarised by
5.5
this historical performance conditional on the level of the  2000 2005 2010 2015 2020 2025
| LPPLS Confidence |     |  Indicator. Performance is strongest  |     |     |     |     |           |      |      |
| ---------------- | --- | ------------------------------------- | --- | --- | --- | --- | --------- | ---- | ---- |
|                  |     |                                       |     |     |     |     | Log-price | 2025 | 2020 |
when the indicator is between 0.1 and 0.7 (early-stage
|     |     |     |     |     |     |     | 2015 | 2010 | 2005 |
| --- | --- | --- | --- | --- | --- | --- | ---- | ---- | ---- |
bubble), but negative when greater than 0.7 (late-stage
Sources: Bloomberg, Macrobond, BNP Paribas.
bubble). This confirms the intended behaviour.
|              |     |     |     |     | EM – LOCAL EYES FOR A GLOBAL VIEW |     |     |              | 27/03/2026 2 |
| ------------ | --- | --- | --- | --- | --------------------------------- | --- | --- | ------------ | ------------ |
| keep page    |     |     |     |     |                                   |     |     |              | keep page    |
| margin clear |     |     |     |     |                                   |     |     | margin clear |              |
keep page
gutter clear

Historic performance of detecting bubbles
We optimise the fit of the LPPLS model by evaluating its  Fig. 1: Stylised statistics – 1977–2026
parameters  based  on  the  performance  of  a  trading  LPPLS strategy vs buy-and-hold
strategy.  The  process  of  fitting  these  parameters  Statistics LPPLS strategy  Buy-and-hold
(commonly known as hyper-parameters) is discussed on
|     |     |     |     |     |     |     | Sharpe ratio | 0.61 | 0.48 |
| --- | --- | --- | --- | --- | --- | --- | ------------ | ---- | ---- |
page 4. The trading strategy we used here doubles the
|                                            |     |     |     |     |     |             | Total return | 32,565% | 3,705% |
| ------------------------------------------ | --- | --- | --- | --- | --- | ----------- | ------------ | ------- | ------ |
| long gold exposure as the LPPLS Confidence |     |     |     |     |     |  Indicator  |              |         |        |
rises from 0.1 to 0.7, then flips to a short position when  Bubble ratio 12.7%
|     |     |     |     |     |     |     | Avg trades per year | 1.9 |     |
| --- | --- | --- | --- | --- | --- | --- | ------------------- | --- | --- |
the indicator is >0.7.
|        |           |              |     |                |     |       | Avg trade length (days) | 133 |     |
| ------ | --------- | ------------ | --- | -------------- | --- | ----- | ----------------------- | --- | --- |
| LPPLS  | strategy  | outperforms  |     | buy-and-hold:  |     | When  |                         |     |     |
Past performance is not an indication of future performance.
compared with a simple long-gold position (Figure1), the  Sources: BNP Paribas.
selected LPPLS strategy achieved a Sharpe ratio of 0.61
Fig. 2: Gold price dynamics around a CI of >0.7
over the full sample (from 1977 to 2026), versus 0.48 for
| buy-and-hold.  |     | On  average  | it  | initiated  | fewer  | than  two  |     |     |     |
| -------------- | --- | ------------ | --- | ---------- | ------ | ---------- | --- | --- | --- |
1.08
trades per year, each lasting about 133 days, indicating
1.03
| to  us  a  | viable  | signal-generation  |     | process  | that  | should  | re  |     |     |
| ---------- | ------- | ------------------ | --- | -------- | ----- | ------- | --- | --- | --- |
ilp 0 . 9 8
| r e m a in   | s ta b l e   | t h r o u g   | h   t im e . |   T h e   b u     | b b l e - id | e n ti fic a ti o n   | itlu      |     |     |
| ------------ | ------------ | ------------- | ------------ | ----------------- | ------------ | --------------------- | --------- | --- | --- |
| p h as e s   | (e a rl y -  |   a n d   l a | te - s ta g  | e )  t o g e th e | r   r e p    | re s e n t  o n l y   | m 0 . 9 3 |     |     |
 e
c irP 0.88
12.7% of the observations, meaning the strategy spends
| most of the time in a long-only stance. |     |     |     |     |     |     | 0.83 |     |     |
| --------------------------------------- | --- | --- | --- | --- | --- | --- | ---- | --- | --- |
0.78
Bubbles detected: Four distinct bubble periods emerge  t-25 t-20 t-15 t-10 t-5 t+0 t+5 t+10 t+15 t+20
from  this  process,  and  according  to  the  model,  a  Days
short-gold position would have generated the following  Nov '78 Mar '03 Jun '25
Dec '25 Average
returns at those moments:+17.5% in November 1978,  Past performance is not an indication of future performance.
+5% around March 2003, −1% in June 2025, and −2.6%  Sources: Bloomberg, BNP Paribas.
| in  December  |     | 2025.  | Figure  | 2  visualises  |     | the  price  |     |     |     |
| ------------- | --- | ------ | ------- | -------------- | --- | ----------- | --- | --- | --- |
Fig. 3: LPPLS strategy performance vs buy-and-hold
dynamics: the gold price climbs toward the ‘critical time’,
| the  LPPLS  | Confidence |     |   Indicator  | (CI)  | breaches  | its  |     |     |     |
| ----------- | ---------- | --- | ------------ | ----- | --------- | ---- | --- | --- | --- |
threshold, and the market enters the late-stage bubble
phase, after which the price, on average, tends towards a
decline.
Cumulative return comparison: Figure3 plots the ratio
of LPPLS strategy cumulative returns and max drawdown
to the same for the long-gold benchmark. Over the period
we tested, the LPPLS approach outperformed the buy-
| and-hold  | benchmark,  |     | producing  | a   | positively-skewed  |     |     |     |     |
| --------- | ----------- | --- | ---------- | --- | ------------------ | --- | --- | --- | --- |
distribution of excess returns.
Past performance is not an indication of future performance. Sources:
Bloomberg, Macrobond, BNP Paribas.
Fig. 4: Gold log-price vs LPPLS Confidence  Indicator
Sources: Bloomberg, Macrobond, BNP Paribas.
|              |     |     |     |     | EM – LOCAL EYES FOR A GLOBAL VIEW |     |     |     | 27/03/2026 3 |
| ------------ | --- | --- | --- | --- | --------------------------------- | --- | --- | --- | ------------ |
| keep page    |     |     |     |     |                                   |     |     |     | keep page    |
| margin clear |     |     |     |     |                                   |     |     |     | margin clear |
keep page
gutter clear

Finding optimal hyperparameters with a surrogate model
Unlike model parameters – which are learned from the Fig. 1: Specification of LPPLS model
data during training – hyperparameters are presets that
Definition of hyperparameters
govern how the model learns (e.g. window size, damping,
threshold levels or minimum cycles). These can
Window size: [250, 750]
dramatically influence the LPPLS model’s behaviour and
Smallest window size: [250, 500]
its resulting performance. Our goal is to select the
hyperparameters which allow the LPPLS to best Minimum cycles: [0.5, 3.5]
represent the price action of gold. Minimum damping: [0, 0.5]
Lower threshold: [0.1, 0.8]
Definition of hyperparameters: There are six
hyperparameters to be evaluated: Upper threshold: [0.2, 1]
▪ Window size: Length (in observations) of the outer
sliding window supplied to the LPPLS algorithm
▪ Smallest window size: Minimum length allowed for Preliminary optimisation of hyperparameters using
the inner windows as the outer window is grid search
progressively shortened
Compute nested fits based on window sizes
▪ Minimum cycles: Requires enough log-periodic
cycles; a higher/lower value makes the bubble
detection indicator more restrictive/looser signal
Compute LPPLS Confidence Indicator based on
▪ Minimum damping: Sets the damping of the
cycle and damping parameters
deterministic trend versus the oscillatory component
▪ Lower threshold: When the confidence indicator
crosses this level, the bubble is considered early
stage, and the strategy goes long with 2× leverage Generate signals based on threshold parameters
▪ Upper threshold: When the indicator rises above this
level, the up-trend is judged to be overdone and the
strategy shorts 1×.
Optimize the Sharpe ratio via surrogate model
A grid search is run on these parameters. The Sharpe
ratio of the trading performance is saved. Train decision tree based on performance and
hyperparameter selection
Optimisation of hyperparameters with a surrogate
model: To find the optimal hyperparameters in a more
efficient way than a comprehensive grid search or
random search, we use a surrogate model approach.
Extract from model predicted hyperparameters
This involves estimating a regression tree that is trained
that may provide the best performance
on the Sharpe ratios and parameters in the initial grid
search. This model is then queried to find which
parameters should, in theory, maximise the Sharpe ratio.
Rince and repeat: The optimal hyperparameters Final optimisation of hyperparameters
suggested by the surrogate model are used in the next
round of grid searching. We then redefine the Define
hyperparameters by constructing a low–center–high three-point grid
interval around each suggested hyperparameter value,
using ±half-sigma as the bounds. The result of this x3
additional grid searching is added into the regression tree
surrogate model to improve its fit. Extract optimal Re-run
parameters optimisation
This process is repeated three times, each iteration
refining the parameters akin to gradient descent.
Source: BNP Paribas
EM – LOCAL EYES FOR A GLOBAL VIEW 27/03/2026 4
keep page keep page
margin clear margin clear
keep page
gutter clear

What we learn from the selected hyperparameters
What is the best combination of hyperparameters?
|     |     |     |     | Fig. 1: Statistics of the average LPPLS Confidence |     |     |     |
| --- | --- | --- | --- | -------------------------------------------------- | --- | --- | --- |
To pinpoint the optimal hyperparameter combination, we
Indicators of the top n gold strategies
begin  by  scanning  the  entire  pool  of  backtested  80 0.62
| strategies. By averaging the top n LPPLS Confidence |     |     |     | 70  |     |     |     |
| --------------------------------------------------- | --- | --- | --- | --- | --- | --- | --- |
0.60
| Indicators, we can smooth out noise and avoid unstable  |     |     |     | 60  |     |     |     |
| ------------------------------------------------------- | --- | --- | --- | --- | --- | --- | --- |
0.58
| signals. Figure 1 illustrates how the Sharpe ratio and total  |     |     |     | d n50 |     |     |     |
| ------------------------------------------------------------- | --- | --- | --- | ----- | --- | --- | --- |
a
| return decay as n grows when the strategy is based on  |     |     |     | s     |     |     |      |
| ------------------------------------------------------ | --- | --- | --- | ----- | --- | --- | ---- |
|                                                        |     |     |     | u40 o |     |     | 0.56 |
h
| this averaged set of confidence indicators. |     |     |     | T30 |     |     |     |
| ------------------------------------------- | --- | --- | --- | --- | --- | --- | --- |
0.54
20
| The  final  | model  is  then  | derived  by  | averaging  the  |     |     |     |     |
| ----------- | ---------------- | ------------ | --------------- | --- | --- | --- | --- |
0.52
10
parameter values of the 30 strategies that posted the
|                  |          |                         |      | 0       |          |             | 0.50    |
| ---------------- | -------- | ----------------------- | ---- | ------- | -------- | ----------- | ------- |
| highest  Sharpe  | ratios,  | thereby  consolidating  | the  |         |          |             |         |
|                  |          |                         |      | 5 15 25 | 35 45 55 | 65 75 85 95 | 105 115 |
best-performing strategies into a single, robust approach. Number of top strategies
|     |     |     |     | Total return (lhs) |     | Sharpe ratio (rhs) |     |
| --- | --- | --- | --- | ------------------ | --- | ------------------ | --- |
Our optimisation of the LPPLS hyperparameters yields
the configuration partially detailed in Figure 2. Some  Sources: BNP Paribas.
important takeaways include:
Fig. 2: Selected hyperparameters
▪ The optimal window size is noticeably larger than the
|     |     |     |     | Parameters |     | Top 30 strategies |     |
| --- | --- | --- | --- | ---------- | --- | ----------------- | --- |
values commonly used in broader LPPLS literature,
reflecting  the  prolonged  rallies  typical  of  precious  Window size (days) 500–563
metals markets.
|     |     |     |     | Smallest window size (days) |     | 227–289 |     |
| --- | --- | --- | --- | --------------------------- | --- | ------- | --- |
▪ The constraints around minimum cycles and minimum
|     |     |     |     | Minimum cycles before ‘critical time’ |     | 0.5–2.0 |     |
| --- | --- | --- | --- | ------------------------------------- | --- | ------- | --- |
damping look relatively relaxed; allowing a modest  Minimum damping (relative score) 0.2–0.5
| amount  | of  noise  into  | the  CI  seems  | to  improve  |                     |     |     |     |
| ------- | ---------------- | --------------- | ------------ | ------------------- | --- | --- | --- |
|         |                  |                 |              | Lower CI threshold  |     |     | 0.1 |
sensitivity to the early build-up of a bubble, which can  Upper CI threshold 0.7
| allow  the  | strategy  to  capture  | upward  | momentum  |     |     |     |     |
| ----------- | ---------------------- | ------- | --------- | --- | --- | --- | --- |
Sources: BNP Paribas.
before the crash.
▪ The lower and upper thresholds are pushed to the
Fig. 3: Conditional gold strategy statistics
extremes: entry is at a very low CI level (0.1) while the
‘growth-overdone’’ signal appears only at a relatively  Statistics CI ≤0.1 CI >0.1 – ≤0.7 CI >0.7
high CI (0.7), providing a clear, infrequent exit cue.
|     |     |     |     | Sharpe Ratio | 0.27 | 1.84 | -0.53 |
| --- | --- | --- | --- | ------------ | ---- | ---- | ----- |
Regime-based LPPLS trading performance on gold:  Volatility 1.2% 1.4% 2.1%
The CI allows us to separate gold-price dynamics into
|     |     |     |     | Skew | -0.07 | 1.54 | -0.79 |
| --- | --- | --- | --- | ---- | ----- | ---- | ----- |
three different regimes. When the CI is below 0.1 the
|     |     |     |     | Max Drawdown | -75.6% | -25.2% | -12.5% |
| --- | --- | --- | --- | ------------ | ------ | ------ | ------ |
price series does not satisfy the mathematical conditions
Sources: BNP Paribas.
for a bubble; the market is essentially neutral and a
simple long-only position produces a modestly positive
Sharpe ratio of about 0.27. Fig. 4: LPPLS strategy vs buy-and-hold
| In  the  intermediate  | range,  | between  >0.1  | and  ≤0.7,  |     |     |     |     |
| ---------------------- | ------- | -------------- | ----------- | --- | --- | --- | --- |
conditioning exposure on this ‘early-stage bubble’ interval
yields a dramatically higher Sharpe ratio of 1.84 and a
pronounced right-tailed skew, reflecting occasional large
upside moves.
Once the CI exceeds 0.7 the system is deemed to be in
| the  ‘late-stage  | bubble’  phase,  | a  period  | in  which  the  |     |     |     |     |
| ----------------- | ---------------- | ---------- | --------------- | --- | --- | --- | --- |
probability of a crash rises sharply; trading in this regime
leads to a negative Sharpe ratio and left-skewed returns,
The resulting yearly information ratios are largely positive
| over the full history (Figure  |     | 4). We see this consistent  |     |     |     |     |     |
| ------------------------------ | --- | --------------------------- | --- | --- | --- | --- | --- |
outperformance as a practical validation of the LPPLS
Sources: Macrobond, BNP Paribas.
framework.
|              |     | EM – LOCAL EYES FOR A GLOBAL VIEW |     |     |     |              | 27/03/2026 5 |
| ------------ | --- | --------------------------------- | --- | --- | --- | ------------ | ------------ |
| keep page    |     |                                   |     |     |     |              | keep page    |
| margin clear |     |                                   |     |     |     | margin clear |              |
keep page
gutter clear

| Appendix: LPPLS model and Confidence |     |     |     |     |  Indicator |     |     |
| ------------------------------------ | --- | --- | --- | --- | ---------- | --- | --- |
Log-Periodic Power Law Singularity (LPPLS)  LPPLS Confidence  Indicator [3]
model [1]
|     |     |     |     | The LPPLS Confidence |  Indicator is defined as the  |     |     |
| --- | --- | --- | --- | -------------------- | ----------------------------- | --- | --- |
The  Johansen-Ledoit-Sornette  (JLS)  model  [2]  fraction  of  fitting  windows  in  which  the  LPPLS
assumes that the asset price p(t) follows a standard  calibrations satisfy the specified filter conditions. It is
diffusive  dynamics  with  varying  drift  μ(t)  in  the  used to measure the sensitivity of an observed bubble
presence of discrete discontinuous jumps: pattern to the time interval between the end time and
the start time in the fitting windows.
𝑑𝑝
|     | =𝜇 𝑡 𝑑𝑡+𝜎 | 𝑡 𝑑𝑊−𝜅𝑑𝑗 |     |     |                          |     |     |
| --- | --------- | -------- | --- | --- | ------------------------ | --- | --- |
|     | 𝑝         |          |     |     | 𝑝𝑜𝑠𝑖𝑡𝑖𝑣𝑒 𝑞𝑢𝑎𝑙𝑖𝑓𝑖𝑒𝑑 𝑐𝑜𝑢𝑛𝑡 |     |     |
𝑐𝑜𝑛𝑓𝑖𝑑𝑒𝑛𝑐𝑒 𝑖𝑛𝑑𝑖𝑐𝑎𝑡𝑜𝑟=
𝑝𝑜𝑠𝑖𝑡𝑖𝑣𝑒 𝑐𝑜𝑢𝑛𝑡
Where:
Where:
▪ 𝜎 𝑡  is the is the volatility
▪ 𝑝𝑜𝑠𝑖𝑡𝑖𝑣𝑒 𝑐𝑜𝑢𝑛𝑡=1 𝑖𝑓 𝐵<0
| ▪ 𝑑𝑊              |   is  the  increment  | of  a  Wiener  | process  |                             |     |     |     |
| ----------------- | --------------------- | -------------- | -------- | --------------------------- | --- | --- | --- |
| (Brownian motion) |                       |                |          | ▪ 𝑝𝑜𝑠𝑖𝑡𝑖𝑣𝑒 𝑞𝑢𝑎𝑙𝑖𝑓𝑖𝑒𝑑 𝑐𝑜𝑢𝑛𝑡= |     |     |     |
𝑝𝑜𝑠𝑖𝑡𝑖𝑣𝑒 𝑐𝑜𝑢𝑛𝑡 𝑖𝑓 𝑐𝑜𝑛𝑑𝑖𝑡𝑖𝑜𝑛𝑠∗ 𝑠𝑎𝑡𝑖𝑠𝑓𝑖𝑒𝑑
▪ 𝑑𝑗 represents a discontinuous jump such that j=0
before the crash and j=1 after the crash occurs Where 𝑐𝑜𝑛𝑑𝑖𝑡𝑖𝑜𝑛𝑠∗:
▪ 𝜅 represents the loss amplitude associated with the  ▪ 𝑡  𝑖𝑛 𝑟𝑎𝑛𝑔𝑒=𝑇𝐶 <𝑡𝑐<𝑇𝐶
|     |     |     |     | 𝑐   | 𝑙𝑜𝑤 | ℎ𝑖𝑔ℎ |     |
| --- | --- | --- | --- | --- | --- | ---- | --- |
occurrence of a crash
|     |     |     |     | ▪ 𝑚 𝑖𝑛 𝑟𝑎𝑛𝑔𝑒=𝑚 | <𝑚<𝑚 |     |     |
| --- | --- | --- | --- | -------------- | ---- | --- | --- |
|     |     |     |     |                | 𝑚𝑖𝑛  | 𝑚𝑎𝑥 |     |
Under the assumption of the JLS model, we obtain the
|                                                      |     |     |     | ▪ 𝜔 𝑖𝑛 𝑟𝑎𝑛𝑔𝑒=𝜔 | <𝜔<𝜔 |     |     |
| ---------------------------------------------------- | --- | --- | --- | -------------- | ---- | --- | --- |
| dynamics of the expectation of the logarithm of the  |     |     |     |                | 𝑚𝑖𝑛  | 𝑚𝑎𝑥 |     |
price in the form of the LPPLS model:
|     |     |     |     | ▪ 𝑂 𝑖𝑛 𝑟𝑎𝑛𝑔𝑒=𝑂∗∗= | 𝜔 ln | 𝑡𝑐 − 𝑜𝑏𝑠1 <𝑂 |     |
| --- | --- | --- | --- | ----------------- | ---- | ------------ | --- |
𝑚𝑖𝑛
|     | 𝐸[ln𝑝(𝑡)]=𝐴+𝐵|𝑡 | −𝑡|𝑚 |     |     | 2𝜋  | 𝑡𝑐 − 𝑜𝑏𝑠𝑛 |     |
| --- | --------------- | ---- | --- | --- | --- | --------- | --- |
𝑐
−𝑡|𝑚cos
|     | +𝐶 1 |𝑡 𝑐 | 𝜔ln𝑡 𝑐 −𝑡 |     | ▪ 𝐷 𝑖𝑛 𝑟𝑎𝑛𝑔𝑒=𝐷∗∗∗= | 𝑚𝐵  | <𝐷  |     |
| --- | --------- | --------- | --- | ------------------ | --- | --- | --- |
𝑚𝑖𝑛
|     | +𝐶 |𝑡 −𝑡|𝑚sin | 𝜔ln 𝑡 −𝑡 |     |     | 𝜔𝐶  |     |     |
| --- | ------------- | -------- | --- | --- | --- | --- | --- |
|     | 2 𝑐           | 𝑐        |     |     |     |     |     |
**𝑂 ensures that enough cycles are present to make a
Where:
statistical statement.
| ▪ 𝐴=ln[𝑝(𝑡 | )] gives the terminal log-price at the  |     |     |                                                        |     |     |     |
| ---------- | --------------------------------------- | --- | --- | ------------------------------------------------------ | --- | --- | --- |
|            | 𝑐                                       |     |     | ***𝐷 represents the damping (or relative strength) of  |     |     |     |
critical time 𝑡
𝑐
the deterministic trend versus the oscillatory part.
𝜅𝐵0 controls the amplitude of the
| ▪ 𝐵=sgn(𝑡−𝑡 | )   |     |     |     |     |     |     |
| ----------- | --- | --- | --- | --- | --- | --- | --- |
𝑐 𝑚
power law acceleration
𝜅𝐶0
| ▪ 𝐶=sgn(𝑡−𝑡 | 𝑐 ) |   controls  the  | log-periodic  |     |     |     |     |
| ----------- | --- | ---------------- | ------------- | --- | --- | --- | --- |
𝑚2+𝜔2
oscillations
| ▪ 𝐶 =𝐶cos𝜙; 𝐶 | =−𝐶sin𝜙 |     |     |     |     |     |     |
| ------------- | ------- | --- | --- | --- | --- | --- | --- |
| 1             | 2       |     |     |     |     |     |     |
[1] Zhang Q., Zhang Q., Sornette D., Early Warning
▪ 𝑚  quantifies  the  degree  of  super-exponential  Signals of Financial Crises with Multi-Scale Quantile
| growth |     |     |     | Regressions of Log-Periodic Power Law Singularities,  |     |     |     |
| ------ | --- | --- | --- | ----------------------------------------------------- | --- | --- | --- |
2016. PLoS ONE 11(11): e0165819.
▪ 𝜔 is the log-periodic angular frequency related to a
|                     |     | 2𝜋                          |     | [2] Sornette D., Johansen A., Bouchaud JP., Stock  |     |     |     |
| ------------------- | --- | --------------------------- | --- | -------------------------------------------------- | --- | --- | --- |
| scaling ratio 𝜆=𝑒𝑥𝑝 |     |  of the temporal hierarchy  |     |                                                    |     |     |     |
𝜔
|                                              |     |     |     | market  crashes,  | precursors  | and  replicas,  | 1996.  |
| -------------------------------------------- | --- | --- | --- | ----------------- | ----------- | --------------- | ------ |
| of accelerating oscillations converging to 𝑡 |     |     | 𝑐   |                   |             |                 |        |
Journal de Physique I., 6(1):167–175.
▪ 𝑡  represents point in time at which the bubble is
𝑐
[3] Sornette D., Demos G., Zhang Q., Cauwels P.,
expected to burst.
|     |     |     |     | Filimonov  | V.,  Zhang  Q.,  | Real-time  prediction  | and  |
| --- | --- | --- | --- | ---------- | ---------------- | ---------------------- | ---- |
Given the starting and ending dates 𝑡  and 𝑡  of  post-mortem analysis of the Shanghai 2015 stock
|                                      |     | 𝑠𝑡𝑎𝑟𝑡 | 𝑒𝑛𝑑      |     |     |     |     |
| ------------------------------------ | --- | ----- | -------- | --- | --- | --- | --- |
| the fitting window, we define 𝑑𝑡 ≜ 𝑡 |     | −𝑡    |  as the  |     |     |     |     |
𝑒𝑛𝑑 𝑠𝑡𝑎𝑟𝑡 market bubble and crash, 2015. J. Invest. Strategies,
| duration of the fitting window. |     |                                   |     | 4:77–95. |     |              |              |
| ------------------------------- | --- | --------------------------------- | --- | -------- | --- | ------------ | ------------ |
|                                 |     | EM – LOCAL EYES FOR A GLOBAL VIEW |     |          |     |              | 27/03/2026 6 |
| keep page                       |     |                                   |     |          |     | keep page    |              |
| margin clear                    |     |                                   |     |          |     | margin clear |              |
keep page
gutter clear

BNP PARIBAS GLOBAL MARKETS APP
BNP PARIBAS GLOBAL MARKETS APP
STAY UP-TO-DATE WITH THE LATEST MARKETS ANALYSIS AND VIEWS FROM BNP PARIBAS’ MARKETS 360 STRATEGY AND ECONOMICS
TEAM AND SALES/TRADING DESKS – ANYTIME, ANYWHERE
Free HD mockup of Apple iPhone 13 (2021) in PNG and PSD image format with transparent background
GET CONTENT THAT MATTERS TO YOU Available on
Available on
Curated Live Feed & Notifications
PREPARE FOR THE DAY AHEAD
Customised Morning Brief
Free HD mockup of Apple iPhone 13 (2021) in PNG and PSD image format with transparent background
Scan the QR code to download the App
DISCOVER WHAT’S RELEVANT TO YOU Scan the QR code to
download the App
Trending Reads, Content Recommendations
& Advanced Search Functionality
BE ON THE MOVE
Audio Podcasts, Bookmarks and Offline Mode
Lf7©Fueo5t gr9Bu ac5Nrloe P2Nsu 0 Ponc0atot L ir0rcnyi;ebt- rf: asaa spTcx 2e:th ,c+0i soi42f e pmi46ct . ia(d oA0tinse)llc2sr r li0caaigo g il7m hnc5totes9rnr a5rssec t2(tsiU,t5e udn5r a tvei5etere si(dv dwa.a Swmtitvwaael t.re bkisnne,spt tC ipnrauagnmr caiboedanma Nst,.m, cU fouinnmniatie)cn.dac Bt iKaiNo o iln Pning Ppsdatrorerumipbmaa, resF t e nrSdate ,nb cocyui er ra ,sit eGMierc evsar iCmrckeoae,r ptnni.yno,e ,g ra B sfneuh alnagfclilfut iiiltmoi a:bnt,e e wI rdoei teflh aeBinmnNd aPe,n dPI dt ata odrliy ebp,sar NcosT r,vei biitsdhi neaeg riU nlaa.v nSseh d.es srrtev,m giPceioesnrt otetu,f ir fgeteaadrxs l e,b, d Srleo pbgkayaei nlBr,-, N da SPcewc aPoilateuzrrnm ei batrialnnasdgn. dmo T,r eh Bomirsta hibzneeif a lr,ro aTormduf vrFakiIcteNieoy.Rt n ,AB IaN,s nrtPe ahd Pee aal ,Nnr Byieba wfahins r rY aaiosni nricnk,i ca i SSolot ironupacstokhtrr aEuAtxmfecrdihec naailnnt, gtFAo erua wsantnhcradeicl hiowc a tt,ihth Cheish rL impinmraa oini,tt ceeHirdpoia anLllig are ebK nxliocalihntteyags.n, RgiIsnee a s dgsvi.iasat,ie lIarnebddl t oe On teoffs i Piicareo,:t fJ e1as6ps a ubionon,u aMlel Cvalaliaert ydns tdisae e a,s nS Iditna Iglniaespnt s iostu,r et7i,o5 Sn0oa0u l9 tI hnP vaKeroissr a t,eo Farr,sa Tonancilewy .,a 6an6n,2 dT 0hi m s4a n2ilao 4nt4 din9,t RVeCnieSdt enPa daa mrfios)r. pdBliNes r atPrs iPbeau trk tyiibopanes tt iohs,e a e o furot ulhlosoewr isbiney t gd, UraeRni tLda i tlro n ein gavuceclasettsoesdr g so ,bu oyr r lt eahgneay El puneroortspicoee c nas n:o hrC teetnpnts otir:ta/y/l igBnla oanbnka m y la mjunardirs tkdheiectt sAi.obunntm owprphitaeérr idebe a( asC.)oc tnoh utmerô /dlgeism tPrr/ibuh n udotemionenti/ eoMlr e i uats rdke cee o tRfs é_ssu3oc6lhu0 a t_inioCfnoo.ur mDntear teytim_oSnei p wde oAc o iuufiltcdh_ boNeroi scten iocdne tbsr.yap rtdyhf et o P lrauwd eo pnr trieagl Ruelagr tuiolantsie ,o onr A (bu)t hBop NrPit yP aarnibda a ws iothr ad eB reNmP ePde a rvibaarisa taiof d fnil ioaft ep ewr omuilsds iboe bnc.o Smubej esucytb tjeoc rte tg ou nlaetwio no a rb ayd tdhieti o Fninaal nlecgiMaall Coor nredguuctla At a ourtyh oreriqtyu r iarenmd kleimntiste. dT hreeisg mulaatteiot rnia bl iyi s tfho ner iPnrfuodrmeng attiiaoln Rael gp uulraptoiosne f sA ountuhlyo raitnyd. iDs n entoati lisn otefc nthdee dT etomt bpeo i ara croyo m Peprlemteis sn ainodn sf uRlel gd iemscer,ip ww tihoinc ho fa ltlhoewi ps rEo tEdAu-cbt h sa saendd fsire imrvsi c nteos o opfeferar eted ibny t hB aeN UP KP aforirn b aa sli manitde ddit sp aefrfiiolida twesh ioler tsd heee kriisnkgs fe tuhlel ayu mthaos yr iisnavtoiolvnc e, .a Ared advi r taioilnaabi ll ein ob fonr mthaet Fioiinna isnn caivaal Cilaobng ldeu ucpt oAnu t rheoqruiteys’a ts. wNeeibthsiet er .t hBeN iPn s fPoarrmibaatse i oLno nndoor na r nByra onv pcihn iios nre c igoinstt cearineedd in in eE tnhgisla mnda taenrdia Wl c o oanlesst iutuntde fesr a n f ruemcobe merm FeCn1d3a r4t4io7n. e ,R seogliisctiteard teiodn o offri coef fienr t bhye b BUNKP: 1P0a rHi y baares woro i otsd a Affvieli B antuees, t Loo bnudN yo no rN sWell1 a 6nAP yA s;e tceulr:i t+y4 ,4 (0)20
Paribas. This information and any financial instrument to which this material relates is available to Professional Clients and Institutional Investors only, and is
not intended for distribution to, or use by, retail investors, or any person or entity in any jurisdiction where (a) the distribution or use of such information would
be contrary to law or regulations, or (b) BNP Paribas or a BNP Paribas affiliate would become subject to new or additional legal or regulatory requirements.
This material is for informational purposes only and is not intended to be a complete and full description of the products and services offered by BNP Paribas
and its affiliates or the risks they may involve. Additional information is available upon request. Neither the information nor any opinion contained in this
material constitutes a recommendation, solicitation or offer by BNP Paribas or its affiliates to buy or sell any security, futures contract, options contract,
derivative instrument, financial instrument, or service, nor shall it be deemed to provide investment, tax, legal, accounting or other advice. BNP Paribas is
incorporated in France with Limited Liability. Registered Office: 16 boulevard des Italiens, 75009 Paris, France. 662 042 449 RCS Paris. BNP Paribas is
authorised and regulated by the European Central Bank and the Autorité de Contrôle Prudentiel et de Résolution. Deemed Authorised by the Prudential
Regulation Authority and with deemed variation of permission. Subject to regulation by the Financial Conduct Authority and limited regulation by the
Prudential Regulation Authority. Details of the Temporary Permissions Regime, which allows EEA-based firms to operate in the UK for a limited period while
seeking full authorisation, are available on the Financial Conduct Authority’s website. BNP Paribas London Branch is registered in England and Wales under
number FC13447. Registered office in the UK: 10 Harewood Avenue, London NW1 6AA; tel: +44 (0)20 7595 2000; fax: +44 (0)20 7595 2555
(www.bnpparibas.com). BNP Paribas Securities Corp., an affiliate of BNP Paribas, is a U.S. registered broker-dealer and member of FINRA, the New York
Stock Exchange and other principal exchanges.
© BNP Paribas 2026. All rights reserved.
For country- specific disclaimers (United States, Canada, United Kingdom, France, Germany, Belgium, Ireland, Italy, Netherlands, Portugal, Spain,
Switzerland, Brazil, Turkey, Israel, Bahrain, South Africa, Australia, China, Hong Kong, India, Indonesia, Japan, Malaysia, Singapore, South Korea, Taiwan,
Thailand, Vietnam) please type the following URL to access our legal notices:
https://globalmarkets.bnpparibas.com/gm/home/Markets_360_Country_Specific_Notices.pdf
EM – LOCAL EYES FOR A GLOBAL VIEW 27/03/2026 7
keep page keep page
margin clear margin clear

LEGAL NOTICE
This document (all references in this notice to a “document” shall be construed as referring to this document or such document/communication to which
this notice relates, as appropriate) has been written by one or a combination of the following teams: (i) Credit Trading Desk Analysts who work closely with
the sales and trading function; (ii) Desk Strategists who work closely with the sales and trading function; and/or (iii) Strategists and Economist teams that
may also work closely with the sales and trading function; within the BNP Paribas group of companies (collectively “BNPP”). This document does not
purport to be an exhaustive analysis, and may be subject to conflicts of interest resulting from their interaction with sales and trading which could affect the
objectivity of this document. This document is non-independent research for the purpose of the UK Financial Conduct Authority rules. For the purposes of
the recast Markets in Financial Instruments Directive (2014/65/EU) (MiFID II), non-independent research constitutes a marketing communication. This
document is not independent research for the purposes of MiFID II (i.e. under Article 36, Commission Delegated Regulation (EU) 2017/565). It has not been
prepared in accordance with legal requirements designed to provide the independence of investment research, and is not subject to any prohibition on
dealing ahead of the dissemination of investment research.
This document is intended for those firms who are either in scope of MiFID II and have signed up to one of the relevant BNPP Global Markets packages in
respect of this content, or firms that are out of scope of MiFID II and are therefore not required to pay for this content under MiFID II. Please note that it is your
firm’s responsibility to ensure that you do not view or use the content in this document if your firm has not signed up to one of the relevant BNPP Global
Markets packages, except where your firm is out of scope of MiFID II.
Please note any reference to EU legislation or requirements herein or in the document should be read as a reference to the relevant EU legislation or
requirement and/or its UK equivalent legislation or requirement, as appropriate, where applicable, and as the context requires. For example references to
“MiFID II” means Directive 2014/65/EU of the European Parliament and of the Council of 15 May 2014 on markets in financial instruments and amending
Directive 2002/92/EC and Directive 2011/61/EU and/or such directive as implemented in UK law through the relevant UK legislation and PRA and FCA rules as
may give effect to Directive 2014/65/EU, as appropriate, where applicable, and as the context requires.
STEER , Credit 360 and Markets 360 are trade marks of BNP Paribas.
This document constitutes a marketing communication and has been prepared by BNPP for, and is directed at, (a) Professional Clients and Eligible Counterparties as
defined in MiFID II, and (b) where relevant, persons who have professional experience in matters relating to investments falling within Article 19(5) of the Financial
Services and Markets Act 2000 (Financial Promotion) Order 2005, and at other persons to whom it may lawfully be communicated (together “Relevant Persons”) under
the regulations of any relevant jurisdiction. Any investment or investment activity to which this document relates is available only to and will be engaged in only with
Relevant Persons. Any person who is not a Relevant Person should not act or rely on this document or its content.
Financial instruments described in this document may not be eligible for sale in all jurisdictions or to certain categories of investors.
This document should not be considered objective or unbiased. BNPP may engage in transactions in a manner inconsistent with the views expressed in this document.
BNPP may trade as principal, may have proprietary positions and may make markets in the financial instruments (or related derivatives) discussed herein.The author of
this document may know the nature of BNPP trading positions and strategies. Sales and Trading personnel are indirectly compensated based on the size and volume of
their transactions. The information and opinions contained in this document have been obtained from, or are based on, public sources believed to be reliable, but there is
no guarantee of the accuracy, completeness or fitness for any particular purpose of such information and such information may not have been independently verified by
BNPP or by any person. None of BNPP, any of its subsidiary undertakings or affiliates or its members, directors, officers, agents or employees accepts any responsibility
or liability whatsoever or makes any representation or warranty, express or implied, as to the accuracy and completeness of the information or any opinions based
thereon and contained in this document and it should not be relied upon as such.
This document does not constitute a prospectus or form any part of any offer to sell or issue and is not a solicitation of any offer to purchase any financial instrument, nor
shall it or any part of it nor the fact of its distribution form the basis of, or be relied on, in connection with any contract or investment decision. To the extent that any
transaction is subsequently entered into between the recipient and BNPP, such transaction will be entered into upon such terms as may be agreed by the parties in the
relevant documentation.
This document does not constitute a personal recommendation for the purposes of MiFID II or take into account the particular investment objectives, financial conditions
or needs of individual clients. Information and opinions contained in this document are published for the information of recipients, but are not to be relied upon as
authoritative or taken in substitution for the exercise of judgment by any recipient, are subject to change without notice and not intended to provide the sole basis of any
evaluation of the instruments discussed herein or in the document. In providing this document, BNPP does not offer investment, financial, legal, tax or any other type of
advice to, nor has any fiduciary duties towards, recipients. Any reference to past performance is not indicative of future performance, which may be better or worse than
prior results. Any hypothetical, past performance simulations are the result of estimates made by BNPP, as of a given moment, on the basis of parameters, market
conditions, and historical data selected by BNPP, and should not be used as guidance, in any way, of future performance. To the fullest extent permitted by law, no
BNPP group company (nor any directors, partners, officers, employees or representatives) accepts any liability whatsoever (including in negligence) for any direct or
consequential loss arising from any use of or reliance on material contained in this document even where advised of the possibility of such losses. All estimates and
opinions included in this document are made as of the date of this document. Unless otherwise indicated in this document there is no intention to update this document.
In evaluating this document, you should know that it may have been previously provided to other clients and/or internal BNPP personnel, who may have already acted on
it. Financial instruments mentioned herein, including derivative products, give rise to substantial risk, including currency and volatility risk, and are not suitable for all
investors. BNPP transacts business with counterparties on an arm’s length basis and on the assumption that each counterparty is sophisticated and capable of
independently evaluating the merits and risks of each transaction and that the counterparty is making an independent decision regarding any transaction. The author(s)
attest that the views expressed in their attached commentary accurately reflect their personal views about any of the subject financial instruments, issuers, or markets
and that no part of their compensation was/is/will be directly or indirectly related to the expressed recommendation or views..
BNPP may make a market in, or may, as principal or agent, buy or sell financial instruments of any issuer or person mentioned in this document or related derivatives.
Prices, yields and other similar information included in this document are included for information purposes however numerous factors will affect market pricing at any
particular time, such information may be subject to rapid change and there is no certainty that transactions could be executed at any specified price.
BNPP may have a financial interest in any financial instrument, issuer or person mentioned in this document, including a long or short position in their securities and/or
options, futures or other derivative instruments based thereon, or vice versa. BNPP, including its officers and employees may serve or have served as an officer, director
or in an advisory capacity for any person mentioned in this document. BNPP may, from time to time, solicit, perform or have performed investment banking, underwriting
or other services (including acting as adviser, manager, underwriter or lender) within the last 12 months for any person referred to in this document. BNPP may be a party
to an agreement with any person relating to the production of this document. BNPP may to the extent permitted by law, have acted upon or used the information
contained herein or in the document, or the analysis on which it was based, before the document was published. BNPP may receive or intend to seek compensation for
investment banking services in the next three months from or in relation to any person mentioned in this document. Any person mentioned in this document may have
been provided with relevant sections of this document prior to its publication in order to verify its factual accuracy.
This document is for information purposes only and there is no assurance that a transaction(s) will be entered into on such indicative terms. Any indicative price(s)
contained herein or in the document have been prepared in good faith in accordance with BNPP’s own internal models and calculation methods and/or are based on or
use available price sources where considered relevant. Indicative price(s) based on different models or assumptions may yield different results. Numerous factors may
affect the price(s), which may or may not be taken into account. Therefore, these indicative price(s) may vary significantly from indicative price(s) obtained from other
sources or market participants. BNPP expressly disclaims any responsibility for the accuracy or completeness of its own internal models or calculation methods, the
accuracy or reliability of any price sources used, any errors or omissions in computing or disseminating these indicative price(s), and for any use you make of the price(s)
provided. The indicative price(s) do not represent (i) the actual terms on which a new transaction could be entered into, (ii) the actual terms on which any existing
transactions could be unwound, (iii) the calculation or estimate of an amount that would be payable following an early termination of the transactions or (iv) the price(s)
given to the transactions by BNPP in its own books of account for financial reporting, credit or risk management purposes. As an investment bank with a wide range of
activities, BNPP may face conflicts of interest, which are resolved under applicable legal provisions and internal guidelines. You should be aware, however, that BNPP
may engage in transactions in a manner inconsistent with the views expressed in this document, either for its own account or for the account of its clients.
This document may contain certain performance data based on back-testing, i.e. simulations of performance of a strategy, index or assets as if it had actually existed
during a defined period of time. To the extent any such performance data is included, the scenarios, simulations, development expectations and forecasts contained in
this document are for illustrative purposes only. All estimates and opinions included in this document constitute the judgment of BNPP as of the date of the document and
may be subject to change without notice. This type of information has inherent limitations which recipients must consider carefully. While the information has been
prepared in good faith in accordance with BNPP’s own internal models and other relevant sources, an analysis based on different models or assumptions may yield
different results. Unlike actual performance records, simulated performance returns or scenarios may not necessarily reflect certain market factors such as liquidity
constraints, fees and transactions costs. Actual historical or back tested past performance does not constitute an indication of future results or performance.

LEGAL NOTICE
This document is only intended to generate discussion regarding particular products and investments and is subject to change or may be discontinued. We are willing to
discuss it with you on the understanding that you have sufficient knowledge, experience and professional advice to understand and make your own independent
evaluation of the merits and risk of the information and any proposed structures. The information contained herein or in the document is not and under no circumstances
is to be construed as, a prospectus, an advertisement, a public offering, an offer to sell securities described herein or in the document, or solicitation of an offer to buy
securities described herein or in the document, in Canada, the U.S. or any other province or territory nor shall it be deemed to provide investment, tax, accounting or
other advice. Transactions involving the product(s) described in this document may involve a high degree of risk and the value of such transactions may be highly
volatile. Such risks include, without limitation, risk of adverse or unanticipated market developments, risk of counterparty or issuer default, risk of adverse events
involving any underlying reference obligation or entity and risk of illiquidity. In certain transactions, counterparties may lose their entire investment or incur an unlimited
loss. The information relating to performance contained in this document is illustrative and no assurance is given that any indicated returns, performance or results will
be achieved. Moreover, past performance is not indicative of future results. Information herein or in the document is believed reliable but BNPP does not warrant or
guarantee its completeness or accuracy. All information, terms and pricing set forth herein or in the document reflect our judgment at the date and time hereof and are
subject to change without notice. In the event that we were to enter into a transaction with you, we will do so as principal (and not as agent or in any other capacity,
including, without limitation, as your fiduciary, advisor or otherwise). Only in the event of a potential transaction will an offering document be prepared, in which case, you
should refer to the prospectus or offering document relating to the above potential transaction which includes important information, including risk factors that relate to an
investment in the product(s) described herein or in the document.
Prior to transacting, you should ensure that you fully understand (either on your own or through the use of independent expert advisors) the terms of the transaction and
any legal, tax and accounting considerations applicable to them. You should also consult with independent advisors and consultants (including, without limitation, legal
counsel) to determine whether entering into any securities transactions contemplated herein or in the document would be contrary to local laws. Unless the information
contained herein or in the document is made publicly available by BNPP, it is provided to you on a strictly confidential basis and where it is provided to you on a strictly
confidential basis you agree that it may not be copied, reproduced or otherwise distributed by you, whether in whole or in part (other than to your professional advisers),
without our prior written consent. For the avoidance of doubt, you are not permitted to use AI Tools in connection with this document or the information herein, without
our express prior written consent. For the purposes of this section, “AI Tools” means machine-based systems designed to operate with varying levels of autonomy and
that may exhibit adaptiveness after deployment and that, for explicit or implicit objectives, infer, from the input they receive, how to generate outputs such as predictions,
content, recommendations, or decisions that can influence physical or virtual environments Neither we, nor any of our affiliates, nor any of their respective directors,
partners, officers, employees or representatives accepts any liability whatsoever for any direct or consequential loss arising from any use of this document or its content;
and any of the foregoing may from time to time act as manager, co-manager or underwriter of a public offering or otherwise, in the capacity of principal or agent, deal in,
hold or act as market makers or advisors, brokers or commercial and/or investment bankers in relation to the securities or related derivatives that are discussed herein or
in the document. BNPP may (or may in the future) hold a position or act as a market maker in the financial instruments discussed, or act as an advisor, manager,
underwriter or lender to such issuer. In no circumstances shall BNPP be obliged to disclose any information that it has received on a confidential basis or to disclose the
existence thereof.
The information presented herein or in the document does not comprise a prospectus of securities for the purposes of EU Regulation (EU) 2017/1129 (as amended from
time to time).
This document was produced by a BNPP group company. This document is for the use of intended recipients and may not be reproduced (in whole or in part) or
delivered or transmitted to any other person without the prior written consent of BNPP. By accepting or accessing this document you agree to this.
Neither DTCC Solutions LLC nor any of its affiliates shall be responsible for any errors or omissions in any DTCC data included in this commentary, regardless of the
cause and, in no event, shall DTCC or any of its affiliates be liable for any direct, indirect, special or consequential damages, costs, expenses, legal fees, or losses
(including lost income or lost profit, trading loses and opportunity costs) in connection with this publication.
BNP Paribas London Branch: 10 Harewood Avenue, London NW1 6AA; tel: +44 20 7595 2000; fax: +44 20 7595 2555- www.bnpparibas.com. Incorporated in France
with Limited Liability. Registered Office: 16 boulevard des Italiens, 75009 Paris, France. 662 042 449 RCS Paris. BNP Paribas is authorised and regulated by the
European Central Bank and the Autorité de contrôle prudentiel et de resolution. BNP Paribas is authorised by the Prudential Regulation Authority and is subject to
regulation by the Financial Conduct Authority and limited regulation by the Prudential Regulation Authority. Details about the extent of our regulation by the Prudential
Regulation Authority are available from us on request.BNP Paribas London Branch is registered in the UK under number FC13447. UK establishment number:
BR000170. UK establishment office address: 10 Harewood Avenue, London NW1 6AA.
For country-specific Markets 360 disclaimers (United States, Canada, United Kingdom, France, Germany, Belgium, Ireland, Italy, Netherlands, Portugal, Spain,
Switzerland, Brazil, Turkey, Israel, Bahrain, South Africa, Australia, China, Hong Kong, India, Indonesia, Japan, Malaysia,, New Zealand, Singapore, South Korea,
Taiwan, Thailand, Vietnam) please type the following URL to access our legal notices:
hhttps://tglobtalmparkets.sbnppar:ibas/.co/m/ggm/homle/Moarketsb_360_Caountry_lSpmecific_Noticaes.pdfrkets.bnpparibas.com/gm/home/Markets_360_Country_Specific_Notices.pdf
For country-specific Credit 360 disclaimers (UK, France, Germany, Belgium, Ireland, Italy, Netherlands, Portugal, Spain, Switzerland, Canada, United States, Brazil,
Turkey, Israel, Bahrain, South Africa, Australia, China, Hong Kong – Branch, Hong Kong – Securities, India – Branch, India – Securities, Indonesia, Japan – Branch,
Japan – Securities, Malaysia - BNPP Malaysia Berhad, BNPP - Capital (Malaysia) Sdn Bhd, Malaysia Labuan Branch, Singapore - Branch, South Korea – Branch,
South Korea – Securities, Taiwan – Branch, Taiwan – Securities, Thailand, Vietnam) please type the following URL to access our legal notices:
hhttps://tglobtalmparkets.sbnppar:ibas/.co/m/ggm/comlmoons/docubments/aCountryl_CmTDA_disclaiamer.pdrfkets.bnpparibas.com/gm/commons/documents/Country_CTDA_disclaimer.pdf
Some or all of the information contained in this document may already have been published on MMARKETS 3A60TM PoRrtalKETS 360TM Portal
Please click hhereere to refer to our Data Protection Notice.
© BNPP (2025). All rights reserved.
IMPORTANT DISCLOSURES by producers and disseminators of investment recommendations for the purposes of the Market Abuse Regulation:
Although the disclosures provided herein or in the document have been prepared on the basis of information we believe to be accurate, we do not guarantee the
accuracy, completeness or reasonableness of any such disclosures. The disclosures provided herein or in the document have been prepared in good faith and are
based on internal calculations, which may include, without limitation, rounding and approximations.
BNPP may be a market maker or liquidity provider in financial instruments of any issuer(s) mentioned in the recommendation.
BNPP may provide such services as described in Sections A and B of Annex I of MiFID II (Directive 2014/65/EU), to the any issuer(s) to which this investment
recommendation relates. However, BNPP is unable to disclose specific relationships/agreements due to client confidentiality obligations.
Section A and B services include A. Investment services and activities: (1) Reception and transmission of orders in relation to one or more financial instruments; (2)
Execution of orders on behalf of clients; (3) Dealing on own account; (4) Portfolio management; (5) Investment advice; (6) Underwriting of financial instruments and/or
placing of financial instruments on a firm commitment basis; (7) Placing of financial instruments without a firm commitment basis; (8) Operation of an MTF; and (9)
Operation of an OTF. B. Ancillary services: (1) Safekeeping and administration of financial instruments for the account of clients, including custodianship and related
services such as cash/collateral management and excluding maintaining securities accounts at the top tier level; (2) Granting credits or loans to an investor to allow him
to carry out a transaction in one or more financial instruments, where the firm granting the credit or loan is involved in the transaction; (3) Advice to undertakings on
capital structure, industrial strategy and related matters and advice and services relating to mergers and the purchase of undertakings; (4) Foreign exchange services
where these are connected to the provision of investment services; (5) Investment research and financial analysis or other forms of general recommendation relating to
transactions in financial instruments; (6) Services related to underwriting; and (7) Investment services and activities as well as ancillary services of the type included
under Section A or B of Annex 1 related to the underlying of the derivatives included under points (5), (6), (7) and (10) of Section C (detailing the MiFID II Financial
Instruments) where these are connected to the provision of investment or ancillary services.
BNPP do not, as a matter of policy, permit pre-arrangements with issuers to produce recommendations. BNPP and/or its affiliates as a matter of policy do not permit
issuers to review or see unpublished recommendations. BNPP acknowledge the importance of conflicts of interest prevention and have established robust policies and
procedures and maintain effective organisational structure to prevent and avoid conflicts of interest that could impair the objectivity of this recommendation including, but
not limited to, information barriers, personal account dealing restrictions and management of inside information.
BNPP understand the importance of protecting confidential information and maintain a “need to know” approach when dealing with any confidential information.
Information barriers are a key arrangement we have in place in this regard. Such arrangements, along with embedded policies and procedures, provide that information
held in the course of carrying on one part of its business to be withheld from and not to be used in the course of carrying on another part of its business. It is a way of
managing conflicts of interest whereby the business of the bank is separated by physical and non-physical information barriers. The Control Room manages this
information flow between different areas of the bank where confidential information including inside information and proprietary information is safeguarded. There is also
a conflict clearance process before getting involved in a deal or transaction.

LEGAL NOTICE
In addition, there is a mitigation measure to manage conflicts of interest for each transaction with controls put in place to restrict the information flow, involvement of
personnel and handling of client relations between each transaction in such a way that the different interests are appropriately protected. Gifts and Entertainment policy
is to monitor physical gifts, benefits and invitation to events that is in line with the firm policy and Anti-Bribery regulations. BNPP maintains several policies with respect
to conflicts of interest including our Personal Account Dealing and Outside Business Interests policies which sit alongside our general Conflicts of Interest Policy, along
with several policies that the firm has in place to prevent and avoid conflicts of interest.
The remuneration of the individual producer of the investment recommendation may be linked to trading or any other fees in relation to their global business line
received by BNPP.
IMPORTANT DISCLOSURES by disseminators of investment recommendations for the purposes of the Market Abuse Regulation:
Where relevant, the BNPP disseminator of the investment recommendation is identified in the document including information regarding the relevant competent
authorities which regulate the disseminator. The name of the individual producer within BNPP and the legal entity the individual producer is associated with is identified
where relevant, in the document. The date and time of the first dissemination of this investment recommendation by BNPP is addressed where relevant, in the
document. Where this investment recommendation is communicated by Bloomberg chat or by email by an individual within BNPP, the date and time of the
dissemination by the relevant individual is contained, where relevant, in the communication by that individual disseminator.
The disseminator and producer of the investment recommendations are part of the same group, i.e. the BNPP group. The relevant Market Abuse Regulation disclosures
required to be made by producers and disseminators of investment recommendations are provided by the producer for and on behalf of the BNPP Group legal entities
disseminating those recommendations and the same disclosures also apply to the disseminator.
If an investment recommendation is disseminated by an individual within BNPP via Bloomberg chat or email, the disseminator’s job title is available in their Bloomberg
profile or bio. If an investment recommendation is disseminated by an individual within BNPP via email, the individual disseminator’s job title is available in their email
signature.
For further details on the basis of recommendation specific disclosures available at this link (e.g. valuations or methodologies, and the underlying assumptions, used to
evaluate financial instruments or issuers, interests or conflicts that could impair objectivity recommendations or to 12 month history of recommendations history) are
available at MMARKETS 3A60TM PoRrtal KETS 360TM Portal. If you are unable to access the website please contact your BNPP representative for a copy of this document.