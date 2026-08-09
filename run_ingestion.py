import sys
sys.path.insert(0, 'U:/PythonN')
import traceback
from src.data import dao
from src.data.access import RefreshRequest

DATASETS = [
    "market.daily_prices",
    "macro.indicators",
    "pricing.swaption_vol_cube",
    "curves.ir_curves",
    "bonds.issuance.calendar",
    "commodity.futures_curves",
    "analytics.fx_carry.history",
    "equity.korea.flows",
    "equity.china.connect_flows",
    "equity.china.credit_impulse",
    "equity.china.industry",
    "equity.china.ah_premium",
    "equity.china.market_temperature",
    "equity.china.dragon_tiger"
]

def main():
    for ds in DATASETS:
        print(f"=== Refreshing {ds} ===")
        try:
            res = dao.admin.refresh(RefreshRequest(dataset_id=ds, force=True))
            print(f"Status: {res.status}")
            if hasattr(res, 'message'):
                print(f"  Message: {res.message}")
        except Exception as e:
            print(f"Exception while refreshing {ds}: {e}")
            traceback.print_exc(limit=3)
        print("\n")

if __name__ == '__main__':
    main()
