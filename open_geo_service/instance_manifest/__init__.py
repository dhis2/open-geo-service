"""An instance manifest: what an instance holds and runs, to make another instance hold and run the same.

An instance repository carries what an instance *can* do: its configuration, plugins and
dataset templates. The manifest carries what it *has*: the datasets and feature collections
ingested, their access policies, their sync schedules and the pipelines. `export` writes it
from a running instance, and `apply` makes a running writer match it, through the API.
"""
