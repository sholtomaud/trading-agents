"""Method families written by the strategy author (lab/author.py) and merged after review.

Each module here defines one `Method` subclass with a new `family` name and imports the lab only by
absolute paths (`trading_agents.lab.methods...`). `methods.discover()` registers them; a module that
fails to import is logged and skipped, so one bad file cannot stop the lab.
"""
