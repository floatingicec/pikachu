Deutsche Bank
Research
Europe Quantitative Strategy Date
Global 5 September 2023
Quantcraft
The Intraday Lab: Generalization of Time
Series Momentum and Reversal
Blaz Zlicar, Ph.D.
Abstract Quantitative Strategist
This is the forty-seventh edition of our Quantcraft series. This periodical outlines +44-20-754-59728
new trading and analytical models across different asset classes.
We propose a general framework for continuous research and development of Research Team
directional investment strategies in intraday space. The framework was developed Vrate Anand
on top of one of our earlier papers that tackled a prior-free top-down analysis of Clayton Gillespie
intraday momentum and reversal patterns: would it be possible to identify top time Caio Natividade
series patterns - momentum or reversal - via data mining?
Gianpaolo Tomasi
Ganchi Zhang
We document the following:
Blaz Zlicar
n We propose a general framework for design of directional strategies that is
modular in nature and that assumes the alpha research is a continuous
process. It breaks down directional strategies into three distinct modules,
each tackling a specific challenge, which allows for parts of a strategy to be
improved as tangible research progress in any of the modules is made.
n Despite the fact that a prior-free top-down approach faces considerable
challenges - a high number of auto-correlated patterns represents an over-
fitting risk - our framework demonstrates economic potential on a number
of markets: currencies (momentum and reversal), US equities (momentum)
and to a lesser extent energy (momentum).
n As a result, this paper demonstrates the framework by designing an intra-
day momentum portfolio with defensive characteristics that sets a
benchmark for our future research.
Deutsche Bank AG
IMPORTANT RESEARCH DISCLOSURES AND ANALYST CERTIFICATIONS LOCATED IN APPENDIX 1. Note to U.S. investors:
US regulators have not approved most foreign listed stock index futures and options for US investors. Eligible investors may
be able to get exposure through over-the-counter products. Deutsche Bank does and seeks to do business with companies
covered in its research reports. Thus, investors should be aware that the firm may have a conflict of interest that could affect
the objectivity of this report. Investors should consider this report as only a single factor in making their investment decision.
MCI (P) 097/10/2022.
TMG
80:13:71
3202/90/50
:no
detubirtsiD
Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
7T2se3r0Ot6kwoPa

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Table Of Contents
1. Introduction...................................................................................................3
2. Throwing down the gauntlet..........................................................................4
3. Adaptive pattern tracking: a modular framework..........................................7
4. Experiments.................................................................................................11
5. Summary.....................................................................................................22
References.......................................................................................................23
Page 2 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
1. Introduction
Whether prices contain any form of predictability in and of themselves is a question
Figure 1: Data-driven approach to
that has captured imagination of investors ever since financial markets arose as part
intra-day momentum and reversal.
of modern economic systems. Whereas academics generally tend to maintain the
argument for weak-form efficient market hypothesis (EMH) - see Samuelson
(1965), and Fama (1970) for seminal papers - the existence of an entire industry
based on active management at least partially contradicts the claim. While the EMH
may hold some of the time, it is fair to assume it does not hold all the time. The
existence of pockets of predictability, namely periods when financial markets aren't
entirely random, is therefore a reasonable assumption.
A systematic investment style often used to cover strategies that look at past price
action to inform future investment decisions is in the widest sense referred to as the
CTA space, covering momentum and reversal signals. The shorter, medium and
longer frequency strategies are well documented in academia and industry and
span both time series momentum (trend following) as well as cross-sectional
momentum, the latter most often applied in equity long/short portfolios. We
assume that most readers are familiar with the investment style in general, for
additional reading see for example Moskowitz et al. (2012), Natividade et al. (2013),
Hurst et al. (2013), and Kim et al. (2016).
Source : Deutsche Bank
The intraday space on the other hand lacks in CTA research coverage, reasons for
which range from lack of data availability as well as low signal-to-noise ratio for
intraday frequencies.1A relatively recent paper by Baltussen et al. (2021) is perhaps
the most convincing exposé of time series intraday momentum in cross-asset
space. The authors provide sensible explanations for the existence of intraday
momentum, i.e., hedging activities by options market makers and ETFs, and
present strong statistical results supporting the idea that the price action between
previous day's close and the next day's open predicts momentum of the last thirty
minutes of a trading day in global equity index, commodity, global bond and even
currency futures markets. Unfortunately, as is the case with most intraday
research, the authors do not consider trading costs as part of their analysis. And as
we maintain in our own intraday publications: while trading costs may be less
important in lower frequency research, in intraday space taking them into account
- earlier rather than later in the analysis - is crucial when assessing any model's
potential economic utility.
We originally tackled the topic of intraday time series analysis in Zlicar (2020) where
we (a) investigated momentum and reversal across the global equity index,
sovereign bond, commodity futures and spot fx markets, (b) documented statistical
results in favour of momentum and reversal across all four asset classes and (c)
designed an absolute returns portfolio. This publication builds on results of this
paper and proposes new advances towards a more robust and realistic application.
The result is a modular framework that breaks down directional strategies into three
separate modules and an intraday momentum cross-asset portfolio that serves as
a benchmark for future research.
1 We use the term intraday for frequencies between 1 minute and 1 day, and consider anything faster than
1 minute as higher frequency space.
Deutsche Bank AG Page 3

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
The rest of the paper is structured as follows:
n Section 2 provides context and lays foundation for subsequent analysis. It
Figure 2: Time series analysis falls
outlines the main challenges related to data-mining of intraday patterns
into the second layer of our intraday
and helps the reader put our current paper into perspective.
research pyramid
n Section 3 proposes a general approach to building directional strategies
that comprises three modules each tackling a different task: (a) market
forecasting, (b) adaptive ranking of resulting signals and/or strategy
streams and (c) portfolio construction and risk management. We outline
both general objectives as well as current project-specific
implementations.
n Section 4 begins by summarizing empirical evidence in favour of intraday
momentum and reversal in cross-asset space as documented in Zlicar
(2020). Next, it describes experiments and demonstrates time series
predictability of a weekly ranking algorithm, but also shows that such an
application although promising is not without risk. Finally, it demonstrates
an application on a cross-asset intraday momentum portfolio that shows Source : Deutsche Bank
encouraging results and serves as a benchmark for future research.
n Section 5 summarizes the analysis, outlines its (dis)advantages as well as
potential future avenues of research.
2. Throwing down the gauntlet
Since the proposed framework branches out of an existing model, this section first
explains and frames the challenge. This step is crucial for understanding of later
sections, and the intuition and logic behind the proposal of a modular framework.
The original investigation into intraday momentum and reversal in cross-asset
space was conducted on the back of the following challenge: without forming any
priors, what momentum and/or reversal patterns can be detected in intraday cross-
asset space, in a top-down approach, if we wish to consider all possible entry points,
all possible exit points and all possible lagged price action in each individual market
while remaining within confines of a 24hr trading day?
Furthermore, the following constrains apply:
n Execution needs to be realistic and practical, a minimum of a 15-min TWAP
should be applied.
n Signal calculation embargo, i.e., enough time between the moment a
signal is calculated and the time a trade is put on should be allowed.
n While our analysis already focuses on liquid markets - futures and spot FX
- no trading should take place during less liquid times of the day. All trading
should be constrained to strictly liquid, high volume times of day.
n In commodities, predefined rolling schedules should be followed, so as to
ensure only the most liquid of the contracts are modelled at any time. This
is particularly important in markets such as agriculture and precious
metals, where seasonality plays an important role.
n No continuous breakout signals allowed. Signals should be calculated on
every full hour during an active day. Optimal lags, entry points and holding
horizons should be available at least a week or ideally a month in advance.
n Upper bound on maximum number of entries of three times a day (six
trades altogether).
Page 4 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
n Holding overnight permitted, but maximum holding horizon constrained to
24 hours regardless of the hour of entry.
2.1 Challenges: high complexity, autocorrelations and concept drift
From the above it follows that the idea presents a number of modelling challenges
from the outset:
n High complexity: let us consider a theoretical market that trades within the Statistical learning theory underpins
pre-defined constraint of 24 hours, and the price action is observed on machine learning and among other things
hourly basis. Roughly speaking, such a market has N=13824 potential formalizes the notion of model complexity
hypotheses, i.e., pattern candidates to consider as true: 24 for potential or capacity. Vapnik-Chervonenkis
drivers, 24 for potential entry points and 24 for potential exit points. A typical dimension (Vapnik, 1998) defines the
maximum number of points or the largest
approach of in-sample optimisation, namely selection of k < N optimal
set of points that an algorithm can shatter
patterns, seems less suitable and very likely to overfit. For example:
(i.e., cardinality). To simplify: the complexity
expecting top three patterns to remain ranked as top three in terms of
of an algorithm is its property to capture
correlation sign and significance when a different data sample is used is
complex patterns and is tied to its flexibility
unlikely. By incorporating realistic execution assumptions we then limit and ability to be fit to a training set. Higher
viable times to strictly liquid hours, e.g., 8 hours rather than 24 hours, which complexity consequently also implies larger
narrows down the number of hypotheses under consideration substantially data sample requirements, i.e., the more
from 13824 to 512. Nonetheless, this still leaves us with a pretty high flexible the model the more data we need
number of potential patterns under consideration. In fact as shown in the to train it properly and ensure its stability on
following section, to a certain degree patterns vary depending on new data (i.e., test sample). In the context
of the problem we are addressing in this
subsample selection.
paper, the high number of combinations
imply high complexity, since each of them
n Autocorrelations: the analysis of overlapping returns implies high represents a hypothesis of a true pattern.
correlation between competing hypotheses. For example: measuring how The higher the number of potential
price action between 8:00 and 9:00 impacts price action measured at every hypotheses under consideration, the higher
subsequent hour for the next 24 hours (9:00-10:00, 9:00-11:00 etc. up to also the likelihood that one of them will
24h ahead) means that these target returns have a varying degree of pass a statistical test and as such be
overlapping and therefore correlation. This makes selection of a top pattern considered as true. Simultaneously
from a pool of competing and correlated hypotheses even more however, this also means that reliability of
such a result diminishes precisely because
challenging. While controlling for multiple hypotheses is reasonable in an
of the large number of hypotheses. In a
absolute sense - i.e., addressing the question of whether a hypothesis is still
similar fashion, we can simply think of the
viable and the pattern statistically significant after adjusting for false
problem from a variance-bias perspective:
discovery rate (FDR)2 - when it comes to relative ranking, controlling for
high model flexibility implies high variance
FDR makes less sense since its application does not change the relative as one of the challenges, and our approach
rank of a hypothesis. While degree of significance changes in absolute will be to resort to averaging at any stage
terms, the relative ranking does not, therefore the FDR is only useful from that is practically feasible.
an absolute but not relative perspective.
n Concept drift: a problem regularly encountered in financial markets, but
sometimes neglected, is that of concept drift. As the subsequent section
demonstrates, the type and significance of patterns often change (though
not always) depending on the subsample used for measurement. A
momentum (significant positive autocorrelation) measured in subsample
A, can become insignificant when measured on a subsample B or can even
change signs (i.e., significant reversal). While concept drift is less of a
concern in bottom up approach (hypothesis first, data second) due to
fundamental or structural reasons behind its existence, it is more likely to
cause concern in data-driven strategies (data first, explanations later).
2.2 Estimating and visualizing intraday momentum and reversal
To tackle the challenge we originally boil down definitions of momentum and
reversal to the bare fundamentals. We state that in order to label a pattern as either
2 We used the Benjamini-Hochberg method that accounts for testing of multiple hypotheses by reducing
the probability of significance accordingly. See Benjamini and Hochberg (1995) for details.
Deutsche Bank AG Page 5

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
we require a minimum of three price observations (i.e., a price triplet, see Figure 3). Figure 3: Visual schematic of a triplet
Technically speaking, a triplet is defined by a set of three prices {P , P , P } whose
1 2 3
combined directional moves determine the pattern. If we define the initial price
move as L = P − P (i.e., the lag) and the subsequent move as H = P − P (i.e., the
2 1 3 2
horizon or target), then it follows that the price action pattern is labeled as:
Source : Deutsche Bank
An example of the four basic patterns
available through definition of a triplet, two
A pattern is therefore defined as either momentum or reversal based on the relative momentum patterns (bullish and bearish)
direction of a subsequent move: a continuation of initial price action defines a and two reversal patterns (bullish and
momentum, while discontinuation defines a reversal. After defining the patterns, bearish). The middle price P2, the potential
entry price, occurs at the time-of-
we measure their occurrence empirically by independently calculating Spearman's
observation (deemed the vantage point).
rank correlations for each possible combination, adjusting measurements for false
discovery rate (FDR) to account for multiple hypothesis testing and finally observing
the degree of significant positive (momentum) or negative correlation (reversal) in
all four major asset classes. The analysis helps us estimate the strength and
visualize the type of pattern prevalent in any market over the long term as
demonstrated in the following example.
Figure 4: S&P500 emini futures at 9:00 exhibits strong positive autocorrelations Each pixel in Figure 4 represents a
(momentum) even after the adjustment for false discovery rate (momentum hypothesis about the true relationship
between the past and future price action in
patterns denoted in green)
S&P500 when the market action is
observed at 9:00am every day (local time).
The heatmap captures the multi-frequency
aspect of this price action: each column
represents the holding horizon frequency
when measured from 9:00am (i.e., first
column 9:00-10:00, second column 9:00-
11:00 etc.). Similarly, each row measures
the number of hours (lags) prior to 9:00am
that are potentially driving the subsequent
price action (i.e., the first row denotes price
action between 8:00-9:00, the second row
between 7:00-9:00 etc.). The heatmap
therefore offers a concise multi-frequency
summary of intraday autocorrelations, both
their sign and significance.
Source : Deutsche Bank, Refinitiv Tick History Database
Let us consider the S&P500 emini futures contract to outline the main idea. Figure
4 shows an example for S&P500 when long-term correlations are measured in all
possible combinations between hourly lags and hourly investment horizons
(targets) at several pre-defined times of day. Namely, the heatmap shows how
intraday price action in the US index depends on its past when 9:00 local time is
used as potential entry point (i.e., the vantage point). Our analysis records long-
term positive correlation between the past and future price action even after
controlling for FDR. This suggests that it is early morning momentum rather than
reversal that historically dominated the S&P500 price action.
Page 6 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Extending the same analysis to all possible vantage points offers additional
insights. Figure 5 shows that negative autocorrelations (reversal) dominate pre-
open hours (e.g., 2:00 to 6:00am local exchange time) while morning hours post-
open exhibit momentum. Furthermore, the analysis shows that some of the hours
do not exhibit correlations strong enough after the FDR adjustment, as
demonstrated by the absence of heatmaps altogether.
Importantly, Figure 5 helps visualize the sheer number of hypotheses under
consideration. The readers can ask themselves the following: if there are only three
patterns they had to chose out of all available hypotheses available in Figure 5
(denoted as pixels), does static selection seem appropriate? We argue that this is
not a trivial task, and propose an approach that resorts to (a) averaging and (b)
ranking as a way to address the overfitting sensitivity and improve our chances to
account for concept drift.
Figure 5: S&P500 emini results for all possible entry points; results point to both In Zlicar (2020), we highlight the
momentum and reversal measured for all lag-target combinations at different importance of accounting not only for
times of day (all after controlling for FDR) significance of correlations, but also for
economic utility potential. We therefore
also estimate after-cost risk-adjusted
returns for each statistically significant
pattern. The importance of accounting for
costs earlier in the analysis is one of the
aspects that separates intraday space from
traditional lower-frequency analysis. We
denote patterns that achieve positive after-
cost performance by superimposing blue
on hourly heatmaps so as to get an overall
impression of the time series predictability
potential, both in (a) statistical and (b)
economic sense.
Source : Deutsche Bank, Refinitiv Tick History Database
3. Adaptive pattern tracking: a modular framework
The previous section outlined the research problem of considering a high number
of momentum and reversal patterns in a market (e.g., S&P500) and pointed out
related challenges contributing to increased risk of overfitting: (a) high variance and
(b) hypotheses overlap (cross-correlations) due to a multi-frequency component.
Furthermore, as we show in Section 4.2, we previously documented also (c) the
nonstationary nature of these intraday patterns.3The latter implies a sample-
dependent characteristic of intraday momentum and reversal, and therefore points
towards the problem of concept drift: while these intraday patterns exist and are
often statistically significant, they can change from momentum to reversal and
from significant to insignificant.
3.1 Proposed approach
As we noted in Zlicar (2020b, p.3), "Higher investment breadth is the single most
attractive feature of intraday markets. Given the higher frequency of trading, the
number of independent trades can be orders of magnitude higher than those in the
3 Note that we use the terms nonstationary and concept drift interchangeably in this paper, since we do
not necessarily narrow down the concept of (non)stationary behaviour to its statistical meaning. In both
cases we are describing the same observation, namely that the underlying drivers of a market behaviour
change or vary substantially through time.
Deutsche Bank AG Page 7

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
low frequency domain. This can naturally benefit the information ratio of intraday
strategies, given how it is intimately tied to investment breadth."
The statement is in reference to Grinold and Kahn's fundamental law of active
management that defines the added value of active management as a product of a
manager's skill and their ability to apply it (i.e., the number of independent
decisions). In algorithmic trading space the skill refers to forecasting accuracy and
the ability to the number of independent bets the strategy makes (Figure 6).
Figure 6: The fundamental law of active management
Source : Grinold and Kahn (1995)
While intraday strategies generally benefit from higher breadth, this is somewhat
restricted in this project due to execution constraints. This means that higher
information ratio may arise predominantly from higher predictability of the
algorithm, namely the information coefficient term. The focus will therefore be to
select the best recent forecaster (pattern), and ideally adapt to new conditions
moving forward so as to maintain the level of IC (see Figure 9 for details).
More generally: the underlying assumption is that concept drift may be addressed
by looking at a set of models instead of a single model, where at any given time one
of the models in our set is the most appropriate for the current environment.
Assuming also that the models exhibit a degree of persistence, a ranking algorithm
should exist that then selects a model in an adaptive - rolling or even sequential -
manner. Within the context of this specific application: rather than select k < N
patterns in a static fashion we will instead consider all hypotheses at any time - by
assuming either momentum or reversal for each of them - and treat them as streams
whose predictability will be estimated and ranked frequently so as to map the most
appropriate pattern to the underlying market environment. To help with intuition -
one can also see various forecasts, patterns and streams as analysts, experts,
agents or even portfolio managers. The main assumption is that none of them
performs best all the time, but that their expertise suit a specific market
environment.
To deal with challenges mentioned so far we will then focus on two goals:
n Averaging: similarly to ensemble learning, we look to control the high
number of patterns (high variance) by averaging at any stage of the analysis,
wherever practical considerations and trading constraints allow us.
n Adaptivity: to account for concept drift we consider multiple signals or
alpha streams at any time and select the top k < N streams that worked best
in the recent past. In other words, rather than attempting to tune our
parameters using e.g. cross-validation, we break the problem into several
layers, rank patterns on a feed-forward basis and switch to top k < N
patterns or alpha streams accordingly.
Page 8 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Since the research problem is nontrivial, we propose the idea of a modular
framework that sees alpha research as a continuous effort and breaks the process
of directional strategy building into three separate problems: (a) forecasting (b)
adaptive ranking and (c) portfolio allocation. With this in mind we also split the
framework into three distinct modules, each tackling a specific objective (Figure 7).
Figure 7: Modular research framework 1st Module (M1) focuses on directional or
return forecasting of intraday price action
(can include signal filtering and position
sizing) resulting in multiple-forecasts or
signals for the same market.
2nd Module (M2) deals with signal/alpha
ranking or weighting presented to it by M1.
It tackles the optimal/adaptive selection
problem of top patterns or alphas within
the same market. The output is a single
market strategy/index.
3rd Module (M3) refers to portfolio
allocation and risk management of outputs
of M2 as it takes in strategies on individual
markets as inputs and combines them into
a final portfolio.
Source : Deutsche Bank
The framework recognizes that a modern approach to systematic investing
requires constant (re)evaluation of both new data sources and quantitative
methods. For example, a researcher may design a better forecasting method, and
once convinced with the new model, can seamlessly replace the existing M1 with
the improved version, while keeping M2 and M3 intact. The same holds for
modifications of modules M2 and M3.
Let us now look at project-specific details of each module. Figure 8, 9, and 10 outline
both (a) the general objectives of each module together with (b) their current
application used in this project. The first module summarized in Figure 8 tackles the
problem of directional forecasting, namely time series forecasting. A general
objective is to generate a forecast (or multiple forecasts) of a subsequent price
move, and hence the problem falls under the realm of supervised learning. Broadly
speaking, the focus is on generating views, forecasts or signals that ideally capture
different types of market behaviour.
Deutsche Bank AG Page 9

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Figure 8: Module 1: Directional forecasting
Source : Deutsche Bank
The second module, detailed in Figure 9, deals with selection and ranking of a
subset of all forecasts or signals (e.g., strategy permutations or alphas) it is
presented with by M1. In this project, ranking in M2 is further split into three layers,
each addressing a project-specific task. Figure 9 breaks down the three layers and
also introduces a quality metric q used for ranking of optimal forecasters.
Figure 9: Module 2: Signal or alpha stream ranking
Source : Deutsche Bank
The after-cost aspect of this metric is an important one - it means that the algorithm
ranks higher those signal combinations that have both (a) higher precision and (b)
that are economically feasible. In other words, it assigns higher values to signals
whose forecasts are consistently more successful relative to their peers, and whose
forecasts also turned into profitable trades.
Page 10 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Figure 10: Module 3: Portfolio construction and risk management
Source : Deutsche Bank
Finally, the third module tackles the problem of asset allocation to the final
strategies on each individual market (Figure 10). In this paper we follow the
allocation approach proposed in Anand and Zhang (2020) and applied in Zlicar
(2020), namely we apply (a) hierarchical risk parity, (b) factor momentum and (c)
drawdown control to allocate assets on monthly basis.
4. Experiments
The experimental part focuses on practical implementation, and we begin by
examining predictability potential of a weekly adaptive algorithm, whose objective
is to select best lag-target combination for each individual vantage point within
each market. Next, we filter out and/or rank top k vantage points per market based
on their trend and skewness profiles. Finally, we select a single entry threshold and
speed sensitivity combination to obtain the strategy for the underlying market. All
selections are performed in a multi-window feed-forward fashion, the exact same
algorithm is applied on all markets. Experimental analysis ends in December 2019
the latest. But before diving into the algorithm, we describe practical aspects
related to data sampling, TWAP estimation, and we also summarize statistical
results of intraday momentum and reversal that form basis for the rest of the paper.
4.1 Data, execution assumptions and other practical aspects
The analysis focuses on 46 liquid markets in cross-assets space, namely equities,
commodities and currencies (Figure 11). Most data availability starts in 2007,
except for a couple of commodities (grains and base metals) where sufficient
quality starts in 2009. All futures markets are rolled in a manner that ensures that
only the most liquid contracts are modelled,4a feature most pertinent to
commodities. Finally, in case of base metals we modelled LME's 3M forwards. This
means, that while we allow for overnight holding in rest of the markets, in case of
base metals all modelling assumes any open positions are closed by the end of the
day.
4 Rolling methodology was selected after discussion with our trading desk.
Deutsche Bank AG Page 11

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Figure 11: Asset universe snapshot
Source : Deutsche Bank
Sampling protocol and execution assumptions used in our analysis are as follows:
n Time-weighted average prices (TWAPs): our building blocks are 1-min TWAP calculations are performed so as to
TWAPs estimated from 5-second price snaps, separately for bid and ask take into account intricacies of individual
side. We then use these 1-min averages to calculate n-min TWAPs. In this market's open and closing times. Generally
paper n equals 20 minutes, and any reference to a price from this point speaking markets open exactly on the hour
onward means a 20-min TWAP unless stated otherwise. (e.g. 9:00) or half hour (e.g., 8:30). They
also mostly close on the hour (e.g., 17:00)
n Data preprocessing and liquidity: we emphasize the importance of or on half hour (e.g., 17:30). Since the
differentiating between prices sampled for the purpose of signal requirement is to estimate patterns on
calculation and prices used for target (pnl) calculation. While signal every round hour this means subtle but
calculation allows for freedom in terms of preprocessing (cleaning, important differences exist when it comes
to signal calculation, embargo and entry
interpolation etc.), when it comes to prices used for calculation of a
and exit price estimation in markets with
theoretical trade, we refrain from any preprocessing. The only requirement
different open and closing time
we impose is that all twenty 1-min price observations in our TWAP
combinations. To illustrate an example: a
calculation exist for both bid and ask side as a matter of robustness. The
market that opens exactly at 9:00 has 20
assumption we make is that, during highly liquid times the absence of min signal TWAP sampled during 8:40-
prices can only mean the data is either unreliable or missing due to lack of 9:00, first entry TWAP at 9:10-9:30, and
liquidity on that day. first possible exit TWAP 9:40:10:00. A
market that opens half an hour earlier at
n Execution embargo: to account for practical aspects of execution we allow 8:30, has entry TWAP sampled between
for 10-min signal embargo - the time between the moment the signal is 8:10-8:30, first entry price at 8:40-9:00, but
calculated and the instant that a hypothetical trade commences execution. first exit also at 10:00. Similar decisions had
to be made when it comes to closing times
n Dealing with asynchrony: all equity and commodity markets are modelled (e.g., 17:00 vs. 17:30) and when sampling
in local exchange time while currencies are modelled in London time since
exit prices for occasions when positions
London session is arguably the dominating, high-liquidity session for G10 were held over night (we will let our
FX. Time zone asynchrony requires careful consideration whenever readers contemplate various possibilities) .
comparing markets (a) across time zones as well as (b) across frequencies, We made every effort to take practical
i.e., within the same market but where signals, targets and vantage points considerations into account, which
may introduce forward looking biases due to the multi-frequency required making decisions as to best
component of a strategy. A straightforward way to shield against such sampling practice to (a) keep in line with
the original request of considering hourly
biases is to constrain any cross-market or cross-frequency comparisons to
signals, but also (b) ensuring we do not
weekly frequency. In our case the earliest such comparisons occur at the
ignore the first and last 30 minutes of any
end of the US market close each Friday, and all positions are closed by the
trading day since the first and last half an
end of the week the latest (i.e., no positions are held over the weekend).
hour play an important role in intraday
space, see e.g. Baltussen et al. (2021).
4.2 Intraday momentum and reversal: empirical evidence
This section summarizes statistical evidence in favour of time series momentum
and reversal in major markets, and demonstrates that past price action could be
considered to generate forecasts of future price moves. Also, we address the
question of concept drift: how do these patterns depend on sample selection both
Page 12 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
in terms of (a) pattern type a well as (b) statistical significance. To address this we
performed the following experiments5:
1. Resample data blocks with replacement:
n (1.1) Sample size N=12Y, block size S=3Y, bootstrap M=1000 times.
2. For each block m=1, …,M, and each individual vantage point v=1, …, V:
n (2.1) Sample only days when signal (lag) returns fall into the top/bottom
percentiles in terms of magnitude (i.e., ignore weaker signals) and measure
correlation with subsequent price action. Perform for all lag-target
combinations within each vantage point (i.e., obtain a heatmap).
n (2.2) Adjust all correlations for FDR, and keep only those that still pass the
test afterwards (p < 0.15). For each vantage point calculate the average of
significant correlations, and the percentage of significant patterns as a
fraction of all patterns considered for that vantage point. Also, record the
number of blocks (out of M=1000), when sufficient fraction of
combinations in each heatmap was significant (more than 10% of a
heatmap's surface).
The analysis shows that (a) degree of correlation significance varies with randomly
selected 3Y blocks and (b) at times correlation sign changes with each subsample.
This points towards concept drift, e.g., times-of-day exhibiting momentum
(reversal) during one historical subsample, can not only become insignificant, but
turn into reversal (momentum) patterns. The following charts summarize the main
findings.
Figure 12, 13, and 14 show bootstrapping results for equities broken down by the Average rho: to illustrate a point, let's look
three main geographical regions: North America, Europe and Asia. The top row at the top row in Figure 12 and its box
above the 9:00am local time. The box,
shows a sampling distribution of average rank correlations (Average rho) measured
hovering around value of 0.1 (momentum),
at different times of day (times of day denoted on x-axis). The middle row captures
shows sampling distribution of m
the information content (or richness) within a vantage point (heatmap), i.e., the correlation estimates (where m denotes the
fraction of significant lag-target combinations in each of randomly sampled number of satisfactory blocks in terms of
heatmaps that passed the statistical test after FDR correction (Info.).The bottom significance of correlations). At each
iteration we calculated correlations for all
row shows the percentage of all M iterations when a specific vantage point was
lag-target combinations at 9:00 (i.e.,
classified as having satisfactory fraction of significant patterns (Signif. (%)).
estimated a heatmap similar to that in
Figure 4), kept only significant ones (after
The three figures show that in terms of correlation sign it is predominantly FDR adjustment) and took their average
momentum that dominates all three regions during earlier local times, and that (within heatmap), then repeated this 999
more times (since M=1000) and finally
afternoons often contain mix of momentum and reversal when measured at
combined all m average correlations in the
random times in history. We also note that the fraction of randomly sampled 3Y data
box above the 9:00 vantage point.
blocks that satisfies statistical criteria regardless of the pattern type varies
throughout the day and generally lies between 20-50% of sample blocks Info.: staying with the 9:00 example in
(considering all three regions). This result implies that while equity markets on Figure 12 - the middle row captures the
information content of 9:00 heatmaps (the
average exhibited significant periods of momentum and reversal, there were also
fraction of colored area), and shows that
periods when very few patterns - if any - exhibited significant autocorrelations.
roughly half of all lag-target combinations
measured at 9:00 passed the statistical test.
5 Experiments were originally performed as part of our GFM report and so we do not repeat the analysis
here. While the sampling is somewhat different the results largely reflect our observations during the
analysis performed in this paper (e.g., momentum in equities and energy, also in G10 EUR, while
stronger reversal patterns were detected in G10 USD). More importantly, the main result we are
highlighting does not change: (a) intraday momentum and reversal patterns exist and (b) their
significance and sometimes also sign are to an extent sample dependent.
Deutsche Bank AG Page 13

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Figure 12: North America Figure 13: Europe Figure 14: Asia
Source : Deutsche Bank, Refinitiv Source : Deutsche Bank, Refinitiv Source : Deutsche Bank, Refinitiv
Figure 15 to 18 show results for energy futures and spot FX, where we further split Signif. (%): bars in the bottom row of
both asset classes into relevant subsets or sectors. Energy futures are analyzed Figure 12 convey information about the
percentage of heatmaps (a heatmap for
based on their local exchange time zones (US and Europe), while G10 currencies are
each of m=1, …, M randomly sampled 3Y
split into EUR/FX and USD/FX subsets (both in London time). We see that energy
blocks) that had a satisfactory level of
markets exhibit momentum behaviour at roughly the same time after adjusting for information content. In our example, less
the time zone lag. Morning US hours, and afternoons in Europe point towards than 20% of randomly sampled blocks
positive average autocorrelations and as such suggest that the earlier price action show satisfactory strength of time series
correlation at 9:00, pointing towards the
tends to maintain its direction, while hours later in the day show signs of possible
importance of sample selection.
reversion (e.g., 14:00 US and 18:00 and 19:00 London).
Figure 15: Energy (US) Figure 16: Energy (Europe)
Source : Deutsche Bank, Refinitiv Tick History Database Source : Deutsche Bank, Refinitiv Tick History Database
Page 14 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Figure 17: G10 EUR Figure 18: G10 USD
Source : Deutsche Bank, Refinitiv Tick History Database Source : Deutsche Bank, Refinitiv Tick History Database
In currency markets, we note that G10 EUR exchange rates exhibit a clear
momentum in early afternoon (12:00 to 14:00), and reversal after the close of local
exchanges (17:00). The G10 USD crosses however seem to be more driven by
reversal throughout the day. Nonetheless, as we already observed in equities and
commodities, our analysis also demonstrates that while certain times of day exhibit
clearer patterns, it is often also the case that correlation signs switch and that a
fraction of subsamples fail to show significant results.
4.3 Signal and alpha ranking
As mentioned in Section 3.1 we focus on the IC term in the fundamental law of asset
management equation. Since 1st and 3rd modules are framed already - i.e., forecasts
are produced by past price action and portfolio framework follows Zlicar (2020) - the
main focus here will be on the 2nd module: adaptive ranking and averaging of a high
number of data streams (patterns, strategies and/or alphas).
A practical implementation of a systematic strategy almost always requires
Figure 19: Signal filtering
introduction of additional parameters, such as filtering thresholds and rolling
window lengths for example, which are often optimized in-sample via grid-search
type of exercise. We argue that the introduction of such parameters on top of
already highly flexible models makes in-sample optimisation less appropriate.
Instead, we track and rank performance of all combinations dynamically, where we
estimate their quality from perspectives of both (a) forecasting accuracy and (b)
investment utility. To control the high variance of such an algorithm, we break down
feed-forward ranking into several layers and average wherever practical constraints
allow us to do so.
Source : Deutsche Bank
To achieve this we run a three layer exercise, with the objective of adaptively
assessing, ranking and selecting the optimal triplet, entry threshold and optimal Signal filtering depends on conditional
speed of learning. See Figure 9 for details, and a concise summary below: volatility of a lagged return (i.e., EWMA
with a 1-month half-life) and ensures the
algorithm only reacts to price action in the
1. Layer 1: find the optimal lag-target combination for each vantage point by
top/bottom quantiles of a signal's
calculating the quality metric q defined in Figure 9. Calculate q for every
conditional distribution. Figure 19 shows an
combination using 4 rolling windows, average and rank, with a step size of example for entry threshold value of
Deutsche Bank AG Page 15

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
1 week, then re-estimate. This layer results in one stream per vantage point. e=0.35, in which case the algorithm
ignores the 30% of the weakest signals
2. Layer 2: select dynamic streams of top k vantage points by measuring (a) (15% on each side around the mean).
the long-term trend of their after-cost pnls using the MK test and (b) their
skewness. Select only streams with a positive long-term trend and a
positive skew. Calculate the two metrics using 4 rolling windows, average
and filter, with a step size of 12 weeks, then re-estimate. This layer results
in one strategy per market for each of the 12 parameter combinations of
signal entry threshold E = [0.45, 0.35, 0.25, 0.15] and learning speed S =
[0.5, 1, 1.5].
3. Layer 3: select the optimal threshold-speed pair {e,s} by ranking the 12 The speed parameter denotes a multiplier
strategies from the second layer dynamically using an equally-weighted that tilts the middle windows towards or
rank of (a) the MK test's Tau (b) average drawdown (vol. adjusted) and (c) away from the fastest window. As
Sortino ratio. Average and rank over 4 rolling windows, with a step size of mentioned we average over four different
12 weeks, then re-estimate. Remain activated only as long as the top windows throughout the analysis, where
the first three use an exponential decay and
ranked {e,s} maintains a positive MK test, otherwise revert to cash. This
the slowest is an expanding window. The
layer results in one stream (strategy or index) per market.
values in S = [0.5, 1, 1.5] then determine
the tilt of the two middle windows to either
Note that we perform majority of the analysis on currency markets as a matter of the fastest window (s=0.5) or towards the
robustness (predictability and parameter sensitivity experiments), and hold out slowest window (1.5). This helps us
equities and commodities for testing purposes in later stages. Our observation average various metrics over multiple
windows, but ultimately boils down
while performing the analysis was that the first layer showed the most potential in
learning speed to a single parameter where
terms of predictability, while second and third layers were trickier and as such
we can interpret values in S = [0.5, 1, 1.5]
pointing towards fast conversion of the ranking algorithm. as fast, equally-spaced or slow.
Figure 20 demonstrates the first layer on EUR/USD exchange rate when lag-target
is optimized in a feed forward fashion on a weekly basis.
Page 16 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Figure 20: Top: adaptive selection of optimal lag-target combination for the Figure 20 shows an example of running our
EUR/USD at 14:00 is denoted in blue, median in orange. Bottom: spread weekly-switching algorithm on EUR/USD
(adaptive - median) increasing over time (Jan 2007 - Dec 2019). for the 14:00 vantage point and reacting
only to top/bottom 35% of strongest signals
(signal threshold of e=0.35). By calculating
a pattern's quality metric for all lag-target
combinations and selecting the top ranked
one every week we obtain the blue curve.
Results are cumulative sums of
standardized returns (pre-cost), and what
we are looking for is consistent
outperformance of weekly adaptive signal.
Bottom chart shows a long-term spread
between the adaptive signal (blue) and the
median (yellow curve). We see that over
the long term the adaptive switching adds
value as demonstrated by the upwards
slopping spread (Mann-Kendall trend test
on spread returns Tau value of 0.8), and the
t-test for comparison of means (adaptive vs
median) is 1.7 (its related p-value is 0.09).
Source : Deutsche Bank, Refinitiv Tick History Database
Figure 21 and 22 summarize Figure 20 for all seventeen G10 crosses by plotting the
significance of t-test of means against the trending of the spread between the
adaptive curve and the median of all combinations: all four entry thresholds and all
viable vantage points. We are hoping to observe the majority of markers in the top
right-hand corner: positive Tau values (x-axis) and high significance of t-test for
comparison of means on y-axis (showing high confidence as 1 - p, the higher the
value the more likely that the two streams have significantly different means).
Figure 21 shows results for the assumption of momentum and Figure 22 for
reversal. Both figures demonstrate that potential for predictability exists in both
types of patterns, but they also highlight the risk of overfitting as captured by the
markers in the top left corners of both charts.
Deutsche Bank AG Page 17

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Figure 21: Momentum Figure 22: Reversal
Source : Deutsche Bank, Refinitiv Tick History Database Source : Deutsche Bank, Refinitiv Tick History Database
Predictability experiments described so far focused solely on potential of a weekly
ranker to correctly identify lag-target combinations that are likely to rank higher
than their peers in terms of forecasting power. We now take our analysis further,
namely the analysis focuses on trading application where we also introduce (a)
dynamic position sizing and (b) transaction costs.6
To achieve the former we introduce a position sizing mechanism that scales
Figure 23: Position sizing
positions based on conditional volatility cross-over7 of the underlying target return.
The crossover is standardized and the resulting z-scores8 mapped between 0 and
1 using a combination of two mapping functions: a sigmoid and an adjusted sine
function (Figure 23). The intuition is that - given a relatively accurate forecaster - we
prefer to take risk when volatility is steadily increasing and trading costs are more
likely to be covered. Introduction of this feature is not negligible and it suggests that
our strategy becomes defensive in nature - increasing positions when a market's
short-term volatility increases relative to a longer volatility, and decreasing
positions when short-term volatility subsides.9Scaling positions with volatility is a
standard component in intraday momentum strategies, whereas it is not
necessarily the most intuitive approach for reversion. 10While we do not rule out
Source : Deutsche Bank
application to reversion - indeed we see encouraging results in a number of markets
- we decided to focus on intraday momentum when constructing the final portfolio Positions depend on volatility cross-over,
due to dynamic scaling mechanism being more suitable for momentum type where we map the z-scores using a
combination of a sigmoid (black) and a sine
strategies.
function (yellow). The chart shows (A)
position via sigmoid: 1/(1+exp(-z)), (B)
Next, we analyze whether any specific learning speed (s) or entry threshold (e) stand position via adj. sine 0.5x(1 + sin(z)) and (C)
out as a particularly good fit. We run the second layer for all twelve {e,s} the combined position 0.5x(A + B) in blue.
combinations, calculate after-cost Sharpe ratios for all seventeen G10 currency Note that in the application we take the
sum (not the average) of values obtained
crosses and visualize them in Figure 24. The figure shows a slight preference for a
from sigmoid and sine functions, and the
leverage therefore varies roughly between
0.2 and 1.8.
6 Trading costs were determined after discussion with our trading desk.
7 We use EWMA models with half lives of 1 month and 3 month to estimate faster and slower volatilities.
8 The resulting z-scores are further capped by setting the lower and upper bounds at [-3, 3], respectively.
9 We also tested scaling against the volatility cross-over and without scaling. With rare exceptions
scaling with volatility showed the most potential.
10 In other words, increasing leverage while reverting against the market during high volatility episodes
in a strategy style that more often than not exhibits a negative skew profile can be extremely risky. See
for example Carver (2015).
Page 18 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
more stringent filtering - lower entry threshold values mean more aggressive
filtering - which is a sensible result. Assuming a consistent accuracy of the
forecaster, the strategy gains in net terms due to less frequent trading and hence
automatically lower costs. Looking at variation of results with respect to speed
adaptivity, we see no clear preference. While this means we cannot choose a single
speed value going forward, it simultaneously points towards robustness of our
algorithm in terms of reduction of sample selection bias.
Figure 24: Parameter sensitivity Each box in Figure 24 summarizes after-
cost Sharpe ratios for all seventeen
currency crosses when a specific {e, s}
combination is used to filter momentum
signals and use faster (s=0.5), equally-
spaced (s=1) or slower windows (s=1.5) to
estimate which vantage points are both (a)
upwards trending and (b) historically
exhibit positive skewness.
Source : Deutsche Bank, Refinitiv Tick History Database
Finally we address the last step, namely in the third layer we now select the single
best {e, s} combination from the 12 possibilities. To achieve this we focus on
investment utility as measured by a combination of three features: (a) Mann-
Kendall (MK) test (b) average drawdown and (c) Sortino ratio. The idea is to
incorporate preferences similar to that exhibited by an investment committee:
when presented with 12 different CTA strategies, we assume members of an
investment committee prefer strategies with upward trending performance
momentum, lower average drawdowns, and higher average returns relative to
downward volatility.
Figure 25 shows the three descriptive features and their correlation to the
underlying after-cost Sharpe ratios for all 17 currency pairs and twelve parameter
combinations per cross. We see the results are as expected - strategies with higher
(lower) Sharpe ratios tend to have upwards (downwards) trending behaviour
captured by the MK test, exhibit lower average drawdowns and unsurprisingly have
higher (lower) Sortino ratios.
While the features are highly correlated to Sharpe ratios, they also capture different
investment and risk characteristics, and as such help with variance and noise
reduction due to their averaging. Therefore, we use the features to select the top
{e,s} combination on rolling basis, where we estimate features using four different
rolling windows, get the average rank for each of the twelve {e,s} combinations and
select the top ranked strategy every 12 weeks. Finally, the model only remains
active as long as the top ranked combination retains a positive long-term
Deutsche Bank AG Page 19

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
momentum (MK test), and reverts to cash otherwise.
The third layer therefore results in a single strategy per market, and completes the
second module, the outputs of which then enter into the third module addressing
asset allocation and risk management.
Figure 25: Descriptive features capturing performance momentum and risk profiles of individual strategy combinations:
Mann-Kendall's Tau statistic, average (standardized) drawdown and Sortino ratio.
Source : Deutsche Bank, Refinitiv Tick History Database
4.4 Portfolio construction and performance analysis
Portfolio construction and risk allocation represent the third and last module of our
framework. We follow methodology summarized in Figure 10 in Section 3.1. The
approach combines (a) hierarchical risk parity (HRP), (b) factor momentum (FM)
and (c) constant proportion portfolio insurance (CPPI):
1. Initially, the three steps are applied independently within each asset class
to obtain class-specific intraday momentum sub-portfolios.
2. Next, the three sub-portfolios are combined by repeating the procedure,
but by also applying a leverage factor of two to increase the overall portfolio
volatility.
Rather than using a dynamic approach to asset selection, the portfolio constituents Our experiments generally showed the
are selected by performing stationary bootstrap analysis (Politis and Romano, strongest results in markets such as North
American equities, WTI and a couple of
1994). We select any asset whose net Sharpe ratio passes the hypothesis testing,
currencies (e.g., EUR/AUD, EUR/JPY).
namely rejection of a zero Sharpe at p < 0.25 (see Zlicar (2022) for example). The
European equities were much trickier: we
analysis is performed using sample data between Jan 2010 and Dec 2019, and know from our past analysis that during the
results in a portfolio of 25 markets: 8 equity indices (3 North America, 5 Europe), 4 period between 2015 and 2020 European
commodities (WTI, Brent, Heating oil, and Nickel) and 13 currencies (7 EUR/FX and indices do not return significant intraday
patterns (i.e., empty heatmaps), but the
6 USD/FX). The reason for performing static selection is that dynamic approach is
Page 20 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
not straightforward: (a) periods of deactivation in some markets can be long, which static selection included some of the
indices due to their pre-2015 performance.
can distort covariance estimates, and also (b) some markets, such as grains for
This results in inclusion of some of the
example, get barely activated (e.g., 6 month activation in the 10 year period). In the
European markets that we otherwise might
latter case the stationary bootstrap is not appropriate either, in which case we wish to exclude as part of informed
performed a discretionary check to exclude such markets. As mentioned, the screening before launching a strategy.
modular framework envisions continuous R&D, and this includes improvements However, this also acts as an additional
robustness check for our portfolio
towards dynamic portfolio selection.
framework, since the inclusion of weaker
constituents tests our factor momentum
Figure 26 shows the three sub-portfolios and the final combined intraday and drawdown control mechanisms.
momentum portfolio with a leverage factor of L=2. We observe the overall
defensive profile of all four portfolios, a result of dynamic position scaling at the
signal level and filtering streams with (a) positive trend and (b) positive skewness.
Figure 26: Portfolio performance (asset selection performed between Jan 2010
and Dec 2019, post Jan 2020 is the test set).
1.8
1.7
1.6
1.5
1.4
1.3
1.2
1.1
1
0.9
2010 2011 2012 2013 2014 2015 2016 2017 2018 2019 2020 2021 2022 2023 Historical after-cost Sharpe ratios on yearly basis, grey in-sample,
colored test sample.
EQ CM FX Portfolio (L=2)
Source : Deutsche Bank, Refinitiv Tick History Database
We note that using Sharpe ratios to assess quality of a strategy with profile closer
to defensive can be incomplete due to periods of stagnating performance or even
bleed combined with bursts of higher performance. Figure 27 plots Sharpe vs.
skewness estimates for individual years in our test sample. While Sharpe ratios
vary, the skewness profile remains consistently positive.
Deutsche Bank AG Page 21

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Figure 27: Yearly performance in test sample (Sharpe ratio and skewness)
7
2020
6
5
s
s 4
e
n
w
e 3 Full sample
k
S
2 2022
1
2023
2021
0
-1 -0.5 0 0.5 1 1.5 2
Sharpe ratio
Source : Deutsche Bank, Refinitiv Tick History Database
Finally, the risk factor analysis (Zhang and Anand (2020)) shows that portfolio
cannot be explained by macro risk factors (Figure 28). Both risk contribution and
return attribution analysis show portfolio performance to be driven by the residual
component. This is a sensible and expected result for an intraday strategy. While
intraday price action may correspond to economic announcements and macro
news, it is unlikely that the average intraday behaviour will change substantially as
a result of slow moving macro factors.
Figure 28: Macro risk analysis
Risk contribution (%) Return attribution
100% 0.15%
0.13%
80%
0.11%
60% 0.09%
0.07%
40%
0.05%
20% 0.03%
0.01%
0%
-0.01%
-20% -0.03%
Source : Deutsche Bank, Refinitiv Tick History Database
5. Summary
While predictability of price action in financial markets remains a contested topic,
this paper demonstrates that, although not straightforward, financial markets may
not be entirely random. We show that intraday momentum and reversal exist in
most markets, and that a simple adaptive signal that tracks and ranks an intraday
pattern's directional accuracy on weekly basis manages to outperform a simple
median benchmark.
Page 22 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Practical implementation requires introduction of a number of additional
parameters, such as filtering thresholds and rolling window lengths for example.
We argue that introducing these parameters on top of already highly flexible
models makes in-sample optimisation less appropriate. Instead, we track
performance of all combinations, estimate their quality from perspectives of both
(a) forecasting quality and (b) investment utility. To control the high variance of such
an algorithm, we break down feed-forward ranking into several layers and average
wherever practical constraints allow us to do so.
While this reduces sample-dependance, the overfitting remains a challenge, and
we stress the importance of risk control. Our portfolio construction framework
controls this by applying a two layer approach that includes factor momentum and
drawdown control. Overall, our framework demonstrates potential on a number of
markets, namely currencies (momentum and reversal), US equities (momentum)
and energy (momentum). We construct an intraday momentum portfolio with
defensive characteristics that sets a benchmark for our future research.
More importantly, we propose a general framework for design of directional
strategies that is modular in nature and that recognizes alpha research as a
continuous process. It breaks down directional strategies into three distinct
modules, each tackling a specific challenge, which allows for parts of strategy to be
improved as further progress in any of the three modules is made. This paper will
therefore serve as a reference for future experiments as we steadily propose
improvements in each of the three modules.
References
Anand, V., and Zhang, G., 2020. Keep Calm and Stay Market Neutral, Deutsche
Bank Quantcraft.
Anand, V., Farmakas, A., Gonzalez, J., Natividade, C., Tomasi, G., Zhang, G., and
Žličar, B., 2021. Global Factor Monitor: Markets at a Crossroads. Deutsche Bank.
Baltussen, G., Da., Z., Lammers, S., and Martens, M., 2021. Hedging Demand and
Market Intraday Momentum. Journal of Financial Economics, 142, pp. 377-403.
Benjamini, Y., and Hochberg, Y., 1995. Controlling the False Discovery Rate: a
Practical and Powerful Approach to Multiple Testing. Journal of the Royal Statistical
Society, 57, pp. 289-300.
Carver, R., 2015. Systematic Trading, Harriman House.
Fama, E., 1970. Efficient Capital Markets: A Review of Theory and Empirical Work.
Journal of Finance, 25, pp. 383-417.
Grinold, R.C., and Kahn, R.N., 1995. Active Portfolio Management. 1st Edition,
Probus.
Hurst, B., Ooi, Y. H., and Pedersen, L. H., 2013. Demystifying Managed Futures.
Journal of Investment Management, 11, pp. 42-58.
Deutsche Bank AG Page 23

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Kim, A. Y., Tse, Y., and Wald, J. K., 2016. Time Series Momentum and Volatility
Scaling. Journal of Financial Markets, 30, pp. 103-124.
Moskowitz, T. J., Ooi, Y. H., and Pedersen, L. H., 2012. Time Series Momentum.
Journal of Financial Economics, 104, pp. 228-250.
Natividade, C., Mesomeris, S., Alvarez, M., Beceren, M., and Davies, C., 2013.
Colours of Trend. Deutsche Bank Quantcraft.
Politis, D., and Romano, J. P., 1994. The Stationary Bootstrap. Journal of the
American Statistical Association, 89, pp. 1303-1313.
Samuelson, P., 1965. Proof that Properly Anticipated Prices Fluctuate Randomly.
Industrial Management Review, 6, pp. 41-49.
Vapnik, V., 1998. Statistical Learning Theory. Wiley.
Zhang, G., and Anand, V., 2020. Understand Your Risk, Deutsche Bank Quantcraft.
Žličar, B., 2020. The Intraday Lab: Catching the Beat. Deutsche Bank Quantcraft.
Žličar, B., 2020b. The Intraday Lab: Trading the Clock. Deutsche Bank Quantcraft.
Žličar, B., 2022. The Gap Factor with Currency Focus. Deutsche Bank.
Page 24 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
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
in this report. Blaz Zlicar.
Deutsche Bank AG Page 25

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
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
general coverage list and also on the covered company's page. A Catalyst Call represents a high-conviction belief by an analyst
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
product of the analyst's judgment. The financial instruments discussed in this report may not be suitable for all investors, and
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
indexing the contracted cash flows to inflation, to FX depreciation, or to specified interest rates - these are common in
emerging markets. The index fixings may - by construction - lag or mis-measure the actual move in the underlying variables
they are intended to track. The choice of the proper fixing (or metric) is particularly important in swaps markets, where floating
coupon rates (i.e., coupons indexed to a typically short-dated interest rate reference index) are exchanged for fixed coupons.
Funding in a currency that differs from the currency in which coupons are denominated carries FX risk. Options on swaps
(swaptions) the risks typical to options in addition to the risks related to rates movements.
Derivative transactions involve numerous risks including market, counterparty default and illiquidity risk. The appropriateness
Page 26 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
of these products for use by investors depends on the investors' own circumstances, including their tax position, their
regulatory environment and the nature of their other assets and liabilities; as such, investors should take expert legal and
financial advice before entering into any transaction similar to or inspired by the contents of this publication. The risk of loss
in futures trading and options, foreign or domestic, can be substantial. As a result of the high degree of leverage obtainable
in futures and options trading, losses may be incurred that are greater than the amount of funds initially deposited - up to
theoretically unlimited losses. Trading in options involves risk and is not suitable for all investors. Prior to buying or selling an
option, investors must review the 'Characteristics and Risks of Standardized Options", at http://www.optionsclearing.com/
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
research.db.com/Research/ on each company's research page. Investors are strongly encouraged to review this information
before investing.
Deutsche Bank (which includes Deutsche Bank AG, its branches and affiliated companies) is not acting as a financial adviser,
consultant or fiduciary to you or any of your agents (collectively, "You" or "Your") with respect to any information provided in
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
Calls ("CC") from SOLAR ideas; the rating categories for Catalyst Calls originated in the Americas region have been made
consistent with the categories used by Analysts globally; and the effective time period for CCs has been reduced from a
maximum of 180 days to 90 days.
United States: Approved and/or distributed by Deutsche Bank Securities Incorporated, a member of FINRA, NFA and SIPC.
Analysts located outside of the United States are employed by non-US affiliates that are not subject to FINRA regulations.
European Economic Area (exc. United Kingdom): Approved and/or distributed by Deutsche Bank AG, a joint stock
corporation with limited liability incorporated in the Federal Republic of Germany with its principal office in Frankfurt am Main.
Deutsche Bank AG is authorized under German Banking Law and is subject to supervision by the European Central Bank and
by BaFin, Germany's Federal Financial Supervisory Authority.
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
office at 14th Floor, The Capital, C-70, G Block, Bandra Kurla Complex, Mumbai (India) 400051. Tel: + 91 22 7180 4444. It is
registered by the Securities and Exchange Board of India (SEBI) as a Stock broker bearing registration no.: INZ000252437;
Deutsche Bank AG Page 27

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
Merchant Banker bearing SEBI Registration no.: INM000010833 and Research Analyst bearing SEBI Registration no.:
INH000001741. DEIPL's Compliance / Grievance officer is Ms. Rashmi Poddar (Tel: +91 22 7180 4929, email ID:
complaints.deipl@db.com). Registration granted by SEBI and certification from NISM in no way guarantee performance of
DEIPL or provide any assurance of returns to investors. Investment in securities market are subject to market risks. Read all
the related documents carefully before investing. DEIPL may have received administrative warnings from the SEBI for
breaches of Indian regulations. Deutsche Bank and/or its affiliate(s) may have debt holdings or positions in the subject
company. With regard to information on associates, please refer to the "Shareholdings" section in the Annual Report at: https://
www.db.com/ir/en/annual-reports.htm.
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
and related information at https://www.dbresearch.com/PROD/RPS_EN-PROD/PROD0000000000521304.xhtml. Where
research refers to any particular financial product recipients of the research should consider any product disclosure statement,
prospectus or other applicable disclosure document before making any decision about whether to acquire the product. In
Page 28 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:27+00:00. DO NOT REDISTRIBUTE
5 September 2023
Quantcraft
preparing this report, the primary analyst or an individual who assisted in the preparation of this report has likely been in contact
with the company that is the subject of this research for confirmation/clarification of data, facts, statements, permission to use
company-sourced material in the report, and/or site-visit attendance. Without prior approval from Research Management,
analysts may not accept from current or potential Banking clients the costs of travel, accommodations, or other expenses
incurred by analysts attending site visits, conferences, social events, and the like. Similarly, without prior approval from
Research Management and Anti-Bribery and Corruption ("ABC") team, analysts may not accept perks or other items of value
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
Deutsche Bank AG Page 29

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