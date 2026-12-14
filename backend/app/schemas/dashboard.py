"""Pydantic v2 schemas for organization dashboard."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class DashboardMetricDelta(BaseModel):
    sign: Literal["up", "down"]
    value: int
    period: str


class DashboardMetricLink(BaseModel):
    label: str
    routePath: str


class DashboardMetric(BaseModel):
    id: str
    eyebrow: str
    cardIndex: str
    label: str
    value: int
    delta: DashboardMetricDelta | None = None
    summary: str
    link: DashboardMetricLink | None = None


class DashboardActivityItem(BaseModel):
    id: str
    timestamp: str
    actorName: str
    actorEmail: str | None = None
    action: str
    targetLabel: str
    status: str | None = None
    route: str | None = None


class DashboardOperationalItem(BaseModel):
    id: str
    kind: Literal["approval", "job"]
    title: str
    metadata: str
    status: str


class DashboardOverview(BaseModel):
    greetingName: str | None = None
    organizationName: str | None = None
    metrics: list[DashboardMetric]
    recentActivity: list[DashboardActivityItem]
    pendingApprovals: list[DashboardOperationalItem]
    processingSummary: list[DashboardOperationalItem]
    generatedAt: str
