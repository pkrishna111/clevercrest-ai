"""Pydantic v2 schemas for organizational search."""

from pydantic import BaseModel, ConfigDict


class SearchResultItem(BaseModel):
    """One search result formatted for the search results UI."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    resource_type: str
    name: str
    context: str
    metadata: str | None = None


class SearchResponse(BaseModel):
    """Search query response."""

    query: str
    results: list[SearchResultItem]
    total: int
