import pandas as pd
from typing import List, Dict, Any

class AlertEngine:
    def __init__(self, db_connection=None):
        self.db = db_connection

    def _get_limits(self, portfolio_id: int) -> List[Dict[str, Any]]:
        if self.db is not None:
            try:
                query = "SELECT * FROM risk_limits WHERE portfolio_id = :pid"
                df = pd.read_sql(query, self.db, params={"pid": portfolio_id})
                if not df.empty:
                    return df.to_dict('records')
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning(f"Failed to load risk limits from DB: {e}")
        
        # Fallback limits if DB is not provided or fails
        return [
            {"portfolio_id": portfolio_id, "asset_class": "Equity", "max_exposure_pct": 0.60, "stop_loss_pct": -0.10},
            {"portfolio_id": portfolio_id, "asset_class": "Fixed Income", "max_exposure_pct": 0.40, "stop_loss_pct": -0.05}
        ]

    def check_limits(self, portfolio_id: int, positions_df: pd.DataFrame) -> List[Dict[str, Any]]:
        """
        Checks portfolio positions against defined risk limits and returns a list of breaches.
        """
        breaches = []
        if positions_df.empty:
            return breaches

        total_market_value = positions_df['market_value'].sum()
        if total_market_value <= 0:
            return breaches
            
        # Get limits
        limits = self._get_limits(portfolio_id)
        
        # Check asset class exposure limits
        exposure_by_class = positions_df.groupby('asset_class')['market_value'].sum() / total_market_value
        
        for limit in limits:
            asset_class = limit.get('asset_class')
            if asset_class and asset_class in exposure_by_class:
                current_exposure = exposure_by_class[asset_class]
                max_exposure = limit.get('max_exposure_pct', 1.0)
                
                if current_exposure > max_exposure:
                    breaches.append({
                        "type": "Exposure Limit",
                        "level": "Warning",
                        "message": f"{asset_class} exposure at {current_exposure:.2%} exceeds limit of {max_exposure:.2%}"
                    })

        # Check stop loss limits per position
        for _, row in positions_df.iterrows():
            # Basic ROI stop loss check
            if row['average_cost'] > 0:
                roi = (row['current_price'] - row['average_cost']) / row['average_cost']
                # Finding a matching limit
                relevant_limit = next((l for l in limits if l.get('asset_class') == row['asset_class']), None)
                if relevant_limit and relevant_limit.get('stop_loss_pct'):
                    stop_limit = relevant_limit['stop_loss_pct']
                    if roi < stop_limit:
                         breaches.append({
                            "type": "Stop Loss",
                            "level": "Critical",
                            "message": f"Position {row['ticker']} PnL {roi:.2%} breached stop loss of {stop_limit:.2%}"
                        })

        return breaches

    def format_breach_report(self, breaches: List[Dict[str, Any]]) -> str:
        """
        Formats a list of breaches into a readable string/markdown report.
        """
        if not breaches:
            return "No limit breaches detected."
            
        report = "### 🚨 Risk Limit Breaches Detected\n\n"
        for b in breaches:
            icon = "🔴" if b["level"] == "Critical" else "🟠"
            report += f"* {icon} **{b['type']}**: {b['message']}\n"
        return report
