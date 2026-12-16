"""Aggregate router for API v1."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import beers, breweries, directory, discovery, feed, health, scores

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(breweries.router)
api_router.include_router(discovery.router)
api_router.include_router(scores.router)
api_router.include_router(feed.router)
api_router.include_router(directory.router)
api_router.include_router(beers.router)
