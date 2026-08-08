import pandas as pd
from pandas.tseries.offsets import BDay
import re

def add_tenor(d, tenor):
    match = re.match(r'(\d+)([WMY])', tenor)
    if match:
        val, unit = int(match.group(1)), match.group(2)
        if unit == 'W':
            new_d = d + pd.Timedelta(days=val*7)
        elif unit == 'M':
            new_d = d + pd.DateOffset(months=val)
        elif unit == 'Y':
            new_d = d + pd.DateOffset(years=val)
        # roll to next business day if it lands on weekend
        if new_d.weekday() >= 5:
            new_d = new_d + BDay(1)
        return new_d
    return d + BDay(1)

dates = pd.date_range("2023-01-01", "2023-01-15", freq='B')
target_data = pd.Series([10]*len(dates), index=dates)
roll_data = pd.Series([1]*len(dates), index=dates)

target_df = target_data.to_frame(name='quoted_pts')
target_df['spot_date'] = pd.to_datetime((target_df.index + BDay(2)).date)
target_df['period_end'] = pd.to_datetime(target_df['spot_date'].apply(lambda d: add_tenor(d, "1W")).dt.date)
target_df['actual_days'] = (target_df['period_end'] - target_df['spot_date']).dt.days
target_df = target_df[target_df['actual_days'] > 0]

roll_df = pd.DataFrame({'roll_pts': roll_data})
roll_df['tom_date'] = pd.to_datetime((roll_df.index + BDay(1)).date)
roll_df = roll_df.sort_index().drop_duplicates(subset=['tom_date'], keep='first')
roll_df = roll_df.sort_values('tom_date')
roll_df['cum_pts'] = roll_df['roll_pts'].cumsum()
roll_df['cum_rolls'] = 1
roll_df['cum_rolls'] = roll_df['cum_rolls'].cumsum()

# We want sum of points in [spot_date, period_end)
# which means tom_date < period_end - tom_date < spot_date

spot_match = pd.merge_asof(
    target_df[['spot_date']].sort_values('spot_date'), 
    roll_df[['tom_date', 'cum_pts', 'cum_rolls']], 
    left_on='spot_date', right_on='tom_date', 
    direction='backward',
    allow_exact_matches=False
).fillna(0)

end_match = pd.merge_asof(
    target_df[['period_end']].sort_values('period_end'), 
    roll_df[['tom_date', 'cum_pts', 'cum_rolls']], 
    left_on='period_end', right_on='tom_date', 
    direction='backward',
    allow_exact_matches=False
).fillna(0)

target_df = target_df.reset_index().rename(columns={'index': 'entry_date'})
spot_match = spot_match.rename(columns={'cum_pts': 'start_pts', 'cum_rolls': 'start_rolls'}).drop_duplicates('spot_date')
end_match = end_match.rename(columns={'cum_pts': 'end_pts', 'cum_rolls': 'end_rolls'}).drop_duplicates('period_end')

target_df = target_df.merge(spot_match[['spot_date', 'start_pts', 'start_rolls']], on='spot_date', how='left')
target_df = target_df.merge(end_match[['period_end', 'end_pts', 'end_rolls']], on='period_end', how='left')

target_df['realized_pts'] = target_df['end_pts'] - target_df['start_pts']
target_df['n_rolls'] = target_df['end_rolls'] - target_df['start_rolls']

print(target_df)
