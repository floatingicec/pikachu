from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd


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


def build_snapshot_frame(snapshot: HubSnapshot) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Label": snapshot.point_labels,
            "Value": snapshot.y_points,
        }
    )
