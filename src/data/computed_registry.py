from __future__ import annotations
import json
import re
from dataclasses import dataclass
from typing import Literal, Optional
import pandas as pd


@dataclass
class ComputedDef:
    output_name: str = ""
    description: str = ""
    type: Literal["curve_spread", "butterfly", "ticker_spread", "cross_rate", "ratio"] = "ticker_spread"
    asset_class: str = ""
    bnp_category: str = ""
    unit: str = ""
    currency: Optional[str] = None
    tenor1: Optional[str] = None
    tenor2: Optional[str] = None
    tenor_short: Optional[str] = None
    tenor_mid: Optional[str] = None
    tenor_long: Optional[str] = None
    formula: Optional[str] = None


class ComputedRegistry:
    def __init__(self, config_path: str = "config/data/computed_instruments.json"):
        self._defs: dict[str, ComputedDef] = {}
        self._load(config_path)

    def _load(self, config_path: str) -> None:
        with open(config_path) as f:
            raw = json.load(f)
        for name, cfg in raw.items():
            self._defs[name] = ComputedDef(
                output_name=name,
                description=cfg.get("description", name),
                type=cfg["type"],
                asset_class=cfg.get("asset_class", ""),
                bnp_category=cfg.get("bnp_category", ""),
                unit=cfg.get("unit", ""),
                currency=cfg.get("currency"),
                tenor1=cfg.get("tenor1"),
                tenor2=cfg.get("tenor2"),
                tenor_short=cfg.get("tenor_short"),
                tenor_mid=cfg.get("tenor_mid"),
                tenor_long=cfg.get("tenor_long"),
                formula=cfg.get("formula"),
            )

    @property
    def names(self) -> list[str]:
        return list(self._defs.keys())

    def by_type(self, t: str) -> list[ComputedDef]:
        return [d for d in self._defs.values() if d.type == t]

    def get(self, name: str) -> ComputedDef:
        if name not in self._defs:
            raise KeyError(f"Unknown computed instrument: {name}")
        return self._defs[name]

    def resolve(self, name: str, hub=None, curve_set=None) -> pd.Series:
        d = self.get(name)
        if d.type in ("curve_spread", "butterfly"):
            return self._resolve_curve(d, curve_set)
        return self._resolve_ticker(d, hub)

    def resolve_bulk(
        self, names: list[str], hub=None, curve_set=None
    ) -> dict[str, pd.Series]:
        return {n: self.resolve(n, hub, curve_set) for n in names}

    def _resolve_curve(self, d: ComputedDef, curve_set) -> pd.Series:
        if curve_set is None:
            from src.risk.rv_analyzer import build_all_curves

            curve_set = build_all_curves(ccy_list=[d.currency])
        curve = curve_set.curves.get(d.currency)
        if curve is None:
            raise ValueError(f"Currency '{d.currency}' not found in curve set")
        if d.type == "curve_spread":
            r1 = curve.get_zero_rate_tenor(d.tenor1) / 100
            r2 = curve.get_zero_rate_tenor(d.tenor2) / 100
            result = r2 - r1
            return pd.Series(result * 10000, index=[curve_set.val_date])
        if d.type == "butterfly":
            rs = curve.get_zero_rate_tenor(d.tenor_short) / 100
            rm = curve.get_zero_rate_tenor(d.tenor_mid) / 100
            rl = curve.get_zero_rate_tenor(d.tenor_long) / 100
            result = (rs + rl) / 2 - rm
            return pd.Series(result * 10000, index=[curve_set.val_date])
        raise ValueError(f"Unknown curve type: {d.type}")

    def _resolve_ticker(self, d: ComputedDef, hub) -> pd.Series:
        tickers = list(set(re.findall(r'\$\{([^}]+)\}', d.formula or "")))
        data: dict[str, pd.Series] = {}
        if hub is not None and tickers:
            bulk_data = hub.get_bulk(tickers)
            for t in tickers:
                if t in bulk_data:
                    frame = bulk_data[t]
                    if isinstance(frame, pd.DataFrame) and not frame.empty:
                        data[t] = (
                            frame.iloc[:, 0]
                            if frame.shape[1] > 0
                            else pd.Series(dtype=float)
                        )
                    else:
                        data[t] = pd.Series(dtype=float)
                else:
                    data[t] = pd.Series(dtype=float)
        result = _eval_formula(d.formula or "", data)
        if d.unit == "bp":
            return result * 100
        return result


import ast
import operator

_SAFE_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_SAFE_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_ast_node(node: ast.AST, data: dict[str, pd.Series]):
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, data)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BIN_OPS:
        left = _eval_ast_node(node.left, data)
        right = _eval_ast_node(node.right, data)
        return _SAFE_BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARY_OPS:
        return _SAFE_UNARY_OPS[type(node.op)](_eval_ast_node(node.operand, data))
    if isinstance(node, ast.Subscript):
        if isinstance(node.value, ast.Name) and node.value.id == "_d":
            sl = node.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                return data[sl.value]
    raise ValueError(f"Disallowed AST expression node in computed formula: {type(node).__name__}")


def _eval_formula(formula: str, data: dict[str, pd.Series]) -> pd.Series:
    def _replacer(m: re.Match) -> str:
        var_name = m.group(1)
        return f"_d[{var_name!r}]"

    expr = re.sub(r'\$\{([^}]+)\}', _replacer, formula)
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid computed formula syntax: {formula!r}") from exc
    return _eval_ast_node(tree, data)
