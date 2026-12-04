"""Explicit legacy demo only for preserved historical browser assertions."""
from backend.planning.demo import app
from backend.planning.provider import DemoPlanner
app.state.planning.provider=DemoPlanner()
