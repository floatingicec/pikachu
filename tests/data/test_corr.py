import pandas as pd
import numpy as np

df = pd.DataFrame(np.random.randn(500, 2), columns=['A', 'B'], index=pd.date_range('2024-01-01', periods=500))
returns = df.pct_change().dropna()

hist_corr = returns.corr()

windows = {"Corr 30d": 30, "Corr 60d": 60, "Corr 90d": 90}
rolling = {name: returns.iloc[-w:].corr() for name, w in windows.items()}

rolling_90_ts = returns.rolling(90).corr().unstack()
z_90_ts = (rolling_90_ts - rolling_90_ts.rolling(252).mean()) / rolling_90_ts.rolling(252).std()
z_90_last = z_90_ts.iloc[-1]

print("30d corr A,B:", rolling["Corr 30d"].loc['A', 'B'])
print("z90 A,B:", z_90_last.loc['A', 'B'])
