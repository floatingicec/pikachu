from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType
from typing import Any

import pandas as pd


def _freeze_value(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze_value(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze_value(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_freeze_value(item) for item in value)
    return value


@dataclass(frozen=True)
class HubAssetCapabilities:
    supports_members: bool = False
    supports_status: bool = False
    supports_refresh: bool = True


@dataclass(frozen=True)
class HubRecord:
    asset_class: str
    structure_key: str
    label: str
    filters: dict[str, Any]
    detail_text: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "filters", _freeze_value(self.filters))


@dataclass(frozen=True)
class HubSnapshot:
    asset_class: str
    structure_key: str
    label: str
    as_of_date: date
    x_points: list[float]
    y_points: list[float]
    point_labels: list[str]
    series_name: str
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        x_points = tuple(self.x_points)
        y_points = tuple(self.y_points)
        point_labels = tuple(self.point_labels)
        if len(x_points) != len(y_points) or len(y_points) != len(point_labels):
            raise ValueError("x_points, y_points, and point_labels must have matching lengths")
        object.__setattr__(self, "x_points", x_points)
        object.__setattr__(self, "y_points", y_points)
        object.__setattr__(self, "point_labels", point_labels)
        object.__setattr__(self, "meta", _freeze_value(self.meta))


def build_snapshot_frame(snapshot: HubSnapshot) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Label": snapshot.point_labels,
            "Value": snapshot.y_points,
        }
    )
