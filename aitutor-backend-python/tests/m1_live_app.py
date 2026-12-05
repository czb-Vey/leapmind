"""Isolated integration host for the production router; no mock responses or models."""
from fastapi import FastAPI
from landppt.adaptive_practice.router import router
from landppt.m6.router import router as profile_router
app=FastAPI()
app.include_router(profile_router)
app.include_router(router)
