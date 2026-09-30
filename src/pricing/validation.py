class PricingValidator:
    def validate(self, vol: float, skew: float, price: float) -> None:
        if vol < 0:
            raise ValueError("Volatility must be non-negative")
        if not (0 <= skew <= 1.0):
            raise ValueError("Skew must be within physical bounds (0.0 to 1.0)")
        if price < 0:
            raise ValueError("Price must be non-negative")
