"""Vercel entry point for the api service (vercel.json: "entrypoint": "vercel_app:app")."""

from coverage_api.main import app

__all__ = ["app"]
