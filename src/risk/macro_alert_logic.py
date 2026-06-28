def check_alert_thresholds(current_z: float, previous_z: float) -> dict:
    if current_z > 1.5:
        return {"is_alert": True, "message": f"Extreme Expansionary levels reached (Z: {current_z})"}
    if current_z < -1.5:
        return {"is_alert": True, "message": f"Extreme Contractionary levels reached (Z: {current_z})"}
    
    if abs(current_z - previous_z) >= 0.5:
        direction = "upward" if current_z > previous_z else "downward"
        return {"is_alert": True, "message": f"Rapid Velocity detected: {direction} shift of {abs(current_z - previous_z):.2f}"}
        
    return {"is_alert": False, "message": ""}

def get_regime_playbook(regime: str, dominant_pillar: str) -> str:
    if "Contractionary" in regime:
        if "Volatility" in dominant_pillar:
            return "- **Theme**: Risk-Off via Volatility Shock\n- **Trades**: Long USD, Long Duration, Short High Beta EM"
        return "- **Theme**: Broad Contraction\n- **Trades**: Defensive posture, receive rates, long USD"
    
    if "Expansionary" in regime:
        if "Chinese Macro" in dominant_pillar:
            return "- **Theme**: China-Led Expansion\n- **Trades**: Long Base Metals, Long AUD, Short USD"
        return "- **Theme**: Broad Expansion\n- **Trades**: Pro-cyclical equity, short USD, short duration"
        
    return "- **Theme**: Neutral/Transitioning\n- **Trades**: Relative value trades, carry optimization"
