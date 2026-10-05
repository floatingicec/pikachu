Deutsche Bank
Research
Europe Quantitative Strategy Date
Global 2 8 September 2023
Quantcraft
Finding Alpha in the Noise: A Fresh Take
on Cross-Sectional Mean Reversion
Gianpaolo Tomasi, Ph.D.
This is the forty-eighth edition of our Quantcraft series. This periodical outlines new
Quantitative Strategist
trading and analytical models across different asset classes.
+44-20-754-53460
In March 2021 we published a report introducing our cross-sectional mean Research Team
reversion factor and, since then, we have been tracking its performance out-of- Vrate Anand
sample, with index levels available daily on Bloomberg (ticker: DBRPGERU). Clayton Gillespie
Caio Natividade
In this new report we expand on our previous work, by describing tweaks both at
Gianpaolo Tomasi
the signal level and portfolio construction level which improve the performance of
Ganchi Zhang
the reversion alpha and increase its capacity by reducing its turnover.
Blaz Zlicar
In particular:
n We show how using daily returns more efficiently improves performance
even when trading weekly.
n We demonstrate how earnings dates can boost predictive power by
avoiding trading against the post-earnings drift.
n We introduce a new approach to improve the signal by using trading
volume.
n We show how news sentiment can be effectively combined with reversion.
n We propose a turnover control approach that can enhance capacity.
We have also rigorously backtested these ideas out-of-sample across universes not
used for the R&D, with robust results.
On top of its standalone performance, in line with Blitz et al (2023), we see mean
reversion as the most important of various short-term alphas, which are able to
provide return streams uncorrelated with the traditional risk factors: this makes
them a potentially valuable tool to increase the diversification of existing portfolios.
We invite the reader to follow the out-sample performance of this new version, net
of costs, which is available daily on Bloomberg (ticker: DBQSREVN, information-
only).
Deutsche Bank AG
IMPORTANT RESEARCH DISCLOSURES AND ANALYST CERTIFICATIONS LOCATED IN APPENDIX 1. Note to U.S. investors:
US regulators have not approved most foreign listed stock index futures and options for US investors. Eligible investors may
be able to get exposure through over-the-counter products. Deutsche Bank does and seeks to do business with companies
covered in its research reports. Thus, investors should be aware that the firm may have a conflict of interest that could affect
the objectivity of this report. Investors should consider this report as only a single factor in making their investment decision.
MCI (P) 097/10/2022.
TMG
60:73:02
3202/90/82
:no
detubirtsiD
Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
7T2se3r0Ot6kwoPa

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
Introduction
Mean reversion is the tendency of assets which outperformed in the recent past to
underperform in the near future and vice versa. Many studies have documented
mean reversion in several asset classes (e.g. Jegadeesh, 1990, Jegadeesh and
Titman, 1993) and the profitability of this class of strategies in gross space is widely
accepted. 1
We introduced our PCA-based reversion model in a previous report (Tomasi, 2021)
where we showed that it is possible to trade reversion profitably after including
realistic assumptions on costs.
In this paper we expand our previous work, by describing tweaks both at the signal
and portfolio construction level which substantially improve the performance of the
reversion factor and increase its capacity by reducing its turnover.
This report is organized as follows.
n Section 2 reviews the construction of the original signal and summarizes
backtest, execution and cost assumptions.
n Section 3 shows how using daily returns more efficiently improves
performance even when trading weekly.
n Section 4 demonstrates how earnings dates can boost predictive power by
avoiding trading against the post-earnings drift.
n Section 5 introduces a new approach to improve the signal using the
information contained in trading volume.
n Section 6 presents out-of-sample results on universes not used for the
R&D.
n Section 7 combines a news-based alpha with reversion.
n Section 8 summarizes the key results of the signal level presented in the
previous sections.
n Section 9 looks under the hood of the signal, by analyzing the performance
of long and short legs separately and the exposures of the signal through
the Axioma risk model.
n Section 10 described our turnover control approach; in Section 11 we look
at market impact and capacity.
n Section 12 summarizes the report's key findings.
1 We focus here on reversion traded cross-sectionally and create long-short portfolios that are
approximately market-neutral. For examples of directional reversion and short-term momentum see
Natividade et al. (2019) and Zlicar (2020).
Page 2 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
2. Setting the scene
Summary of our previous work
The benchmark implementation of cross-sectional mean reversion in equities is
based on the computation of the the average return of each stock in a relatively
short lookback window (e.g. 5 days). The simplest approach is to take the average,
but using an exponentially weighted moving average (EWMA) is preferable as it
gives more weight to recent data. Several studies (e.g. Quo et al. 2015) have shown
that using sector-adjusted returns provides better results than using raw returns
when computing the signal.
Inspired by the work of Avellaneda and Lee (2010), in Tomasi (2021) we introduced
principal component analysis (PCA) to model mean reversion. This is an extension
of the sector-based neutralisation, as the systematic drivers of stock returns are
automatically computed from the data and the number of PCs to be removed can
be chosen by the user, as opposed to being fixed a-priori like in the sector-based
approach.
The step-by-step guide to the signal construction is given in Figure 1.
Figure 1: Step-by-step guide to signal construction
Source : Deutsche Bank, Factset
In our previous paper, we used the Ornstein–Uhlenbeck model to compute the
signal from the idiosyncratic residuals. Following additional R&D, we opted for the
use of an EWMA which is simpler to implement, less sensitive to outliers and
provides better out-of-sample results.
Deutsche Bank AG Page 3

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
Parameters
We always used 5 year lookback window for the PCA and half a year for the linear
regression used to compute the idiosyncratic returns. The 'optimal' number n of
PCs to remove depends on the size of the universe: the bigger and the more
heterogenous the universe, the higher the value of n. The half-life of the EWMA
dictates the reactivity and turnover of the signal.
In our previous paper we showed how results are robust with respect to these
parameters. In this report we kept these 4 parameters fixed to the values employed
in our previous work, as shown in Figure 2.
Figure 2: Summary of universes and cost assumptions
Source : Deutsche Bank, Factset
Universes
Our benchmark universe is MSCI World Developed Markets. We remove from it the
bottom 20% of names in terms of ADV, which results in a liquid universe with an
average number of ~1200 stocks at any point in time. 2Within the MSCI World
universe we consider two separate sub-universes, one comprised by the North
American and European stocks and one comprised by the Asian stocks. We give a
count-based 80% weight to the North American and European universe and 20%
weight to the APAC universe when computing the final portfolio.
Execution
For the North-America-Europe portfolio we assume a T+1 execution: we compute
the signal after the close of day T and trade it at the close of day T+1. For the APAC
portfolio we use an even more conservative assumption of T+2 execution.3
Cost assumptions
2 Additional filters are applied: for instance we only retain the primary listing of each security.
3 As this is what is currently achievable by our trading desk. These execution assumptions are
conservative; most market players would be able to trade VWAP on day T+1, thus reducing the latency
between signal generation and execution.
Page 4 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
We assume 2 basis points (bps) of commissions and no market impact (as we trade
at the close auction, there is no need to model the bid-ask spread).
We also use 25 bps annualized for borrow costs, country-specific dividend
withholding taxes, which we pay for positions held on the long side on the ex-
dividend day and a management fee of 20 bps annualized.
Portfolio construction
We kept the portfolio construction intentionally simple. After the signal is
computed, we standardize it cross-sectionally4, and then trade the top and bottom
20% on a signal-weighted basis.5 More details on portfolio construction, including
turnover control, are given in Section 10.
Our portfolios are always cash-neutral (i.e., the long positions are always equal to
the short position in dollar size) which means that, given the lack of systematic beta
exposure of the reversion factor6, they also are approximately ex-ante market
neutral.
By default we assume a leverage of 2x. Therefore, to compute the returns without
leverage one needs to divide the reported CAGR% by 27.
4 Zero-mean, and unit L1 norm (sum of absolute values equal to 1)
5 We also apply caps of 20bps and floors of 2% on each individual position in order not give too much
weight to any individual stock.
6 As opposed for instance, to the Quality and Low Beta factors which tend to be short stocks with a higher
beta and volatility.
7 SR is essentially unaffected by leverage, although the SR corresponding to a 2x leverage is slightly lower
than the SR of the unlevered portfolios, as the CAGR%, which is based on the geometric mean, is slightly
lower than 2 times the unlevered CAGR%.
Deutsche Bank AG Page 5

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
3. Trading frequency and
information decay
We start our analysis by looking at the full sample performance of our existing When n=4, for instance, the first sub-
reversion strategy as a function of the trading frequency (Figure 3, left), where n=1 portfolio trades on days 1,5,9,... ,the
second one on days 2,6,10,,.... and so on.
indicates daily rebalance. When n>1 we can imagine having n different sub-
The total PnL is then computed as the sum
portfolio managers each trading a fraction {1/n} of the total capital, using the same
of the PnL generated by the hypothetical
type of signal and parameters, thus generating highly correlated PnL streams. sub-portfolio managers.
As Figure 3 shows, the net performance of the signal peaks when n=2-3 (rebalance
every 2 or 3 trading days8) and then monotonically decreases. As expected, for this
type of signal we need to rebalance quite frequently but even at the monthly
rebalance (n=22) the signal is still able to produce a positive net SR of around 0.6.
Net performance, however, is not the only criterion to consider. The right panel of
Figure 3 shows the mean daily turnover as a function of the rebalance frequency.
The turnover decreases monotonically, reaching a plateau of about 7% daily with
monthly rebalance (n=22 trading days).
Figure 3: Net SR (left) and daily turnover (right) as a function of the rebalance frequency expressed in trading days
Source : Deutsche Bank, Factset
Why is the turnover reduction occurring? When n>1, the capital traded by each
individual sub-portfolio manager decreases by a factor of n by construction. Given
8 For each portfolio a 'valid' trading day is a day such that all the exchanges of that portfolio are open so
that we can execute at the close. For the North-America-Europe universe for instance, we require all
exchanges of the US, Canada and all European countries in the MSCI World Developed Markets to be
open. The signal traded on day T is computed on day (T-1), regardless of whether all markets were open
on day (T-1) (for instance Xetra may be close on day (T-1) but we can still compute the signal, using in
this example the close of day (T-2) as the latest data point). Note that with this approach when we
compute the signal we always use the most recently available close price.
Page 6 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
that each of the sub-portfolio manager trades every n days, their individual turnover If for instance we manage 100mil USD of
capital with a signal having a 35% daily
is higher than for the daily rebalance but the turnover does not increase linearly, so
turnover, we trade 35mil USD daily. The
the portfolio as a whole trades less.The choice of the 'optimal' frequency is
sub-portfolio managers trading every 4
therefore based on the tug-of-war between performance (which would require a days have, on the other hand, a ~60%
more frequent rebalance) and capacity (which would require a less frequent turnover whenever they trade every 4
rebalance) and different portfolio managers will have in general different trading days , so the overall portfolio
turnover is 25mil x 0.6= 15mil USD, less
preferences.
than half than in the daily rebalance.
Unless otherwise stated, all the analysis and results presented in the paper
correspond to portfolios rebalanced every 4 trading days. Given that not all business
days are valid trading days this corresponds roughly to a weekly rebalance. With
a liberal use of terminology, we will speak of 'weekly' rebalance to indicate this 4-
trading days rebalance. The weekly rebalance offers a reasonable compromise
between performance and capacity. Note however, that all the ideas which will be
described in the next sections are general and do not depend on the choice of the
rebalance frequency.
Modelling the time-decay of information
For any fixed rebalance frequency (weekly, in our case), we are now faced with two
options, according to the steps outlined in Summary of our previous work . We can
either:
1. First compute weekly returns, then do the PCA and finally apply the EWMA
on the idiosyncratic weekly returns, or
2. Compute the PCA on daily returns and then apply the EWMA on the
idiosyncratic daily returns with the same half-life used previously (e.g., 3
weeks, which roughly corresponds to ~15 trading days)
In our previous report we used approach 1. This is however suboptimal as, for
instance, days (T-1) , (T-2), (T-3) and (T-4) are given the same importance in approach
1, which shouldn't be the case. In the second approach, thanks to the application
of the EWMA on idiosyncratic daily returns, day (T-2) is given less importance than
day (T-1) (and more importance than day (T-3)) when computing the signal.
Properly modelling the time-decay of information is crucial, especially in the liquid
universes considered here and especially in recent times, as markets have become
increasingly efficient at incorporating new information quickly into prices.
Results
Figure 4 shows the PnL obtained using the new proposed approach (blue),
compared with the existing one (black). The improvement of SR is marginal (1.04
versus 0.99) whereas the increase of returns is more substantial (7.1% versus
5.5%). That means that the new approach results in an increased volatility. As the
half-life of the new version has been appropriately adjusted, the turnover of both
versions is very similar.
Figure 5 displays the difference between daily returns (new-existing) on the y-axis,
binned into 10 groups as a function of the daily returns of the existing approach
(x-axis) with bin number 10 representing the 10% of days with the highest returns.
We can see that the new approach has an effect similar to leverage. Whenever the
existing approach is profitable, the new one is even better with an average
improvement of 6bps in the best 10% of days; whenever the original reversion
suffers, the new methods underperform even more, with an an average additional
Deutsche Bank AG Page 7

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
underperformance of 3 bps. That can be easily explained in light of the fact that the
new approach captures the reversion premia in a purer form.
Overall, the new approach is preferable from a theoretical perspective, in addition
to providing slightly better results, and will be used for the rest of the report.
Figure 4: Net performance of the existing (black) and new
(blue) approaches
Source : Deutsche Bank, Factset
Figure 5: Daily returns (new approach - existing) (y-axis,
bps) binned into 10 groups as a function of the daily returns
of the existing approach (x-axis)
Source : Deutsche Bank, Factset
Page 8 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
4. Incorporating earnings
announcement dates
Among the scheduled corporate events, earnings announcements are the most
important ones. As shown in one of our reports (Tomasi, 2021) in the earnings
announcement window (EAW)9 stocks have a volatility that is on average ~3x
higher than the volatility on non-announcement dates.
Earning announcements have been studied extensively in the academic literature,
and the post-earning announcement drift (PEAD) has received special attention.
The PEAD refers to the fact that, on average, if a stock has outperformed
(underperformed) the market during the EAW, it will tend to outperform
(underperform) in the weeks following the announcements. In other words, the
PEAD is a short-term momentum fueled by the earnings surprise.
This poses a challenge for the reversion strategy. Say a stock has earned a 5% return
over the market during the EAW. Our model will see this and want to short it,
expecting a reversal whereas the PEAD suggests it may keep rising in the near-term.
Although we don't try and model the PEAD to maintain the purity of the reversion
signal, we don't want to actively trade against it.
Our solution is to neutralize the earnings day returns. We pretend the stock simply
matched the market on earnings day: to achieve this, in the EAW we set the stocks'
returns to the 'most neutral' value, the market return on days T and T+110 . In this
way we avoid betting against the PEAD while at the same time maintain the purity
of the reversion signal.
An hypothetical example of data preprocessing for a stock announcing before the
open of day T is given in Figure 6. The signal is then computed in the same way, with
the PCA followed by the EWMA.
Figure 6: Example of data preprocessing for a stock announcing before the open of day T
Source : Deutsche Bank, Factset
9 We define earning announcement window as the 2-day window (T-1/T+1) covering the earning
announcement day T. We need 2 days as we don't know whether a company will announce before or
after the close. In the academic literature a 3-day window is typically used.
10 Setting the returns to 0 is inappropriate as that may imply outperformance or underperformance over
the market, if on those days the market moved substantially. The 'market' return is defined as the
average of the stocks' return in the universe on that day. We also considered a version in which the
stocks' returns are replaced by beta times the market return during the EAW; results obtained with this
approach were essentially identical to the ones presented in the report.
Deutsche Bank AG Page 9

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
Figure 7 shows the impact of this simple tweak. The plot on the left shows the net
PnL obtained using the 'earnings tweak' (blue) and without (black). The
improvement in terms of net returns (+1.4%) and SR (~20%) is remarkable, whereas
at the same time the level of volatility of the two strategies is identical (6.7%,
remember that we always assume 2x leverage).
The right panel of Figure 7 shows the cumulative difference between the returns of
the 2 strategies (with ad without earnings tweak) in order to assess whether the
improvement is concentrated in a specific time period. We can see a stable
improvement, particularly strong in the recent history, which indicates that the
results are robust though time.
Figure 7:Left: Net performance of the approach with earnings tweak (blue) and without (black).
Right: Cumulative difference of returns between the two approaches.
Source : Deutsche Bank, Factset
11
11
Page 10 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
5. What about trading
volume?
Exploiting information contained in trading volume, in addition to prices, is the Holy
Grail of technical analysis.
In theory there is a nice story behind it. As explained in Isichenko (2021) one can
argue that returns occurring without a significant change in volume likely indicate
a temporary deviation which is expected to revert to the mean. On the other hand,
a price move accompanied by an abnormal trading activity suggests there was
likely a company news behind the price change, which could persist or even further
increase as the market digests the news12. However, this is much easier said than
done, as jointly modelling volume and returns is complex, given the highly non-
linear and noisy relationship between these variables13. Nonetheless, we came up
with an intuitive model which helped to improve the performance of the signal.
The volume-based correction
The volume-based correction is summarized in Figure 8.
Figure 8: Trading volume modelling algorithm
Source : Deutsche Bank, Factset
12 Although we wouldn't go as far as to propose a short-term momentum; we simply claim that, when the
recent volume is high, relative to the stocks' average volume, the reversion signal has a lower predictive
power.
13 For instance, underweighting stocks which experienced a high recent trading volume, relative to their
history, did not produce any meaningful improvement to the signal.
Deutsche Bank AG Page 11

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
We first rank the daily USD trading volume cross-sectionally14. Then, for each This is they key idea of the algorithm. If the
biggest price moves that a stock has
stock, we compute the rolling correlation between the absolute value of the PCA-
experienced recently (i.e. the PCA-based
based residual returns and the ranked volume using a short lookback window (e.g.
residual returns) co-occurred with a higher-
10 or 20 days). The key idea is that, if the biggest price moves that a stock has than-average trading volume, we are not
experienced recently co-occurred with a higher-than-average trading activity, we are sure that stock will revert. In that case we
not sure if that stock will revert, given that something else may be going on in the decrease the strength of the signal, by
shrinking it towards 0.
market15. Therefore we use the cross-sectionally ranked correlation for stock i on
day t just computed (ranked correlation ) to compute a 'correction' factor.
i,t
The correction (i,t) applied to stock i on day t expressed as a function of the ranked
correlation(i,t) is shown in Figure 9. Finally, we decrease the strength of the
reversion signal when this correlation is high.
The volume-corrected signal (i,t) is then standardized again and then traded as
usual, by taking position in the top/bottom 20% on a signal-weighted basis.
Figure 9: Volume-based correction applied the signal (y-
axis) as a function of the {absolute residuals, volume}
rolling correlation, ranked cross-sectionally between 0 and
1
Source : Deutsche Bank, Factset
14 We could also use USD volume (without ranking) but ranking allows us to get rid of spurious non stock-
specific volume increases that affect the entire universe, for instance option expiry days.
15 On average, the correlation between absolute value of residual returns and contemporaneous volume
is positive, around ~30%. This is expected as the biggest price moves tend to occur when the volume
is high, as it is of course trading activity that causes prices to move. Our model penalizes the signal when
this correlation is abnormally high (i.e., above average)
Page 12 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
Results
The results of the volume-based correction outlined in the previous paragraph are
shown in Figure 10. The figure displays net SR (left), CAGR% (middle) and volatility
% (left) of the benchmark (blue) and of the two volume-corrected signals, using 10
and 20 days as lookback window when computing the rolling correlation between
the residual returns and the ranked volume (black and grey, respectively).
'Benchmark' here refers to the signal where we apply the tweaks described in the
previous sections (PCA on daily returns and earnings tweak16).
We can see a decent improvement (+15% ) of the net SR with both lookback
windows, which is the result of the reduced volatility. That is expected. The volume-
based approach allows us to avoid stocks that we identify as risky due to their recent
volume profile. This results in a 'safer' version of the signal with similar returns but
lower volatility and lower drawdowns (e.g., the maximum drawdown is reduced by
3% in the volume-corrected versions).
Figure 10: Net SR (left), CAGR% (middle) and volatility% (left) of the benchmark (blue) and of the two volume-corrected
signals, using 10 and 20 days as lookback window (black and grey, respectively)
Source :Deutsche Bank, Factset
16 More in general, at any point of the paper, 'benchmark' is the 'best' signal which incorporates all the
improvement described in the report until that point.
Deutsche Bank AG Page 13

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
6. Out-of-sample results
At this point, some readers may be concerned about over-fitting and lack of out-of-
sample analysis. We first point out that two of the ideas discussed so far in the paper
(the use of daily PC and the earnings tweak) are parameter-free17and therefore less
prone to over-fitting18. The volume-correction has only one free parameter, the
lookback window, and we showed how results are robust with respect to this
parameter. That said, to address a potential criticism of "survivorship bias of ideas"
19, we carried out additional analysis on 3 liquid universes not used for the R&D of
this report. These 3 universes of stocks, US, DM Europe and Japan, were obtained
from the S&P BMI index after applying a series of filters20 (Tomasi, 2021). For the
benchmark reversion signal we used the hyperparameters of the MSCI US-Europe
universe21and then applied the tweaks described in the paper, sequentially: for
instance the volume-based correction was applied on top of the daily PCA and
earnings tweak.
Figure 11 displays the net SR of the various approaches. It is reassuring to see a
monotonic improvement in all areas whenever a new approach was used on top of
the existing ones22. Results on these 'spatially' out-of-sample data confirm the
effectiveness of the approaches which we developed, with improvements ranging
from 25% (Japan) to more than 60% (US).
Figure 11: Net SR of the approaches described in the
report, applied sequentially one after the other, on 3 'out-of-
sample ' universes not used for the R&D development
Source : Deutsche Bank, Factset
17 I.e., we did not use any lookback window, half-life or any of he other parameters typically used.
18 According to the most standard definition of over-fitting:. test many configurations of the parameters
and report only the best ones. If there are no parameters then this type of over-fitting can't happen.
19 The tendency of testing many approaches and reporting only the successful ones.
20 Including filtering at 1billion USD market cap, as of today and 3million USD ADV, as of today.
21 We only changed the number of PCs because that depends on the size of the portfolio. For instance a
higher number of PCs was used in the US BMI universe, as it is comprised by ~2200 stocks at any point
in time.
22 With the only exception of Europe and daily PC, with SR decreasing from 0.83 to 0.80)
Page 14 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
7. Reversion and news flow
We already looked into news-based sentiment in previous reports, from an alpha
perspective (Tomasi,2022) and risk perspective (Zhang,2022); more recently, our
team explored the generative-AI capabilities of Large Language Models
(Zhang,2023). One of the conclusions of our previous work was that sentiment-
based alphas are a natural candidate to be traded with reversion, due to similar
turnover and alpha decay characteristics23.
Methodology
We used the data provided by one of the leading vendors in this space, Ravenpack
(RP). For each news, RP provides the Event Sentiment Score (ESS), a number
ranging from -1 to 1, estimating the ‘sentiment’ of the news. Following the
approach recommended by RP we employed a value of 90 for ‘Event Similarity
Days’ in order to remove stale news already reported by other sources and a value
of 90 for ‘Relevance’ to exclude irrelevant news, not directly related to a specific
company.
The sentiment-based signal for stock i on day t24 was computed as EWMA of the
sentiment scores of the previous days (Eq.3). To reduce the number of free
parameters we used the same half-lives used for the reversion signal, which has the
additional side benefit of leaving the turnover of the combined (news+ reversion)
signal unchanged25. The standardised news signal 26 was then linearly combined
with the reversion signal as shown in Equation 4. For the weight w, we tested values
of [0.1,0.2,.0.3, 0.4].
Results
Figure 12 displays the net SR of the composite signal as a function of the weight
23 On the other hand, it is not so straightforward to combine news-flow with low turnover factors, such
as Low Beta, Value and Quality.
24 The sentiment signal for stock i on day t was computed as sum of the sentiment scores of the news
received between 8am of day t and 8am of day (t+1), London time. That is justified by the fact that we
currently receive the pricing data of day t at 8 am of day(t+1). This means for instance that the latency
is 12/13hours for the US (from 8am to the close of the NYSE and Nasdaq , which is 8pm or 9pm, London
time) and almost 24 hours in Asia.
25 In addition to removing one degree of freedom and preserving the turnover, using the same time-decay
for news and reversion can be justified with the claim that is the 'optimal' information-decay rate for a
given universe. That said, we tested both faster and slower half-lives for news and found that results
were quite robust with respect to this parameter, with shorter half-lives giving rise to slightly better
Deutsche Bank AG Page 15

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
given to the news signal (x-axis) for the North-America-Europe (left) and APAC
universes (right) in 4 non-overlapping time-periods. The results show a consistent
improvement in the North America-Europe universe in all sub-periods tested, with
peak reached at 20% and increases in the order of 15%.
Results in APAC are less convincing as no improvement can be seen. This can be
explained in light of the fact that the news data are coming from English sources
only and are therefore less informative for Asian stocks and that in APAC we execute
with a further delay, which reduces the predictive power of the sentiment signal.
For consistency, we will use a 20% weight for both universes in the rest of this report
Figure 12:Net SR of the composite signal as a function of the weight given to the news signal (x-axis) for the North
America-Europe universe (left) and APAC universe (right) in 4 non-overlapping time-periods
Source : Deutsche Bank, Factset
results in gross space but similar in net space, due to the increased turnover.
26 Zero-mean, and unit L1 norm as usual.
Page 16 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
8. Summary of signal-level
results
It is worth at this point summarizing the key results presented in the paper.
Figure 13 shows the net SR (left) and index levels (right, normalized for display
purposes so that all wealth curves have a 6% annualized volatility) of the various
approaches described in the paper, where 'existing' denotes the method developed
in our previous report which we used as starting point. We reiterate that the various
models were applied sequentially, one after the other: for instance the sentiment-
based signal was applied on top of all the other tweaks (daily PCA, earnings and
volume).
The overall improvement of SR between the initial and final version is more than
50%, with an even higher increase of returns.
Figure 13:Net SR (left) and index levels (right, normalized so that all wealth curves have a 6% annualized volatility, for
display purposes) of the various approaches described in the paper. 'Existing' denotes the method which we used as
starting point. All the various models were applied sequentially, one after the other
Source : Deutsche Bank, Factset
Deutsche Bank AG Page 17

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
9. Under the hood of the
signal
So far we have mainly focussed on performance. In this paragraph we try and
understand what the signal does under the hood and intuitively grasp its salient
features.
Note that for the analysis presented in this paragraph we used the version without
news flow as we wanted to test the 'purest' form of reversion.
Long and short legs
A first reasonable question is whether the performance of the strategy is mainly
driven by the long leg outperforming or by the short one underperforming, or if it
comes from both the legs.
To this aim, we backtested both legs separately. The sign of the shorts was flipped:
in other words, we performed two long-only backtests with no leverage and no
costs and compared them with the market, defined as the average return of the
stocks in our investable universe27. The results are displayed in the left panel of
Figure 15, which shows how the performance comes from both the long leg
outperforming and the short leg underperforming. The right panel of Figure 14
shows the returns of each leg minus the market return for each year separately. We
can see how both legs behave in the expected way (the long one outperforming the
market and the short one underperforming) for each year, with only one exception
(long leg in 2013). Overall, the long leg outperforms the market by 5.1% whereas the
short leg underperforms by 6.8% on average.
Figure 14:Left: Backtest of long and short legs separately, together with the market (without cost and with leverage equal
to 1). Right: Returns of each leg minus the market return on the same year for each year separately.
Source : Deutsche Bank, Factset
Axioma exposures
Assessing the exposures of our strategy is another important issue. Does the alpha
derive its performance from being systematically long or short any specific factor
27 A filtered version of MSCI World, as mentioned earlier.
Page 18 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
and/or sector or is it, on average, neutral?
Figure 15 displays the ratio between specific risk (or idiosyncratic) and total risk,
computed from the Axioma Medium-Horizon Risk Model. As expected, most of the
risk of the strategy is specific, with a mean ratio of 82%, relatively stable through
time, with the only exception of the drop experienced at the beginning of the Covid
pandemic28.
Figure 15: Specific risk divided by total risk computed from the Axioma risk
model
Source : Deutsche Bank, Factset, Axioma
We then computed on each day the exposure of the portfolio to each of the Axioma
risk factors. The exposure to risk factor i on day t was computed as the dot product
between the strategy portfolio weights and the betas of the individual stocks to risk
factor i, provided by Axioma. Portfolio weights and stocks' betas were normalized
in such a way that their dot product was constrained between -1 and 1, so that
exposure on any given day is between -100% and 100% 29.
Figure 16 displays the 5 risk factors with the highest and lowest mean exposures.
Results are quite compelling as the highest and lowest mean exposures are
extremely low, at around 1% in absolute value (remember that they could be as high
as 100% or as low as -100%).
However, although the alpha is not systematically long or short any specific factor,
sector, region or currency, its exposure to a certain risk factor, at at a specific time,
can be non negligible. Consider for instance Figure 17, which shows the time-series
of exposure to the Axioma Value factor. Although on average very low (-1%), the
exposure can reach 15% in absolute value. This happens after a period of prolonged
outperformance or underperfomance of the Value factor as reversion, due to its
28 The relative contribution of the systematic risk increased dramatically during Covid, due to the 'herding'
effect; this happens when stocks that are normally uncorrelated tend to co-move together in time of
heightened market volatility, thus increasing the systematic exposure of the strategy..
29 We excluded the 'Medium Term Momentum' factor from the analysis as this has certain overlap with
Reversion and we wanted to avoid tautologies such as 'Deutsche Bank reversion was up because
Axioma Reversion was up'.
Deutsche Bank AG Page 19

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
contrarian nature, tends to exhibit a positive exposure following a period of
prolonged underperfomance of the factor and negative exposure after a period of
prolonged outperformance.
Figure 16: Axioma risk factors with the highest and lowest exposures
Source : Deutsche Bank, Factset, Axioma
Figure 17: Exposure to the Value factor through time
Source : Deutsche Bank, Factset, Axioma
Page 20 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
10. Turnover control
The signal developed so far, with its ~19% one-way daily turnover, may be suitable
for some market players (e.g., hedge funds) but it may not be the perfect match for
others, when capacity is taken into account.
Initial remarks about turnover control
When addressing turnover control, the hope is that the small loss of performance
in gross space will be more than compensated by the reduction of transaction
costs, so that the overall net performance is improved. But there's more to it.
Consider for instance signal A which has a gross CAGR% of 10% and annualized
costs of 2% and its turnover-controlled version B, which has a gross CAGR% of 9%
and 1% of costs, so that the net return is 8% for both strategies. B is, however,
preferable to a because:
n It has a higher capacity. If for instance B has a turnover lower than A by 25%,
its size can be 33%, all else being equal30.
n Whereas future gross returns are uncertain, costs are certain31. So, at the
same level of expected net returns, a rational investor32will prefer a strategy
with lower costs.
n In certain countries, for specific market players (e.g., pension funds) the
local regulator does not allow investing in strategies whose cost/volatility
ratio (or similarly cost/gross returns) is higher than a certain threshold. So
strategy A could not even be an option in some circumstances.
Problem set-up
As shown below, when doing turnover control, we need to include in the
optimization both existing positions and target positions, which in our case is the
set of stocks belonging to the top and bottom 20% of the signal(t). The optimizer will
then compute the final holdings (i.e., portfolio(t)) based on portfolio(t-1), signal(t)
and constraints. Therefore, as portfolio(t) depends on portfolio(t-1), which depends
on portfolio(t-2), etc., turnover control introduces 'path dependency' as the
positions that we hold today depend also on the decisions made when creating the
previous portfolios and not only on the most recent set of information (i.e., signal(t)).
30 If we reduce the turnover by x, capacity is increased by [1/(1-x)-1]. For instance a 50% decrease in
turnover (x =0.5) results in a 100% increase - we can double the invested capital. To understand this,
consider for instance a 500million portfolio with a 10% daily turnover which therefore trades 50million
USD daily; if the turnover is reduced from 10% to 8% (i.e, .a 20% reduction) we can increase the size of
the book by 25% (from 500 to 625 million) because 0.08 x 625= 50million USD, so that we end up trading
the same volume but with a higher portfolio size.
31 Quoting a former colleague: ' Nothing is certain in life but death, tax and…... transaction costs'.
32 Which is this context means an investor with a non-zero risk aversion.
Deutsche Bank AG Page 21

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
There are two main approaches to turnover control33. In addition to existing
constraints, which remain unchanged, one can either:
1. minimize the tracking error with respect to the desired portfolio while
adding a turnover constraint in the optimization, or
2. minimize the turnover subject to a constraint on the maximum allowed
tracking error.
These two approaches differ in terms of what is used in the cost function and what
is used as constraint (turnover or tracking error). An exploratory analysis indicated
that they tend to provide similar results as in both cases the user needs to specify
a parameter controlling the allowed departure from the target portfolio, either in the
form of tracking error or through the turnover constraint. We used approach 1 and
considered the following optimization problem:
where w indicates the weights (the unknown of the problem) and therefore w
i
indicates the unknown weight of stock i, Ω is the covariance matrix of stocks'
33 Although there are of course more. One could for instance maximize the net expected returns, where
the gross estimate comes from the signal and the cost is related to turnover.
Page 22 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
returns and target is the vector of target weights (i.e., what we would like to trade
if we did not have any turnover constraint, we will define it more precisely below).
Constraints a), b) and c1) have already been employed in the paper so far; a)
expresses the cash-neutrality condition, b) the fact that leverage is 2 (sum longs=
sum shorts =1) and c1) the fact that the final position, whose sign is known a-priori
as it is equal to the sign of the signal, are within lower and upper bounds.
Constraint e) is the turnover control and the parameter k defines the turnover
budget. Constraint d) forces the final portfolio to hold as many names as we would
hold without any turnover constraint (i.e. N= total number of stocks in the top or
bottom 20%). This forces all portfolios to hold the same number of stocks, which is
necessary to ensure a fair comparison.
Some important clarifications
The optimization problem defined by Eq.5. needs some clarification34 Three issues
in particular are crucial.
n We force the sign of the final weights to be identical to the sign of signal(t)
or zero. By doing so we know a-priori whether we will hold a position≥0
or≤0 and, although this is not strictly necessary, this allows us to simplify
the formulation of the problem by removing the absolute value in
constraints b) and c1).
n We defined target as the vector of target weights: more precisely, in Eq.5
target represents the normalized35 current signal value for all stocks part of
the optimization problem. It is important to provide the current signal value
for all stocks which enter the optimization and not only for the top and
bottom 20% ranked according to signal(t) 36
n Due to constraints c2) and d) the problem defined by Eq.5 is non-convex.
However, as suggested by Boyd (2004) there is an efficient way of
addressing this, by solving sequentially two convex problems. We first
solve the original problem without constraint d) and without the lower
bound on the weights, which makes the optimization convex. Then we pick
the highest N/2 weights (our long positions) and the lowest N/2 weights
(short positions) resulting from the first optimization37 and solve a second
convex problem dropping c2) and d) 38. This approximation works
extremely well in practise, it is fast and can be implemented using open
source software (we employed the cvxopt package in Python).
Turnover budget
We now turn our attention to the turnover budget k.
One could simply set k to the desired maximum turnover or loop through different
values of k; however, the use of a fixed k is suboptimal. Figure 18 shows the one-way
34 For instance, if we currently hold a position for a stock which is not in the universe anymore, we need
to unwind and reduce the turnover 'budget' in constraint e) appropriately.
35 Zero-mean, and L1 norm equal to 2, so it has the same 'size' of the final portfolio weights.
36 Consider for instance stocks A and B which we currently hold as long positions ; A currently ranks at
the 21st percentile while B ranks at the 70th. The optimizer will very likely hold A (we have a long position
and the signal still has a favorable view on A) but unwind B, as the signal forecasts its
underperformance. Had we only provided signal(t) for the top and bottom 20% of stocks, this valuable
information would have been lost.
37 All other stocks will be given zero weight
38 As the first optimization defines which stocks to unwind, the turnover budget in the second
optimization should be reduced to account for the fact that some of the turnover budget is spent to close
Deutsche Bank AG Page 23

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
daily turnover of the original portfolio (black line) and of two versions both turnover-
controlled at 50%, one where we target a constant turnover (horizontal line) and one
where the turnover budget is 50% of the turnover of the original signal (light blue).
As the turnover changed substantially when Covid-19 made the headlines, the
variable-turnover approach allows the portfolio a higher turnover budget to deal
with the abrupt change of market conditions, whereas the fixed-turnover approach
allocates a same budget regardless of the prevailing market conditions, which is
suboptimal.
In the rest of the paper, the turnover budget k will be therefore a function of time k(t)
expressed as fraction of the turnover of the original signal (i.e., 50% of the turnover
of the unconstrained portfolio).
Figure 18: Daily turnover of the benchmark portfolio (black line), of the portfolio
with a constant turnover equal to 50% of the benchmark (horizontal line) and of
the portfolio where the turnover budget is variable and equal to 50% of the
turnover of the benchmark (light blue)
Source : Deutsche Bank, Factset
existing positions that have not been selected for the final portfolio.
Page 24 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
Results
The results presented in this section were obtained using the identity matrix Ω in the
cost function of Eq.4. In other words we minimize the residual sum of squares
between final weights and target positions, subject to all the other constraints39.
Figure 19 summarizes the key results of the turnover analysis. On the left we display
the net SR of the benchmark and of the turnover-controlled versions (x-axis) for
various levels of transaction costs, including 'no cost' (i.e. gross). The label on the
x-axis indicates the mean daily turnover of the turnover-controlled versions, which
were obtained assigning a budget of [90%, 80%, 70%, 60%, 50%, 40%, 30%,
20%,10%] of the turnover of the unconstrained benchmark portfolio. For instance,
the daily turnover of the benchmark signal (19%) was reduced to [0.9 x 19%
=17.1%] when the budget was 90%. As always, costs include borrow costs, taxes
on dividends and management fees, in addition to transaction costs.
n In gross space, as expected, the benchmark provides the best results, as
'slowing down' the signal can only decrease its forecasting power, not
improve it. The decrease in performance is however extremely limited.
n At 2bps, which is the default transaction cost value assumed in this paper,
the benchmark and the turnover-controlled versions up to 40% (i.e., daily
turnover of ~7.6%) provide essentially the same net performance.
n At higher level of costs (4,6,8 bps), performance substantially improves
when turnover control is applied. Quite interestingly, the SR curves tend all
to peak at 40% turnover budget level (i.e ~7.6% mean daily turnover). For
instance at 6bps, the 40%-turnover-controlled version outperforms the
benchmark by roughly 30%.
The right panel of Figure 19 shows the index levels for the benchmark and selected
turnover-controlled versions (corresponding to turnover budgets of 80%, 60%, 40%
and 20%). The PnL curves up to 60% of budget are almost indistinguishable,
whereas we can see that the 20% one (i.e daily turnover of 3.8%) provides
substantially lower returns. This analysis indicates that we can reduce the turnover
by more than half (which means that we can more than double the capacity) without
any loss of performance. Furthermore, there seems to be a threshold of roughly 7%
daily turnover below which the signal performance deteriorates quite rapidly and
turnover reduction becomes counterproductive.
To put this analysis into perspective, the mean daily turnover of the slow moving
factors in our implementation ranges from 0.6% for Low Beta, the slowest moving
factor, to 2.5% for Momentum, with Quality and Value at 1.6% and 2.1%,
respectively. So a reasonable turnover-controlled implementation of reversion at
~7.5% would trade 3 times more than Momentum and 5 times more than Quality.
39 We run the same analysis using the sample covariance matrix computed with 5 years of lookback
window and also a 50%-shrunk version of the sample covariance. Results were very similar although
the identity matrix slightly outperformed the other two approaches. In other words, penalizing
departures from the original signal based on stock-specific volatilities and covariances does not seem
to improve the results.
Deutsche Bank AG Page 25

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
Figure 19: Left: Net SR of the benchmark and of the turnover-controlled versions (x-axis) for various levels of transaction
costs (including gross); Right: Index levels for TC=2bps of the benchmark and of the turnover-controlled versions
Source : Deutsche Bank, Factset
Figure 20 shows the [total cost / gross return] and [total cost / volatility] ratios (left
and right, respectively) for TC=2bps40. The [total cost / gross return] decreases from
~25% to 15% for the 40%-turnover controlled version, but then it increases again
which indicates as previously that there seems to be an optimal point beyond which
reducing the turnover deteriorates the performance. The [total cost / volatility]
shows a similar pattern, with a reduction from 2.8% to 1.6%.
Figure 20: [Costs/ gross return] ratio (left) and [cost/ volatility ] ratio (right) for the benchmark and various turnover-
controlled versions (TC=2bps, costs include also borrow costs, taxes on dividends and management fees)
Source :Deutsche Bank, Factset
40 As usual, costs also include borrow costs, taxes on dividends and management in addition to
transaction costs.
Page 26 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
11. Capacity
We have mentioned that turnover control allows us to increase capacity, the size of
our portfolio. However, so far we have assumed that the total transaction costs are
proportional to the traded amount
which is equivalent to the assumption of a constant relative cost
The cost model described by Eq.6 and Eq.7 is inappropriate to assess capacity as
it assumes no market impact.
Before discussing our approach to model capacity it is important to highlight the
complexity of the problem. Among several other issues, quantifying capacity
requires in particular to specify a market impact model. As several models have
been proposed in the academic literature, one should expect results to be different
depending on which model is selected.
Market impact model and methodology
Many models have been proposed to assess market impact during the continuous
trading session on the limit order book (e.g. Grinold and Kahn 1999 and Almgren
2005). On the other hand the literature on impact at the close auction is extremely
limited. To our knowledge, Goyal et al. (2023) is the only report addressing the issue,
leveraging the insights developed by Jegadeesh and Wu (2022), who proposed an
impact model linear in the order imbalance.
In our work we used the model proposed by Goyal (Eq.3. page 9 of the paper) by
employing an impact model where the relative cost is linear in the traded amount
( or equivalently, where the total cost is quadratic) according to
where const =2bps represents as before the fixed cost due to commissions and a
is a coefficient such that the impact to trade 1% Average Daily Volume (ADV) of each
stock is 3bps (i.e. a=0.03). Eq.8 is conservative, as Goyal et al. estimate the market
Deutsche Bank AG Page 27

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
impact to be 2.3bps at 1% ADV at the close auction whereas we used 3bps41. Note
that whereas the academic literature tends to agree on a square root model for the
impact during the continuous trading session on the limit order book, we use here
a linear impact model (see Jegadeesh and Wu, 2022).
Another issue deserves to be discussed. Typically we are interested in performance
metrics using capitals42 that make sense today (i.e. assess the decrease in
performance if the portfolio size is increased from 500million to 1billion in the next
months) while at the same time we want to perform a backtest using ~20 years
worth of data, as we are conscious of the variability of the returns of any given
strategy.
How can we handle these two competing requirements?. After all, a given strategy
that can handle 1billion USD today wouldn't have been able to handle the same
capital ~20 years ago, as liquidity in the financial markets was substantially lower
back then43. Our approach is to reasonably assume that costs are stable across time
(they tend to be) and estimate market impact using a relatively short history of only
the most recent year. Then, the market impact estimated in correspondence to a
certain capital level for the most recent year was applied to the entire backtest, in
addition to all the other costs.
Results
Figure 21 displays net SR (left) and net CAGR% (right, with no leverage) of the
benchmark and the turnover-controlled versions as a function of the invested
capital. The net CAGR% is displayed with no leverage, as opposed to the rest of the
paper, where we always assumed leverage of 244.
For capital we tested values of 10mil USD and then from 100mil to 1billion in step
of 100mil USD. As done in the rest of the paper we assumed that 80% of the capital
is deployed in the North America-Europe universe and 20% in APAC.
The plots show a limited decrease of performance with the cost model described by
Eq.7. For instance the returns decrease from 3.5% (no market impact) to 3.1% at the
highest capital tested (1 billion) for the benchmark. As expected, the decrease in
performance of the turnover-controlled versions is more limited; for instance, at 1
billion, the 50% turnover version outperforms the benchmark by 20bps.
This translates in an increase in profits of ~2million USD each year (=20bps x 1
billion= 30x10-4x109), as shown in Figure 22. When market impact and capacity are
assessed, assessing the total USD profits, in addition to return and SR, becomes
important 45.
The results presented in Figure 21 and 22 are important when assessing the
capacity of a portfolio as they show the relationship between performance and size
41 For the same traded amount, the authors estimate the impact at the open auction to be roughly 10 times
higher than at the close auction, due to the lower liquidity of the open auction.
42 By 'capital' we refer to the size of our portfolio.
43 For instance , in our universe, the cross-sectional median daily volume increased by almost a factor of
5, from ~8 million USD in Jan 2003 to ~40 million USD at the end of our backtesting period.
44 Because here we model the fact that doubling the size will not keep the returns constant, as done in the
rest of the paper.
45 Between the choice of a 10% return of 100million portfolio (->10million USD profits) and a 7% return
on a 200million portfolio (->14million USD profits), many market players would prefer the second
option, despite the lower return.
Page 28 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
and, for a given size, allows the portfolio manager to select the most appropriate
level of turnover control to apply.
Figure 21: Net SR (left) and CAGR% (right with no leverage) of the benchmark and the turnover-controlled versions as a
function of the invested capital (million USD, up to 1000million=1billion)
Source : Deutsche Bank, Factset
Figure 22: Annualized USD profits for the benchmark and the 50% turnover-
controlled versions as a function of the invested capital
Source : Deutsche Bank, Factset
Deutsche Bank AG Page 29

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
Market impact-dependent turnover control
The optimization problem defined by Eq.5. is consistent with the 'constant relative
cost' model of Eq.6 and Eq.7 but it is suboptimal for the impact model specified in
Eq.8. That is because in Eq.5. the turnover control is applied implicitly assuming that
all stocks are equal and therefore we slow down the portfolio as a whole. In Eq.8,
however, more liquid stocks give rise to lower impact, so, all else being equal, we
are allowed to trade them in higher quantity to reach the desired target positions.
We therefore adapt the optimization problem to the market impact defined by Eq.8.
The first obvious difference between Eq.5 and 9 is that now the optimization is
carried out in 'dollar' space as opposed to 'weights' space; in other words we need
to provide the desired size of the portfolio (the capital), and input position w and
I,t-1
target positions are expressed in USD. The solution of the optimization w will be
i,t
in USD.
The key difference between Eq.5 and Eq.9 is the market impact constraint e). e)
specifies that the average market impact of the portfolio must be lower than a
certain threshold j. As discussed earlier, a is a coefficient such that the impact to
trade 1% ADV is 3bps (i.e. a=0.03). The user-specified parameter j has a role similar
to the turnover budget k of Eq.5: the higher the value of j the more we can move from
existing to target positions. The key difference is that in Eq.9 each stock will give a
different contribution to the market impact of the portfolio due to the presence of
the stock dependent ADV . The optimizer will be allowed to trade more the most
i,t
liquid stocks as they give a lower contribution to the cost at the same level of traded
USD.
Adapting Eq.9 to a different linear relative cost model (for instance to models
penalizing stock-specific volatility) is straightforward, as it will result in a set of
linear constraints46.
Figure 23 expands the results presented in Figure 22, by showing the annualized
USD profits for the benchmark, the 50% turnover-controlled computed from Eq.5
46 However, if the relative cost model is structurally different (e.g., the sqrt model used for continuous
trading in the limit order book) then the proposed approach based on convex optimization won't work.
One can then either use non-linear constraints, or, even better, maximize the expected net USD profits
of the portfolio as that can still be expressed as convex problem as market impact USD cost will depend
on the unknown trade size with exponent 3/2.
Page 30 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
and the market impact dependent version defined by Eq.9, as a function of the
invested capital. We used j =0.001 which gives rise to a similar total turnover of the
new portfolio; we reiterate that the key difference is that now costs are stock-
dependent as we are aware of the stock-specific impact47. As expected the new
version outperforms the previous version for higher values of the invested capital,
when market impact becomes a more significant concern.
Figure 23: Annualized USD profits for the benchmark, the 50% turnover-
controlled computed from Eq.5 and the market impact dependent version
defined by Eq.9, as a function of the invested capital
Source : Deutsche Bank, Factset
47 This parameter was computed by taking the average market impact of the 50% version from Figure 20
which is 20bps a year , dividing it by the number of rebalances of each sub in one year (50) and then
dividing again by the total number of stocks in the final portfolio to get a reasonable estimate for the
average stock-level market impact for each rebalance.
Deutsche Bank AG Page 31

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
12. Conclusions
In this report we improved our previous approach to the PCA-based reversion
signal.
On top of its standalone performance, the reversion alpha is appealing as it provides
return streams which are uncorrelated with those of traditional cash factors such
as Value, Quality, Momentum and Low Vol/Low Beta: this makes it a potentially
valuable tool to increase the diversification of existing portfolios.
In the report we describe tweaks both at the signal and portfolio construction level,
which substantially improve the performance of the factor and increase its capacity
by reducing its turnover.
We showed how the signal can be improved by using daily returns more efficiently
even when trading weekly, by avoiding trading against the post-earnings drift and
by using the information contained in trading volume.
After backtesting these ideas out-of-sample across universes not used for the R&D,
with robust results, we also introduced a turnover control approach that can
enhance capacity without affecting the performance.
Page 32 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
Quantcraft
References
n Almgren, R. et al. (2005) "Direct Estimation of Equity Market Impact"
available at https://www.cis.upenn.edu/~mkearns/finread/costestim.pdf ,
10 May 2005
n Avellaneda, M. and Lee, J-H. (2009) "Statistical Arbitrage in the US equity
market" https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1153505
n Blitz, D. et al. (2023) "Beyond Fama-French Factors: Alpha from Short-Term
Signals" https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4115411
n Boyd, S. et al. "Multi Period Trading via Convex Optimization" https://
arxiv.org/abs/1705.00109Price Impact: Continuous Trading, Closing
Auctions, and Opening Auctions*
n Goyal, A. et al. "Price Impact: Continuous Trading, Closing Auctions, and
Opening Auctions" March 2023, available at https://papers.ssrn.com/sol3/
papers.cfm?abstract_id=4300417
n Grinold, R. and Kahn, R (1999) "Active Portfolio Management" (2nd Edition)
Chapter 16 pp 473-475, McGraw-Hill
n Jegadeesh, N. (1990) “Evidence of Predictable Behavior of Security
Returns,”Journal of Finance, 45: 881-898.
n Jegadeesh, N. and Titman, S. (1993) “Returns to Buying Winners and
Selling Losers:Implications for Stock Market Efficiency,” Journal of
Finance, 48(1):65-91
n Isichenko M. (2021) "Quantitative Portfolio Management: The Art and
Science of Statistical Arbitrage" 15 Nov. 2021, Wiley editor
n Jegadeesh, Narasimhan, and Yanbin Wu, 2022, Closing Auctions: Nasdaq
versus NYSE, Journal of Financial Economics 143, 1120–1139.
n Natividade,C., Anand,V. and Gonzalez,J. (2019) "Persistent patterns in
short-term returns" Deutsche Bank Quantcraft, 29 May 2019
n Quo, S. et al. (2015) "Short-term mean reversion" Deutsche Bank Thematic
Report Europe, 11 March 2015.
n Tomasi, G. (2021). "Reversion: New Horizons" Deutsche Bank Quantcraft,
March 2021
n Tomasi, G. (2021) "Earnings-announcements based strategies in global
equities" Deutsche Bank Quantcraft, 38th edition, December 2021.
n Tomasi, G (2022) "News-based alphas for cash equity portfolios" Deutsche
Bank Quantcraft, October 2022.
n Zhang, G. (2022) " Catching the sentiment waves" Deutsche Bank
Quantcraft, November 2022.
n Zhang, G. (2023) "Can AI replace humans in thematic investing?" Deutsche
Bank Quantcraft, June 2023
n Zlicar, B. (2020) "The Intraday Lab: Catching the Beat" Deutsche Bank
Quantcraft, 31st edition, 2 December 2020.
Deutsche Bank AG Page 33

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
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
in this report. Gianpaolo Tomasi.
Page 34 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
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
Deutsche Bank AG Page 35

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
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
Page 36 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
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
and related information at https://www.dbresearch.com/PROD/RPS_EN-PROD/PROD0000000000521304.xhtml . Where
research refers to any particular financial product recipients of the research should consider any product disclosure statement,
prospectus or other applicable disclosure document before making any decision about whether to acquire the product. In
Deutsche Bank AG Page 37

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
28 September 2023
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
Page 38 Deutsche Bank AG

Provided for the exclusive use of cyiu@capulaglobal.com on 2026-06-21T05:24+00:00. DO NOT REDISTRIBUTE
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