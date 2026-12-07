"""Sphinx configuration for the naturans documentation."""

project = "naturans"
author = "Joseph J. Thiebes"
copyright = "2026, Joseph J. Thiebes"

extensions = ["myst_parser", "sphinx.ext.autodoc"]
source_suffix = {".md": "markdown"}
exclude_patterns = ["_build"]
myst_heading_anchors = 3

autodoc_member_order = "bysource"
autodoc_typehints = "description"

html_theme = "furo"
html_title = "naturans"
