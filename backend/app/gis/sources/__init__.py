"""Adapters for external open-data services.

Every adapter returns plain Python/Shapely objects and never touches the
database, so it can be unit-tested with recorded responses and reused by the
CLI, background jobs and notebooks.
"""
