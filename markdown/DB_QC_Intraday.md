Deutsche Bank
Research
DB QIS Research
The Intraday Lab:
Generalization of Time Series
Momentum and Reversal
#PositiveImpact
September 2023
Research Team
Blaz Zlicar, Ph.D.
Vivek Anand
blaz.zlicar@db.com
Clayton Gillespie
Caio Natividade
Gianpaolo Tomasi
Ganchi Zhang
Blaz Zlicar
IMPORTANT RESEARCH DISCLOSURES AND ANALYST CERTIFICATIONS LOCATED IN APPENDIX 1. Note to U.S. investors: US
regulators have not approved most foreign listed stock index futures and options for US investors. Eligible investors may be able to
get exposure through over-the-counter products. Deutsche Bank does and seeks to do business with companies covered in its
research reports. Thus, investors should be aware that the firm may have a conflict of interest that could affect the objectivity of
this report. Investors should consider this report as only a single factor in making their investment decision. MCI (P) 097/10/2022.
TMG
60:94:32
3202/90/60
:no
detubirtsiD
Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
7T2se3r0Ot6kwoPa

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
Table of Contents
| 1. Introduction                                   | 2                  |     |
| ------------------------------------------------- | ------------------ | --- |
| 2. Throwing down the gauntlet                     | 4                  |     |
| 3. Adaptive pattern tracking: a modular framework | 8                  |     |
| 4. Experiments                                    | 23                 |     |
| 5. Summary                                        | 27                 |     |
| Deutsche Bank                                     | DB QIS Research    |     |
| Research                                          | blaz.zlicar@db.com | 1   |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
1. Introduction
Intraday CTA: alpha decay, complexity and a need for continuous R&D
| Systematic |     | CTA strategies |     | rely | predominantly |     |     | on past | price |     |     |
| ---------- | --- | -------------- | --- | ---- | ------------- | --- | --- | ------- | ----- | --- | --- |
actiontoinforminvestmentdecisionmaking.
| Intraday            | space  | represents |                | a unique       |      | challenge: |             | it has notoriously |            |     |     |
| ------------------- | ------ | ---------- | -------------- | -------------- | ---- | ---------- | ----------- | ------------------ | ---------- | --- | --- |
| low signal-to-noise |        |            | ratio          | and its        | main | advantage  |             | is breadth         | – but      |     |     |
| what if             | the    | latter     | is constrained |                | –    | can        | we          | adaptively         | switch     |     |     |
| within              | a high | number     | of             | autocorrelated |      |            | hypotheses, |                    | forecasts, |     |     |
signalsoralphas?
| To tackle       | the          | challenge, |      | we propose   |          | a modular |         | framework | that      |     |     |
| --------------- | ------------ | ---------- | ---- | ------------ | -------- | --------- | ------- | --------- | --------- | --- | --- |
| splits research |              | tasks      | into | three        | distinct | research  |         | problems: | (1)       |     |     |
| directional     | forecasting, |            |      | (2) adaptive |          | signal    | ranking | or        | weighting |     |     |
and (3)portfolioconstruction.
| The framework |              | envisions |     | continuous |       | R&D   | as  | part of          | modern |     |     |
| ------------- | ------------ | --------- | --- | ---------- | ----- | ----- | --- | ---------------- | ------ | --- | --- |
| approach      | tosystematic |           |     | investing  | where | alpha |     | decay isexpected |        |     |     |
and assuchconceptuallyembeddedintotheframework.
| We demonstrate                                  |     |            | the | framework |             | by  | building        | an             | intraday |     |     |
| ----------------------------------------------- | --- | ---------- | --- | --------- | ----------- | --- | --------------- | -------------- | -------- | --- | --- |
| momentum                                        |     | portfolio  | of  | equities, | commodities |     |                 | and currencies |          |     |     |
| that shows                                      |     | potential. | It  | exhibits  | defensive   |     | characteristics |                | and      |     |     |
| representsabenchmarkforfutureresearchinintraday |     |            |     |           |             |     |                 |                | space.   |     |     |
Note: this presentation is a highly condensed and simplified version of a research paper with shared title. For details we
encouragethereadertorefer toQuantcraft-IntradayLab: Generalizationof Time SeriesMomentumandReversal.
| Deutsche Bank |     |     |     |     |     |     |     |     |     | DB QIS Research |     |
| ------------- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --------------- | --- |
Source: Deutsche Bank
| Research |     |     |     |     |     |     |     |     |     | blaz.zlicar@db.com | 2   |
| -------- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ------------------ | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
2. Throwing Down the Gauntlet
| High     | complexity, autocorrelations and concept drift |            |         |                   |          |        |          |              |     |     |     |
| -------- | ---------------------------------------------- | ---------- | ------- | ----------------- | -------- | ------ | -------- | ------------ | --- | --- | --- |
| Problem  | statement:                                     |            | without | forminganypriors, |          |        | what     | momentum     |     |     |     |
| and/or   | reversal                                       | patterns   |         | can be            | detected | in     | intraday | cross-asset  |     |     |     |
| space,   | in                                             | a top-down |         | approach,         | if       | we     | wish to  | consider     | all |     |     |
| possible | entry                                          | points,    |         | all possible      | exit     | points | and      | all possible |     |     |     |
| lagged   | price                                          | action     | in      | each individual   |          | market | while    | remaining    |     |     |     |
withinconfinesofa24hrtradingday?
Challenges
▪
| High                 | complexity: |     | multiple    | hypotheses       |                            |     | testing   | problem,  | high |     |     |
| -------------------- | ----------- | --- | ----------- | ---------------- | -------------------------- | --- | --------- | --------- | ---- | --- | --- |
| flexibility/variance |             |     | (FDRhelpsin |                  | absolute,notrelativesense) |     |           |           |      |     |     |
| ▪ Autocorrelation:   |             |     |             | high correlation |                            |     | between   | competing |      |     |     |
| hypotheses           |             | due | to          | the              | multi-frequency            |     | component |           | and  |     |     |
overlapping
| ▪ Concept |        | drift: | patterns | change |              | depending |      | on subsample |     |     |     |
| --------- | ------ | ------ | -------- | ------ | ------------ | --------- | ---- | ------------ | --- | --- | --- |
| period    | (e.g., | from   | momentum |        | to reversal, |           | from | significant  | to  |     |     |
insignificant)
| Optimalhypothesis |     |                               | selection |     |     |     |                      |     |     |     |     |
| ----------------- | --- | ----------------------------- | --------- | --- | --- | --- | -------------------- | --- | --- | --- | --- |
| ▪ In-sample       |     | grid-search/cross-validation? |           |     |     |     | (notatrivialproblem) |     |     |     |     |
Deutsche Bank Source: Deutsche Bank, Refinitiv Tick History Database DB QIS Research
| Research |     |     |     |     |     |     |     |     |     | blaz.zlicar@db.com | 3   |
| -------- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ------------------ | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
3. Adaptive Pattern Tracking
Forecasting, ranking & portfolio construction
| Proposed | approach: | amodular | framework |     |     |     |     |     |
| -------- | --------- | -------- | --------- | --- | --- | --- | --- | --- |
▪ Adaptivity: avoid optimizing in-sample, grid-search; track all hypotheses, rank on
| anongoing | basis |     |     |     |     |     |     |     |
| --------- | ----- | --- | --- | --- | --- | --- | --- | --- |
▪ Averaging: average whenever practically possible to reduce variance and
| subsampleselectionsensitivity/overfitting |     |     |     | (treatasensemblesinstead) |              |                |                    |          |
| ----------------------------------------- | --- | --- | --- | ------------------------- | ------------ | -------------- | ------------------ | -------- |
|                                           |     |     |     |                           | ▪ M1: focus  | on directional | or                 | return   |
|                                           |     |     |     |                           | forecasting; | supervised     |                    | learning |
|                                           |     |     |     |                           | problem;     | returns        | multiple forecasts |          |
(signals/alphas)
|               |     |     |     |                       | ▪ M2: deals          | with problem       | of             | adaptive |
| ------------- | --- | --- | --- | --------------------- | -------------------- | ------------------ | -------------- | -------- |
|               |     |     |     |                       | ranking              | or weighting       | of M1          | outputs; |
|               |     |     |     |                       | selects              | optimal signal     | on rolling     | (or      |
|               |     |     |     |                       | even                 | sequential)        | basis; returns | a        |
|               |     |     |     |                       | singlestrategy       | permarket          |                |          |
|               |     |     |     |                       | ▪ M3: portfolio      | allocation         |                | and risk |
|               |     |     |     |                       | management           | of                 | M2             | outputs  |
|               |     |     |     |                       | (individual          | market             | strategies);   | focus    |
|               |     |     |     |                       | ondiversificationand |                    | riskcontrol    |          |
| Deutsche Bank |     |     |     | Source: Deutsche Bank |                      | DB QIS Research    |                |          |
| Research      |     |     |     |                       |                      | blaz.zlicar@db.com |                | 4        |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
3. Adaptive Pattern Tracking
Data, execution assumptions and other practical aspects
▪ Time-weighted average prices: (A) building blocks 1-min TWAPs from 5 sec snaps separately for bid and ask side; (B) use
thelattertocalculatepre-definedn-minTWAPS(inthis project nsetto 20minutesunlessstatedotherwise)
▪ Data preprocessing and liquidity: separate price sampling for signal calculation (complete preprocessing freedom) and
prices used for pnl calculation (minimum to no preprocessing); custom rolling schedules followed to ensure liquid contract
| modelledatany | time(particularly | important | forgrains, | preciousmetals) |     |     |
| ------------- | ----------------- | --------- | ---------- | --------------- | --- | --- |
▪ Execution embargo: 10-min between the moment the signal is calculated and the instant that a hypothetical trade
commencesexecution;market-specificadjustments madedependingonexactopen/closetimes
▪
Dealingwithasynchrony: canarise(A)acrosstimezones(EQand CMmodelledinlocalexchangetime,FXin Londontime)or
(B) across frequencies (multi-frequency problem); to address this we limit cross-comparisons to weekly frequency/weekends
| (i.e.,nopositions | heldovertheweekends,theyactasareset) |     |                       |     |                    |     |
| ----------------- | ------------------------------------ | --- | --------------------- | --- | ------------------ | --- |
| Deutsche Bank     |                                      |     | Source: Deutsche Bank |     | DB QIS Research    |     |
| Research          |                                      |     |                       |     | blaz.zlicar@db.com | 5   |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
4. Experiments: Module 1
Directional forecasting
| Blockbootstrap | analysis |     |     |     |     |
| -------------- | -------- | --- | --- | --- | --- |
▪ SamplesizeN=12Y,blocksizeS=3Y,bootstrap M=1000times
Metrics
▪
Averagerho:averagecorrelation combined across allsignificantblocks(andforsignificantlag-target combinations)
| ▪ Info.:totalinformation |                  | content/richness                      | ofsampledheatmaps |     |     |
| ------------------------ | ---------------- | ------------------------------------- | ----------------- | --- | --- |
| ▪ Signif.                | (%):satisfactory | significanceasapercentageofallMblocks |                   |     |     |
Equityindices
▪
Predominantly signsofintraday momentum(butnotexclusivelyand notallthetime)
Deutsche Bank Source: Deutsche Bank, Refinitiv Tick History Database DB QIS Research
| Research |     |     |     | blaz.zlicar@db.com | 6   |
| -------- | --- | --- | --- | ------------------ | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
4. Experiments: Module 1
Directional forecasting
Commodities/Energy
|     | ▪ Energy(US):earlyintraday |           |     |           |     | momentum |     |     |     |
| --- | -------------------------- | --------- | --- | --------- | --- | -------- | --- | --- | --- |
|     | ▪ Energy                   | (Europe): |     | afternoon |     | momentum |     |     |     |
(eveningreversal)
FXG10
▪
|     | G10 | EUR: | early | afternoon |     | momentum, |     |     |     |
| --- | --- | ---- | ----- | --------- | --- | --------- | --- | --- | --- |
eveningreversal
|     | ▪ G10 | USD: | predominantly |     |     | pockets | of  |     |     |
| --- | ----- | ---- | ------------- | --- | --- | ------- | --- | --- | --- |
reversal,butnotexclusively
Mainresult
▪
|     | Evidence                |      | of intraday |          | momentum     |             | and    |     |     |
| --- | ----------------------- | ---- | ----------- | -------- | ------------ | ----------- | ------ | --- | --- |
|     | reversal,butalsoconcept |      |             |          |              | drift.      |        |     |     |
|     | ▪ Patterns              |      | can vary    | in       | both         | (A) their   | type   |     |     |
|     | and                     | (B)  | degree      | of       | significance |             | (i.e., |     |     |
|     | change                  |      | from        | momentum |              | to reversal |        |     |     |
|     | (and                    | vice | versa),     | and      | from         | significant | to     |     |     |
insignificant.
|     | ▪ Past        | price | action |                  | seemingly | contains |     |     |     |
| --- | ------------- | ----- | ------ | ---------------- | --------- | -------- | --- | --- | --- |
|     | predictive    |       | power  | of               | future    | returns, | but |     |     |
|     | forhowlongand |       |        | howconsistently? |           |          |     |     |     |
Deutsche Bank Source: Deutsche Bank, Refinitiv Tick History Database DB QIS Research
| Research |     |     |     |     |     |     |     | blaz.zlicar@db.com | 7   |
| -------- | --- | --- | --- | --- | --- | --- | --- | ------------------ | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
4. Experiments: Module 2
| Layer 1 -       |     | adaptive ranking |                |                                      |     |             |        |       |       |     |     |
| --------------- | --- | ---------------- | -------------- | ------------------------------------ | --- | ----------- | ------ | ----- | ----- | --- | --- |
| 1. Find         | the | optimal          |                | lag-target                           |     | combination |        | for   | each  |     |     |
| vantage         |     | point            | by calculating |                                      |     | the quality | metric | q     | where |     |     |
| adenotesabinary |     |                  |                | (i.e.,sign)ofafter-costreturnstream: |     |             |        |       |       |     |     |
| 2. Calculate    |     | q                | for every      | lag-target                           |     | combination |        | using | 4     |     |     |
rollingwindows.**
| 3. Average |     | and | rank, | with | a step | size | of 1 week, | then | re- |     |     |
| ---------- | --- | --- | ----- | ---- | ------ | ---- | ---------- | ---- | --- | --- | --- |
estimate.
| 4. Thislayerresultsinonestreampervantage |                         |           |              |                   |              |                 |           | point.     |       |     |     |
| ---------------------------------------- | ----------------------- | --------- | ------------ | ----------------- | ------------ | --------------- | --------- | ---------- | ----- | --- | --- |
| ** Unlike                                | the                     | second    |              | and third         |              | layer where     | we        | use        | four  |     |     |
| rolling                                  | windows,                | i.e.,     | 3Y,4Y,5Yand  |                   |              | expanding,      | the       | firstlayer |       |     |     |
| utilizes                                 | exponentially           |           | weighted     |                   | calculations |                 | of q.     | We         | add a |     |     |
| learning                                 | speed                   | parameter |              | s                 | in S =       | [0.5, 1,        | 1.5] that | tilts      | the   |     |     |
| middle                                   | two                     | windows   | towards      |                   | (s=0.5)      | or              | away from | (s=1.5)    |       |     |     |
| the fastest                              |                         | window.   | Furthermore, |                   |              | we use          | a signal  | filtering  |       |     |     |
| parameter                                | e                       | in E      | = [0.45,     | 0.35,             | 0.25,        | 0.15]           | that      | ensures    | we    |     |     |
| only reacttosignalsofa                   |                         |           |              | certainmagnitude. |              |                 | This      | means      | the   |     |     |
| algorithm                                | dealswith12different{e, |           |              |                   |              | s}combinations. |           |            |       |     |     |
Deutsche Bank Source: Deutsche Bank, Refinitiv Tick History Database DB QIS Research
| Research |     |     |     |     |     |     |     |     |     | blaz.zlicar@db.com | 8   |
| -------- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ------------------ | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
4. Experiments: Module 2
Layer 1 - adaptive ranking
All17G10&allsignalfilteringparameters combined (speedparameter fixedats=1, i.e.equally-spacedwindows)
▪ Top right-hand corner: spread exhibiting a strong upwards trend and means significantly different (weekly ranking algo
adding predictivevalue)
▪ Topleft-handcorner:spreadtrending downwards(evidenceofoverfitting)
Deutsche Bank Source: Deutsche Bank, Refinitiv Tick History Database DB QIS Research
Research blaz.zlicar@db.com 9

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
4. Experiments: Module 2
| Layer 2 - |         | parameter sensitivity |          |            |     |         |     |     |
| --------- | ------- | --------------------- | -------- | ---------- | --- | ------- | --- | --- |
| 1. Select | dynamic |                       | streams  |            | of  | top k   |     |     |
| vantage   |         | points                | by       | measuring  |     | (a) the |     |     |
| long-term |         | trend                 | of their | after-cost |     | pnls    |     |     |
| using     | the     | MK                    | test     | and        | (b) | their   |     |     |
skewness.
| 2. Select    | only    | streams |      | with           | a      | positive |     |     |
| ------------ | ------- | ------- | ---- | -------------- | ------ | -------- | --- | --- |
| long-term    |         | trend   | and  | apositiveskew. |        |          |     |     |
| 3. Calculate |         | the     | two  | metrics        | using  | 4        |     |     |
| rolling      | windows |         | (3Y, |                | 4Y, 5Y | and      |     |     |
expanding).
| 4. Average |     | and filter, | with |     | a step | size of |     |     |
| ---------- | --- | ----------- | ---- | --- | ------ | ------- | --- | --- |
12weeks,thenre-estimate.
| 5. This      | layer  | results | in     | one   | strategy     | per |     |     |
| ------------ | ------ | ------- | ------ | ----- | ------------ | --- | --- | --- |
| market       | for    | each    | of     | the   | 12 parameter |     |     |     |
| combinations |        | of      | signal | entry | threshold    |     |     |     |
| E =          | [0.45, | 0.35,   |        | 0.25, | 0.15]        | and |     |     |
learningspeedS=[0.5,1,1.5].
Deutsche Bank Source: Deutsche Bank, Refinitiv Tick History Database DB QIS Research
| Research |     |     |     |     |     |     | blaz.zlicar@db.com | 10  |
| -------- | --- | --- | --- | --- | --- | --- | ------------------ | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
4. Experiments: Module 2
| Layer 3 - descriptive features |     |     |     |     |     |
| ------------------------------ | --- | --- | --- | --- | --- |
1. Select the optimal threshold-speed pair {e, s} by ranking the 12 strategies from the second layer dynamically using an
equally-weightedrankof(a)theMKtest'sTau(b)averagedrawdown(vol. adjusted)and (c)Sortino ratio.
2. Average and rank over 4 rolling windows, with a step size of 12 weeks, then re-estimate. Remain activated only as long as
| thetopranked | {e,s}maintains | apositiveMKtest,otherwiserevertto | cash. |     |     |
| ------------ | -------------- | --------------------------------- | ----- | --- | --- |
3. Thislayerresultsinonestream(strategy orindex)permarket.
Deutsche Bank Source: Deutsche Bank, Refinitiv Tick History Database DB QIS Research
| Research |     |     |     | blaz.zlicar@db.com | 11  |
| -------- | --- | --- | --- | ------------------ | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
4. Experiments: Module 3
Portfolio construction and risk management
|     | Double-layeredportfolio |     |                  |     | construction |          |        |            |     |           |        |     |     |
| --- | ----------------------- | --- | ---------------- | --- | ------------ | -------- | ------ | ---------- | --- | --------- | ------ | --- | --- |
|     | Combines                |     | (A) hierarchical |     |              | risk     | parity | (HRP),     |     | (A)       | factor |     |     |
|     | momentum                |     | (FM)             | and | (C)          | constant |        | proportion |     | portfolio |        |     |     |
insurance(CPPI):
|     | 1. Initially, |       | the three | steps | are       | applied |                | independently |     |          | within |     |     |
| --- | ------------- | ----- | --------- | ----- | --------- | ------- | -------------- | ------------- | --- | -------- | ------ | --- | --- |
|     | each          | asset | class     |       | to obtain |         | class-specific |               |     | intraday |        |     |     |
momentumsub-portfolios.
|     | 2. Next,                      | the | three | sub-portfolios |               |             | are combined |          | by     | repeating |        |     |     |
| --- | ----------------------------- | --- | ----- | -------------- | ------------- | ----------- | ------------ | -------- | ------ | --------- | ------ | --- | --- |
|     | the procedure,                |     | while |                | also applying |             | a            | leverage | factor |           | of two |     |     |
|     | toincreasetheoverallportfolio |     |       |                |               | volatility. |              |          |        |           |        |     |     |
Performanceanalysis
|     | ▪ Strongest |     | results   |     | generally |     | in markets |     | such       | as  | North  |     |     |
| --- | ----------- | --- | --------- | --- | --------- | --- | ---------- | --- | ---------- | --- | ------ | --- | --- |
|     | American    |     | equities, |     | WTI and   | a   | couple     | of  | currencies |     | (e.g., |     |     |
EUR/AUD,EUR/JPY).
|     | ▪ Dynamic |     | position |     | scaling   | is  | important      |     | - it | results     | in  |     |     |
| --- | --------- | --- | -------- | --- | --------- | --- | -------------- | --- | ---- | ----------- | --- | --- | --- |
|     | defensive |     | profiles |     | and leads | to  | generalization |     |      | of intraday |     |     |     |
momentum.
|     | ▪ Asset                      | selection |                                 | is         | trickier:   | Sharpe |                     | ratio   | not             | the    | most |     |     |
| --- | ---------------------------- | --------- | ------------------------------- | ---------- | ----------- | ------ | ------------------- | ------- | --------------- | ------ | ---- | --- | --- |
|     | suitable                     |           | for                             | strategies |             | with   | defensive           |         | characteristics |        |      |     |     |
|     | (periods                     |           | ofbleedvs.burstsofperformance). |            |             |        |                     |         |                 |        |      |     |     |
|     | ▪ Overfitting                |           | and                             | sample     | sensitivity |        |                     | reduced | but             | remain | a    |     |     |
|     | challenge–diversificationand |           |                                 |            |             |        | riskcontrolcrucial. |         |                 |        |      |     |     |
Deutsche Bank Source: Deutsche Bank, Refinitiv Tick History Database DB QIS Research
| Research |     |     |     |     |     |     |     |     |     |     |     | blaz.zlicar@db.com | 12  |
| -------- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ------------------ | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
5 Summary
Main takeaways
Intraday CTA space represents a unique challenge: it has notoriously low signal-to-noise ratio and its main advantage is
breadth – but what if the latter is constrained – can we adaptively switch within a high number of autocorrelated hypotheses,
forecasts,signalsoralphas? Moreover,canwesomehowincorporate alpha decayintotheresearchprocess?
▪ Weproposeamodularframeworkthatsplitsresearchtasksinto threedistinctresearchproblems:(1)directionalforecasting
| (2)adaptive | rankingand | (3)portfolioconstruction. |     |     |
| ----------- | ---------- | ------------------------- | --- | --- |
▪ We document statistical evidence of intraday momentum and reversal, but also concept drift: patterns can vary in both (A)
theirtype and (B) degree of significance, i.e., they change from momentum to reversal (and vice versa), andfromsignificant
toinsignificant.
▪ Our experiments demonstrate that an adaptive signal that tracks and ranks an intraday pattern's directional accuracy on
weekly basis manages to outperform a simple median benchmark more often than not – both for the assumptions of
| momentumand | reversal. |     |     |     |
| ----------- | --------- | --- | --- | --- |
▪ The adaptive ranking module, however, converges quickly and overfitting risk should notbe discarded – risk anddrawdown
| control shouldthereforerepresentacrucialpartoftheportfoliomodule. |     |     |     |     |
| ----------------------------------------------------------------- | --- | --- | --- | --- |
▪ Finally, we demonstrate the framework by building an intraday momentum portfolio of 25 assets (comprising equities,
commodities and currencies) with defensive characteristics that shows potential and will serve as a benchmark for future
| researchinintraday | space. |     |                 |     |
| ------------------ | ------ | --- | --------------- | --- |
| Deutsche Bank      |        |     | DB QIS Research |     |
Source: Deutsche Bank
| Research |     |     | blaz.zlicar@db.com | 13  |
| -------- | --- | --- | ------------------ | --- |

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
Appendix 1
Important Disclosures
*Other Information Available upon Request
*Prices are current as of the end of the previous trading session unless otherwise indicated and are sourced from local exchanges
via Reuters, Bloomberg and other vendors . Other information is sourced from Deutsche Bank, subject companies, and other
sources. For disclosures pertaining to recommendations or estimates made on securities other than the primary subject of this
research, please see the most recently published company report or visit our global disclosure look-up page on our website at
https://research.db.com/Research/Disclosures/EquityResearchDisclosures. Aside from within this report, important risk and conflict
disclosures can also be found at https://research.db.com/Research/Disclosures/Disclaimer. Investors are strongly encouraged to
reviewthisinformationbeforeinvesting.
AnalystCertification
The views expressed in this report accurately reflect the personal views of the undersigned lead analyst(s). In addition, the undersigned
lead analyst(s) has not and will not receive any compensation for providing a specific recommendation or view in this report. Blaz
Zlicar
Deutsche Bank DB QIS Research
Research blaz.zlicar@db.com 14

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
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
Deutsche Bank DB QIS Research
Research blaz.zlicar@db.com 15

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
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
India:PreparedbyDeutscheEquitiesIndiaPrivateLimited(DEIPL)havingCIN:U65990MH2002PTC137431andregisteredofficeat14thFloor,TheCapital,C-70,GBlock,BandraKurlaComplex,Mumbai(India)400051.
Tel:+912271804444.ItisregisteredbytheSecuritiesandExchangeBoardofIndia(SEBI)asaStockbrokerbearingregistrationno.:INZ000252437;MerchantBankerbearingSEBIRegistrationno.:INM000010833
andResearchAnalystbearingSEBIRegistrationno.:INH000001741.DEIPL’sCompliance/GrievanceofficerisMs.RashmiPoddar(Tel:+912271804929,emailID:complaints.deipl@db.com).Registrationgrantedby
SEBI and certification from NISM in no way guarantee performance of DEIPL or provide any assurance of returns to investors. Investment in securities market are subject to market risks. Read all the related
documentscarefullybeforeinvesting.DEIPLmayhavereceivedadministrativewarningsfromtheSEBIforbreachesofIndianregulations.DeutscheBankand/oritsaffiliate(s)mayhavedebtholdingsorpositionsinthe
subjectcompany.Withregardtoinformationonassociates,pleaserefertothe“Shareholdings”sectionintheAnnualReportat:https://www.db.com/ir/en/annual-reports.htm.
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
Deutsche Bank DB QIS Research
Research blaz.zlicar@db.com 16

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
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
Deutsche Bank DB QIS Research
Research blaz.zlicar@db.com 17