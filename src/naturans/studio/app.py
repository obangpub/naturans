"""The studio's screens, built with NiceGUI.

root builds the page for each visitor, with its own state: the design being worked on, which
the Grow tab edits and the Gallery tab varies. Growing runs in threads, which the kernels
allow without freezing the page; results are handed to the page through lists that a timer
on the page drains, so that interface elements are only changed by the page itself.
"""

import base64
import copy
import io
import json
import re
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import tomli_w
from nicegui import run, ui
from PIL import Image
from pydantic import ValidationError

from naturans.api import Specimen, explore, grow, with_changes
from naturans.explore import SYMBOLS
from naturans.fabrication import Part, fabricate, processes
from naturans.geometry import sidecar_path
from naturans.look import (
    Background,
    ContoursLayer,
    FrostedLayer,
    GlowLayer,
    IsochronesLayer,
    MaterialLayer,
    OutlineLayer,
    Post,
    RenderSettings,
    SilhouetteLayer,
    View,
    get_look,
    looks,
    palettes,
    render_settings_from_dict,
    render_settings_to_dict,
)
from naturans.mesh import Mesh, check_mesh
from naturans.presets import get_preset, presets
from naturans.recipe import (
    Fabrication,
    Recipe,
    ReliefSettings,
    SnowCrystalNumerics,
    SnowCrystalParameters,
    load_recipe,
    recipe_to_dict,
)
from naturans.render import IMAGE_SUFFIXES, read_image_recipe
from naturans.results import result_hash
from naturans.studio.forms import FormField, form_fields, read_form
from naturans.studio.session import (
    SESSION_SUFFIX,
    GalleryEntry,
    GalleryRound,
    Session,
    is_session,
    session_from_bytes,
    session_to_bytes,
)

DEFAULT_PRESET = "lace"
PREVIEW_SIZE = 512
THUMBNAIL_SIZE = 240
# a gallery of twelve crystals at this size grows in well under a minute
GALLERY_RADIUS = 100
GALLERY_COUNT = 12
GALLERY_SPREAD = 0.2
# a variation may take this many times the steps of the design it varies; one that has not
# reached the gallery's size by then has stalled, and is shown where it stopped
STALL_FACTOR = 4
FAVORITE_RING = "ring-4 ring-blue-500"


def root() -> None:
    """The studio page."""
    Studio().build()


@dataclass
class Progress:
    """Written by a growing thread, read by the page's timer."""

    fraction: float = 0.0
    running: bool = False
    step: int = 0
    tip_radius: int = 0


class Stopped(Exception):
    """Raised from a progress callback, in the growing thread, when Stop is pressed."""


class Studio:
    """The tabs of the studio and the design they share."""

    def __init__(self) -> None:
        self.growing = GrowingScreen()
        self.gallery = GalleryScreen(self)
        self.look = LookScreen(self)
        self.make = MakeScreen(self)
        self.export = ExportScreen(self)

    def build(self) -> None:
        with ui.header().classes("items-center"):
            ui.label("naturans studio").classes("text-h6")
        with ui.tabs(on_change=self.tab_changed) as self.tabs:
            self.grow_tab = ui.tab("Grow").mark("tab-grow")
            self.gallery_tab = ui.tab("Gallery").mark("tab-gallery")
            self.look_tab = ui.tab("Look").mark("tab-look")
            self.make_tab = ui.tab("Make").mark("tab-make")
            self.export_tab = ui.tab("Export").mark("tab-export")
        with ui.tab_panels(self.tabs, value=self.grow_tab).classes("w-full"):
            with ui.tab_panel(self.grow_tab):
                self.growing.build()
            with ui.tab_panel(self.gallery_tab):
                self.gallery.build()
            with ui.tab_panel(self.look_tab):
                self.look.build()
            with ui.tab_panel(self.make_tab):
                self.make.build()
            with ui.tab_panel(self.export_tab):
                self.export.build()

    def tab_changed(self, event: Any) -> None:
        if event.value == "Look":
            self.look.show_design()

    def design_look(self) -> RenderSettings:
        return self.growing.base.render

    def set_look(self, settings: RenderSettings) -> None:
        """Make settings the look of the current design."""
        self.growing.base = replace(self.growing.base, render=settings)

    def current_recipe(self) -> Recipe:
        return self.growing.recipe()

    def session(self) -> Session:
        """Everything the studio holds, for saving; raises ValidationError if the Grow tab
        holds a wrong value."""
        shown = self.gallery.shown.number if self.gallery.shown else None
        return Session(self.current_recipe(), self.make.settings(), self.gallery.rounds, shown)

    async def open_design(self, recipe: Recipe) -> None:
        """Make a recipe, with its look, the current design, and grow it; a fabrication section
        sets the Make tab's choices."""
        if recipe.fabrication is not None:
            self.make.apply_fabrication(recipe.fabrication)
        self.growing.load_recipe(replace(recipe, fabrication=None))
        self.tabs.set_value(self.grow_tab)
        await self.growing.grow()

    async def open_session(self, session: Session) -> None:
        """Restore a saved session: the gallery as it was, the Make tab's choices, and the
        design, grown again (from the cache when it holds it)."""
        self.gallery.restore(session.rounds, session.shown)
        self.make.apply(session.make)
        await self.open_design(session.design)

    def open_in_grow(self, recipe: Recipe) -> None:
        """Make a recipe the current design and show it on the Grow tab."""
        self.growing.load_recipe(recipe)
        self.tabs.set_value(self.grow_tab)


class GrowingScreen:
    """Choose a preset, change its size, seed, or physical parameters, and grow it."""

    def __init__(self) -> None:
        self.inputs: dict[str, Any] = {}
        self.progress = Progress()
        self.stop_requested = False
        self.specimen: Specimen | None = None
        self.base = get_preset(DEFAULT_PRESET).recipe

    def build(self) -> None:
        with ui.row().classes("w-full no-wrap items-start gap-8"):
            with ui.column().classes("w-80 shrink-0"):
                self.preset = (
                    ui.select(
                        {preset.id: f"{preset.id}: {preset.title}" for preset in presets()},
                        label="Preset",
                        value=DEFAULT_PRESET,
                        on_change=lambda event: self.load_preset(event.value),
                    )
                    .classes("w-full")
                    .mark("preset")
                )
                self.design = ui.label("").classes("text-caption").mark("design")
                numerics = {field.name: field for field in form_fields(SnowCrystalNumerics)}
                self.stop_radius = field_input(
                    replace(numerics["stop_radius"], label="Tip radius in sites")
                ).mark("stop_radius")
                self.seed = ui.number("Seed", min=0, precision=0).classes("w-full").mark("seed")
                with ui.expansion("Advanced: physical parameters").classes("w-full"):
                    for field in form_fields(SnowCrystalParameters, SYMBOLS):
                        self.inputs[field.name] = field_input(field).mark(f"parameter-{field.name}")
                with ui.row():
                    self.grow_button = ui.button("Grow", on_click=self.grow).mark("grow")
                    self.stop_button = ui.button("Stop", on_click=self.stop, color="negative")
                    self.stop_button.mark("stop").disable()
                    # shown only while growing, since a disabled red button still looks active
                    self.stop_button.set_visibility(False)
                self.bar = ui.linear_progress(value=0.0, show_value=False).props("instant-feedback")
                self.status = ui.label("").mark("status")
            with ui.column().classes("items-center"):
                self.preview = ui.image().classes("w-[512px] h-[512px] bg-black").mark("preview")
                self.summary = ui.label("").mark("summary")
        ui.timer(0.2, self.show_progress)
        self.load_preset(DEFAULT_PRESET)

    def load_preset(self, preset_id: str) -> None:
        """Make a preset's recipe the current design, keeping the look chosen so far."""
        self.load_recipe(replace(get_preset(preset_id).recipe, render=self.base.render))

    def load_recipe(self, recipe: Recipe) -> None:
        """Fill the form with a recipe, which becomes the base of what is grown."""
        self.base = recipe
        model = recipe.model
        self.design.text = f"Design: {recipe.name}"
        self.stop_radius.value = model.numerics.stop_radius
        self.seed.value = model.seed
        for name, value in asdict(model.parameters).items():
            self.inputs[name].value = value

    def recipe(self) -> Recipe:
        """The current design with the form's values; raises ValidationError if one is wrong."""
        parameters = read_form(
            SnowCrystalParameters, {name: element.value for name, element in self.inputs.items()}
        )
        recipe = replace(self.base, model=replace(self.base.model, parameters=parameters))
        return with_changes(
            recipe, seed=int(self.seed.value), stop_radius=int(self.stop_radius.value)
        )

    async def grow(self) -> None:
        try:
            recipe = self.recipe()
        except (ValidationError, TypeError, ValueError) as error:
            ui.notify(error_message(error), type="negative", multi_line=True)
            return
        target = recipe.model.numerics.stop_radius
        self.grow_button.disable()
        self.stop_button.enable()
        self.stop_button.set_visibility(True)
        self.stop_requested = False
        progress = self.progress = Progress(running=True)
        self.status.text = "Growing..."

        def report(step: int, tip_radius: int) -> None:
            progress.step, progress.tip_radius = step, tip_radius
            progress.fraction = min(tip_radius / target, 1.0)
            if self.stop_requested:
                raise Stopped

        try:
            self.specimen = await run.io_bound(grow, recipe, progress=report)
            image = await run.io_bound(_render, self.specimen, PREVIEW_SIZE)
        except Stopped:
            self.status.text = (
                f"Stopped at tip radius {progress.tip_radius} of {target} sites, "
                f"after {progress.step} steps."
            )
            return
        finally:
            progress.running = False
            self.grow_button.enable()
            self.stop_button.disable()
            self.stop_button.set_visibility(False)
        self.preview.set_source(image)
        result = self.specimen.result
        self.status.text = "Grown."
        self.summary.text = (
            f"{self.specimen.name}: tip radius {result.extent:.0f} sites "
            f"after {result.duration} steps"
        )

    def stop(self) -> None:
        """Ask the growth to stop; it does at the end of the chunk of steps it is in."""
        self.stop_requested = True
        self.stop_button.disable()
        self.status.text = "Stopping..."

    def show_progress(self) -> None:
        self.bar.value = self.progress.fraction if self.progress.running else 0.0


class GalleryScreen:
    """Grow variations of the current design, choose favorites, and refine around them,
    over as many rounds as wanted. Every round stays in the history, so an earlier one can
    be shown again, and refined in another direction, without growing anything again."""

    def __init__(self, studio: Studio) -> None:
        self.studio = studio
        self.rounds: list[GalleryRound] = []
        self.shown: GalleryRound | None = None
        self.cards: dict[str, Any] = {}
        self.arrived: list[GalleryEntry] = []
        self.running = False
        self.stop_requested = False

    def build(self) -> None:
        with ui.row().classes("items-end gap-4"):
            self.count = ui.number("Crystals", value=GALLERY_COUNT, min=2, precision=0)
            self.count.mark("count")
            self.spread = ui.number("Spread", value=GALLERY_SPREAD, min=0.0, max=2.0)
            self.spread.classes("w-28")
            self.spread.tooltip(
                "how far the variations stray: each parameter is multiplied by a random "
                "factor between e to the minus spread and e to the spread"
            ).mark("spread")
            self.radius = ui.number(
                "Tip radius in sites", value=GALLERY_RADIUS, min=10, precision=0
            ).mark("gallery_radius")
            self.vary_button = ui.button("Vary the current design", on_click=self.vary)
            self.vary_button.mark("vary")
            self.refine_button = ui.button("Refine around favorites", on_click=self.refine)
            self.refine_button.mark("refine").disable()
            self.stop_button = ui.button("Stop", on_click=self.stop, color="negative")
            self.stop_button.mark("gallery_stop").disable()
            self.stop_button.set_visibility(False)
        self.history = ui.row().classes("items-center gap-1").mark("history")
        self.bar = ui.linear_progress(value=0.0, show_value=False).props("instant-feedback")
        self.status = ui.label("").mark("gallery_status")
        self.grid = ui.grid(columns=4).classes("gap-3").mark("gallery")
        ui.timer(0.2, self.show_arrivals)

    async def vary(self) -> None:
        try:
            design = self.studio.current_recipe()
        except (ValidationError, TypeError, ValueError) as error:
            ui.notify(error_message(error), type="negative", multi_line=True)
            return
        await self.grow_round([design], "the Grow tab")

    async def refine(self) -> None:
        if self.shown is None:
            return
        around = list(self.shown.favorites.values())
        await self.grow_round(around, f"round {self.shown.number}")

    async def grow_round(self, around: list[Recipe], source: str) -> None:
        """Grow a new round of variations, shared out among the designs in around, each of
        which comes first among its own variations and keeps its name. The new crystals are
        named after the round, so names stay short however many rounds there are. Favorites
        belong to the round they were chosen in, so a new round starts with none."""
        count, spread, radius = int(self.count.value), float(self.spread.value), self.radius.value
        shares = [
            count // len(around) + (index < count % len(around)) for index in range(len(around))
        ]
        number = len(self.rounds) + 1
        this_round = GalleryRound(number, source, int(radius), count)
        self.rounds.append(this_round)
        self.show(this_round)
        self.arrived.clear()
        self.running = True
        self.stop_requested = False
        self.update_controls()
        self.status.text = f"Round {number} (from {source}): growing..."
        made = 0

        def check(*_: Any) -> None:
            if self.stop_requested:
                raise Stopped

        try:
            for design, share in zip(around, shares, strict=True):
                if share == 0:
                    continue
                full_steps = design.model.numerics.max_steps
                stem = _stem(design.name)

                def report(
                    position: int,
                    total: int,
                    specimen: Specimen,
                    full_steps: int = full_steps,
                    stem: str = stem,
                ) -> None:
                    nonlocal made
                    # the step cap was for the gallery only: opening or refining a variation
                    # gives it the design's full budget again
                    recipe = _with_max_steps(specimen.recipe, full_steps)
                    if position > 1:
                        made += 1
                        recipe = replace(recipe, name=f"{stem}-r{number}-{made:02d}")
                    picture = _data_uri(_render(specimen, THUMBNAIL_SIZE))
                    self.arrived.append(
                        GalleryEntry(recipe.name, recipe, picture, round(specimen.result.extent))
                    )
                    check()

                sized = with_changes(design, stop_radius=int(radius))
                grown = await run.io_bound(grow, sized, progress=check)
                cap = min(full_steps, STALL_FACTOR * grown.result.duration)
                await run.io_bound(
                    explore,
                    _with_max_steps(sized, cap),
                    count=share,
                    spread=spread,
                    seed=number,
                    progress=report,
                    growth_progress=check,
                )
        except Stopped:
            this_round.stopped = True
        except (ValidationError, ValueError) as error:
            ui.notify(error_message(error), type="negative", multi_line=True)
        finally:
            self.running = False
        self.show_arrivals()
        self.status.text = this_round.summary()
        self.update_controls()

    def stop(self) -> None:
        """Ask the round to stop; the crystals already grown stay in it."""
        self.stop_requested = True
        self.stop_button.disable()
        self.status.text = "Stopping..."

    def restore(self, rounds: list[GalleryRound], shown: int | None) -> None:
        """Replace the history with saved rounds, and show the one that was on display."""
        self.rounds = list(rounds)
        chosen = next((item for item in self.rounds if item.number == shown), None)
        if chosen is None and self.rounds:
            chosen = self.rounds[-1]
        if chosen is None:
            self.shown = None
            self.grid.clear()
            self.cards.clear()
            self.status.text = ""
            self.update_controls()
        else:
            self.show(chosen)

    def show(self, gallery_round: GalleryRound) -> None:
        """Show a round, with its crystals and favorites, without growing anything."""
        self.shown = gallery_round
        self.grid.clear()
        self.cards.clear()
        for entry in gallery_round.entries:
            self.add_card(entry)
        self.status.text = gallery_round.summary()
        self.update_controls()

    def show_arrivals(self) -> None:
        while self.arrived:
            entry = self.arrived.pop(0)
            if self.rounds:
                self.rounds[-1].entries.append(entry)
                if self.shown is self.rounds[-1]:
                    self.add_card(entry)
        growing = self.rounds[-1] if self.rounds else None
        self.bar.value = len(growing.entries) / growing.count if self.running and growing else 0.0

    def add_card(self, entry: GalleryEntry) -> None:
        name, recipe = entry.name, entry.recipe
        assert self.shown is not None
        caption = name
        if entry.reached < self.shown.target:
            caption = f"{name}, stalled at {entry.reached} sites"
        with self.grid:
            card = ui.card().classes("p-1").mark(f"card-{name}")
            with card:
                picture = ui.image(entry.thumbnail).classes("w-[240px] h-[240px] cursor-pointer")
                picture.mark(f"thumbnail-{name}")
                with ui.row().classes("w-full items-center justify-between no-wrap"):
                    ui.label(caption).classes("text-caption").mark(f"caption-{name}")
                    ui.button(
                        icon="open_in_new", on_click=lambda: self.studio.open_in_grow(recipe)
                    ).props("flat dense").tooltip("Open in Grow").mark(f"open-{name}")
        picture.on("click", lambda: self.toggle(name, recipe))
        self.cards[name] = card
        if name in self.shown.favorites:
            card.classes(add=FAVORITE_RING)

    def toggle(self, name: str, recipe: Recipe) -> None:
        """Make a crystal a favorite of the round shown, or no longer one."""
        if self.shown is None or self.running:
            return
        favorites = self.shown.favorites
        if name in favorites:
            del favorites[name]
            self.cards[name].classes(remove=FAVORITE_RING)
        else:
            favorites[name] = recipe
            self.cards[name].classes(add=FAVORITE_RING)
        self.status.text = self.shown.summary()
        self.update_controls()

    def update_controls(self) -> None:
        """Enable what can be done now, and redraw the history of rounds."""
        idle = not self.running
        self.vary_button.set_enabled(idle)
        self.stop_button.set_enabled(self.running and not self.stop_requested)
        self.stop_button.set_visibility(self.running)
        self.refine_button.set_enabled(idle and bool(self.shown and self.shown.favorites))
        self.history.clear()
        if not self.rounds:
            return
        with self.history:
            ui.label("Rounds:").classes("text-caption mr-2")
            for gallery_round in self.rounds:
                button = ui.button(
                    str(gallery_round.number),
                    on_click=lambda gallery_round=gallery_round: self.show(gallery_round),
                ).props("dense" if gallery_round is self.shown else "dense outline")
                button.tooltip(gallery_round.summary()).mark(f"round-{gallery_round.number}")
                button.set_enabled(idle)


LAYER_TYPES = {
    layer.kind: layer
    for layer in (
        MaterialLayer(),
        FrostedLayer(),
        SilhouetteLayer(),
        GlowLayer(),
        ContoursLayer(),
        OutlineLayer(),
        IsochronesLayer(),
    )
}
CUSTOM_COLORS = "custom"


class LookScreen:
    """Choose a named look for the design and adjust it, with a preview of the crystal last
    grown. The canvas size and file output are left to exporting."""

    def __init__(self, studio: Studio) -> None:
        self.studio = studio
        self.inputs: dict[tuple[Any, ...], tuple[str, Any]] = {}
        self.custom_colors: dict[tuple[Any, ...], list[str]] = {}
        self.document: dict[str, Any] = {}
        self.dirty = False
        self.rendering = False
        self.choosing = False

    def build(self) -> None:
        with ui.row().classes("w-full no-wrap items-start gap-8"):
            with ui.column().classes("w-96 shrink-0"):
                self.look = (
                    ui.select(
                        {name: name for name in looks()},
                        label="Look",
                        on_change=lambda event: self.choose(event.value),
                    )
                    .classes("w-full")
                    .mark("look")
                )
                self.problem = ui.label("").classes("text-negative").mark("look_problem")
                self.editor = ui.column().classes("w-full gap-1")
            with ui.column().classes("items-center"):
                self.preview = ui.image().classes("w-[512px] h-[512px] bg-black")
                self.preview.mark("look_preview")
                self.status = ui.label("").mark("look_status")
        ui.timer(0.3, self.refresh)
        self.show_design()

    def show_design(self) -> None:
        """Show the design's look in the editor, and render it again."""
        self.show(self.studio.design_look())

    def choose(self, name: str | None) -> None:
        """Make a named look the design's look."""
        if self.choosing or name is None:
            return
        settings = get_look(name)
        self.studio.set_look(settings)
        self.show(settings)

    def show(self, settings: RenderSettings) -> None:
        self.document = render_settings_to_dict(settings)
        self.inputs.clear()
        self.custom_colors.clear()
        self.editor.clear()
        with self.editor:
            self.section("Background", form_fields(Background), ("background",))
            self.section("View", form_fields(View), ("view",))
            for index, layer in enumerate(self.document["layers"]):
                kind = layer["kind"]
                fields = form_fields(type(LAYER_TYPES[kind]))
                self.section(f"Layer {index + 1}: {kind}", fields, ("layers", index))
            self.section("Post effects", form_fields(Post), ("post",))
        self.name_the_look(settings)
        self.dirty = True

    def name_the_look(self, settings: RenderSettings) -> None:
        """Show the name of the look in the selector, or none once it is changed."""
        named = next((name for name, look in looks().items() if look == settings), None)
        self.choosing = True
        self.look.value = named
        self.choosing = False

    def section(self, title: str, fields: list[FormField], path: tuple[Any, ...]) -> None:
        values = _at(self.document, path)
        with ui.expansion(title).classes("w-full").mark("look-section-" + _key(path)):
            for field in fields:
                if field.kind == "choice" and len(field.choices) == 1:
                    continue  # a fixed value, such as the kind of a layer
                if field.kind == "section":
                    self.section(field.label, list(field.fields), (*path, field.name))
                else:
                    self.add_input(field, (*path, field.name), values[field.name])

    def add_input(self, field: FormField, path: tuple[Any, ...], value: Any) -> None:
        if field.kind == "numbers":
            with ui.row().classes("w-full no-wrap gap-2"):
                for index, item in enumerate(value):
                    element = ui.number(f"{field.label} {index + 1}", value=item)
                    self.register(field, (*path, index), element.classes("w-24"))
            return
        if field.kind == "color":
            element = ui.color_input(field.label, value=value)
        elif field.kind == "palette":
            options = {name: name for name in palettes()}
            if isinstance(value, list):
                self.custom_colors[path] = value
                options[CUSTOM_COLORS] = f"{len(value)} colors of the look"
                value = CUSTOM_COLORS
            element = ui.select(options, label=field.label, value=value)
        else:
            element = field_input(field)
            element.value = value
        self.register(field, path, element.classes("w-full"))

    def register(self, field: FormField, path: tuple[Any, ...], element: Any) -> None:
        element.tooltip(field.description).mark("look-" + _key(path))
        element.on_value_change(self.changed)
        self.inputs[path] = (field.kind, element)

    def changed(self) -> None:
        self.dirty = True

    def read(self) -> RenderSettings:
        """The look in the editor; raises ValidationError if a value is wrong."""
        document = copy.deepcopy(self.document)
        for path, (kind, element) in self.inputs.items():
            value = element.value
            if kind == "palette" and value == CUSTOM_COLORS:
                value = self.custom_colors[path]
            elif kind == "integer" and value is not None:
                value = int(value)
            parent = _at(document, path[:-1])
            parent[path[-1]] = value
        return render_settings_from_dict(document)

    async def refresh(self) -> None:
        """Apply the editor's look to the design and render the preview, once the editor
        has changed and no render is under way."""
        if not self.dirty or self.rendering:
            return
        self.dirty = False
        try:
            settings = self.read()
        except (ValidationError, TypeError, ValueError) as error:
            self.problem.text = error_message(error)
            return
        self.problem.text = ""
        self.studio.set_look(settings)
        self.name_the_look(settings)
        specimen = self.studio.growing.specimen
        if specimen is None:
            self.status.text = "Grow a crystal on the Grow tab to see the look on it."
            return
        self.rendering = True
        self.status.text = "Rendering..."
        try:
            image = await run.io_bound(_render_with, specimen, settings, PREVIEW_SIZE)
        finally:
            self.rendering = False
        self.preview.set_source(image)
        self.status.text = f"{specimen.name} in this look"


DEFAULT_PROCESS = "fdm-0.4mm"
THICKEN_CHOICES = {
    "none": "Leave the width as it is",
    "uniform": "Widen narrow parts evenly",
    "tapered": "Widen older parts more",
}
PART_KINDS = {"flat": "Flat", "relief": "Relief"}
AGE_SCALES = {"steps": "Time since the ice froze", "fraction_grown": "Share of the crystal grown"}
COMPARISON_SIZE = 512


class MakeScreen:
    """Prepare the crystal last grown for a process: the check, the fixes with the area each
    changes, the comparison image, and the part to print."""

    def __init__(self, studio: Studio) -> None:
        self.studio = studio
        self.part: Part | None = None
        self.mesh: Mesh | None = None
        self.busy = False
        # whether recipes saved from the studio carry this tab's choices: once a part has
        # been prepared, or a design opened with a fabrication section
        self.used = False

    def build(self) -> None:
        with ui.row().classes("w-full no-wrap items-start gap-8"):
            with ui.column().classes("w-96 shrink-0"):
                self.process = (
                    ui.select(
                        {item.id: f"{item.id}: {item.title}" for item in processes()},
                        label="Process",
                        value=DEFAULT_PROCESS,
                    )
                    .classes("w-full")
                    .mark("process")
                )
                self.diameter = ui.number("Diameter, tip to tip, in mm", value=90.0, min=1.0)
                self.diameter.classes("w-full").mark("diameter")
                ui.label("Fixes").classes("text-subtitle2 mt-2")
                self.thicken = ui.select(THICKEN_CHOICES, label="Thicken", value="uniform")
                self.thicken.classes("w-full").mark("thicken")
                self.prune, self.prune_mm = _switch_with_value(
                    "Remove narrow spurs shorter than, in mm", 2.0, False, "prune"
                )
                self.frame, self.frame_mm = _switch_with_value(
                    "Ring through the tips, width in mm", 1.6, False, "frame"
                )
                self.loop, self.loop_mm = _switch_with_value(
                    "Hanging loop, hole in mm", 3.0, True, "loop"
                )
                ui.label("Part").classes("text-subtitle2 mt-2")
                self.kind = ui.select(PART_KINDS, label="Kind", value="flat").classes("w-full")
                self.kind.mark("part_kind")
                self.thickness = ui.number("Thickness in mm", value=2.4, min=0.1)
                self.thickness.classes("w-full").mark("thickness")
                with (
                    ui.column()
                    .classes("w-full gap-0")
                    .bind_visibility_from(self.kind, "value", value="relief")
                ):
                    self.age_mm = ui.number("Rise with age, in mm", value=0.6, min=0.0)
                    self.age_mm.classes("w-full").mark("relief_age")
                    self.age_mm.tooltip("the part rises toward its center, where the ice is oldest")
                    self.ridges_mm = ui.number("Rise along the ridges, in mm", value=0.6, min=0.0)
                    self.ridges_mm.classes("w-full").mark("relief_ridges")
                    self.ridges_mm.tooltip("the part rises where the crystal holds the most ice")
                    self.age_by = ui.select(AGE_SCALES, label="Age measured by", value="steps")
                    self.age_by.classes("w-full").mark("relief_age_by")
                    self.age_power = ui.number("Age shape", value=1.0, min=0.05)
                    self.age_power.classes("w-full").mark("relief_age_power").tooltip(
                        "1 rises in proportion to age; above 1 keeps the height to the oldest "
                        "ice; below 1, young ice rises quickly too"
                    )
                self.prepare_button = ui.button("Prepare", on_click=self.prepare)
                self.prepare_button.mark("prepare")
                self.status = ui.label("").mark("make_status")
            with ui.column().classes("items-start gap-2"):
                self.comparison = ui.image().classes("w-[512px] h-[512px] bg-white")
                self.comparison.mark("comparison")
                self.report = ui.label("").classes("whitespace-pre-line").mark("report")
                self.summary = ui.label("").mark("part_summary")

    def settings(self) -> dict[str, Any]:
        """The choices on this tab, by name, as kept in a session."""
        return {name: element.value for name, element in self.choices().items()}

    def apply(self, settings: dict[str, Any]) -> None:
        """Set the choices kept in a session; names this version does not know are ignored."""
        for name, element in self.choices().items():
            if name in settings:
                element.value = settings[name]

    def choices(self) -> dict[str, Any]:
        return {
            "process": self.process,
            "diameter": self.diameter,
            "thicken": self.thicken,
            "prune": self.prune,
            "prune_mm": self.prune_mm,
            "frame": self.frame,
            "frame_mm": self.frame_mm,
            "loop": self.loop,
            "loop_mm": self.loop_mm,
            "kind": self.kind,
            "thickness": self.thickness,
            "relief_age_mm": self.age_mm,
            "relief_ridges_mm": self.ridges_mm,
            "relief_age_by": self.age_by,
            "relief_age_power": self.age_power,
        }

    def file_stem(self) -> str:
        """A name for the part's files: the design, the process, and the size."""
        assert self.part is not None
        relief = "-relief" if self.kind.value == "relief" else ""
        return (
            f"{self.part.original.recipe.get('name', 'part')}-{self.part.process}-"
            f"{self.part.diameter_mm:g}mm{relief}"
        )

    def fabrication(self) -> Fabrication:
        """The choices on this tab as a recipe's fabrication section; raises ValidationError,
        naming the setting, if one is wrong."""
        relief = None
        if self.kind.value == "relief":
            relief = ReliefSettings(
                age_mm=float(self.age_mm.value or 0.0),
                ridges_mm=float(self.ridges_mm.value or 0.0),
                age=self.age_by.value,
                age_power=float(self.age_power.value or 0.0),
            )
        return Fabrication(
            process=self.process.value,
            diameter_mm=float(self.diameter.value or 0.0),
            thicken=self.thicken.value,
            prune_mm=float(self.prune_mm.value) if self.prune.value else None,
            frame_mm=float(self.frame_mm.value) if self.frame.value else None,
            loop_hole_mm=float(self.loop_mm.value) if self.loop.value else None,
            thickness_mm=float(self.thickness.value or 0.0),
            relief=relief,
        )

    def apply_fabrication(self, settings: Fabrication) -> None:
        """Set this tab's choices from a recipe's fabrication section."""
        self.used = True
        self.process.value = settings.process
        self.diameter.value = settings.diameter_mm
        self.thicken.value = settings.thicken
        for switch, number, value in (
            (self.prune, self.prune_mm, settings.prune_mm),
            (self.frame, self.frame_mm, settings.frame_mm),
            (self.loop, self.loop_mm, settings.loop_hole_mm),
        ):
            switch.value = value is not None
            if value is not None:
                number.value = value
        if settings.thickness_mm is not None:
            self.thickness.value = settings.thickness_mm
        self.kind.value = "flat" if settings.relief is None else "relief"
        if settings.relief is not None:
            self.age_mm.value = settings.relief.age_mm
            self.ridges_mm.value = settings.relief.ridges_mm
            self.age_by.value = settings.relief.age
            self.age_power.value = settings.relief.age_power

    async def prepare(self) -> None:
        specimen = self.studio.growing.specimen
        if specimen is None:
            ui.notify("Grow a crystal on the Grow tab first.", type="warning")
            return
        try:
            settings = self.fabrication()
            design = replace(self.studio.current_recipe(), fabrication=settings)
        except (ValidationError, TypeError, ValueError) as error:
            ui.notify(error_message(error), type="negative", multi_line=True)
            return
        self.busy = True
        self.prepare_button.disable()
        self.status.text = f"Preparing {specimen.name} for {settings.process}..."
        try:
            part = await run.io_bound(fabricate, specimen.result, settings, design)
            image = await run.io_bound(part.comparison, COMPARISON_SIZE)
            mesh = await run.io_bound(part.solid)
            measured = await run.io_bound(check_mesh, mesh)
        except (ValidationError, TypeError, ValueError) as error:
            ui.notify(error_message(error), type="negative", multi_line=True)
            self.status.text = ""
            return
        finally:
            self.busy = False
            self.prepare_button.enable()
        self.used = True
        self.part, self.mesh = part, mesh
        self.comparison.set_source(image)
        self.report.text = part.report()
        width, depth, height = measured.size_mm
        closed = "closed" if measured.closed else "not closed: it cannot be exported"
        self.summary.text = (
            f"{PART_KINDS[self.kind.value]} part: {width:.1f} x {depth:.1f} x {height:.1f} mm, "
            f"{measured.volume_mm3:.0f} cubic mm, {measured.triangles} triangles, {closed}"
        )
        verdict = "can be made" if part.after.passed else "cannot be made as it is"
        self.status.text = (
            f"{specimen.name} for {settings.process} at {settings.diameter_mm:g} mm: {verdict}."
        )


IMAGE_FORMATS = {"png": "PNG", "tif": "TIFF"}
BIT_DEPTHS = {8: "8 bits per channel", 16: "16 bits per channel"}
OPENABLE = ".toml,.json,.png,.tif,.tiff"


class ExportScreen:
    """Download the recipe, the image, the files for making, and the whole session; open a
    recipe, an image saved by naturans, or a session. Files go to the browser's downloads."""

    def __init__(self, studio: Studio) -> None:
        self.studio = studio

    def build(self) -> None:
        with ui.row().classes("w-full items-start gap-16"):
            with ui.column().classes("w-96 gap-3"):
                ui.label("Design").classes("text-subtitle2")
                ui.button("Download the recipe", on_click=self.download_recipe).mark(
                    "download_recipe"
                )
                ui.button("Download the session", on_click=self.download_session).mark(
                    "download_session"
                ).tooltip("the design, its look, the Make tab's choices, and every gallery round")
                ui.label(
                    "Open a recipe (.toml, .json), an image saved by naturans (.png, .tif), "
                    "or a session"
                ).classes("text-caption mt-4")
                self.upload = ui.upload(
                    label="Choose a file to open", on_upload=self.opened, auto_upload=True
                )
                self.upload.props(f"accept={OPENABLE}").classes("w-full").mark("open")
            with ui.column().classes("w-96 gap-3"):
                ui.label("Image").classes("text-subtitle2")
                self.size = ui.number("Size in pixels", value=2048, min=16, precision=0)
                self.size.classes("w-full").mark("image_size")
                self.format = ui.select(IMAGE_FORMATS, label="Format", value="png")
                self.format.classes("w-full").mark("image_format")
                self.bits = ui.select(BIT_DEPTHS, label="Depth", value=8)
                self.bits.classes("w-full").mark("image_bits")
                ui.button("Download the image", on_click=self.download_image).mark("download_image")
                ui.label("Files for making").classes("text-subtitle2 mt-4")
                ui.label("From the part prepared on the Make tab").classes("text-caption")
                with ui.row().classes("gap-2"):
                    for suffix in ("svg", "dxf", "3mf", "stl"):
                        ui.button(
                            suffix.upper(),
                            on_click=lambda suffix=suffix: self.download_part(suffix),
                        ).mark(f"download_{suffix}")
                self.status = ui.label("").mark("export_status")

    def grown(self) -> Specimen | None:
        """The crystal last grown, if it is the design on the Grow tab; files exported from
        anything else would carry a recipe that does not make them."""
        specimen = self.studio.growing.specimen
        try:
            design = self.studio.current_recipe()
        except (ValidationError, TypeError, ValueError) as error:
            ui.notify(error_message(error), type="negative", multi_line=True)
            return None
        if specimen is None or specimen.recipe.model != design.model:
            ui.notify("Grow the design on the Grow tab first.", type="warning")
            return None
        return specimen

    def download_recipe(self) -> None:
        try:
            recipe = self.studio.current_recipe()
        except (ValidationError, TypeError, ValueError) as error:
            ui.notify(error_message(error), type="negative", multi_line=True)
            return
        if self.studio.make.used:
            try:
                recipe = replace(recipe, fabrication=self.studio.make.fabrication())
            except (ValidationError, TypeError, ValueError) as error:
                ui.notify(error_message(error), type="negative", multi_line=True)
                return
        data = tomli_w.dumps(recipe_to_dict(recipe)).encode("utf-8")
        ui.download.content(data, f"{recipe.name}.toml", "application/toml")
        self.status.text = f"Downloaded {recipe.name}.toml"

    def download_session(self) -> None:
        try:
            session = self.studio.session()
        except (ValidationError, TypeError, ValueError) as error:
            ui.notify(error_message(error), type="negative", multi_line=True)
            return
        name = f"{session.design.name}{SESSION_SUFFIX}"
        ui.download.content(session_to_bytes(session), name, "application/json")
        self.status.text = f"Downloaded {name}"

    async def download_image(self) -> None:
        specimen = self.grown()
        if specimen is None:
            return
        look = self.studio.design_look()
        settings = replace(
            look,
            size=int(self.size.value),
            output=replace(look.output, bit_depth=int(self.bits.value)),
        )
        name = f"{specimen.name}.{self.format.value}"
        self.status.text = f"Rendering {name}..."
        data = await run.io_bound(_image_bytes, specimen, settings, name)
        ui.download.content(data, name)
        self.status.text = f"Downloaded {name}"

    async def download_part(self, suffix: str) -> None:
        make = self.studio.make
        specimen = self.grown()
        if specimen is None:
            return
        if make.part is None or make.mesh is None:
            ui.notify("Prepare a part on the Make tab first.", type="warning")
            return
        if result_hash(make.part.result) != result_hash(specimen.result):
            ui.notify(
                "The part was prepared from another crystal; prepare it again.", type="warning"
            )
            return
        name = f"{make.file_stem()}.{suffix}"
        files = await run.io_bound(_part_files, make.part, make.mesh, name)
        for file_name, data in files:
            ui.download.content(data, file_name)
        self.status.text = "Downloaded " + " and ".join(file_name for file_name, _ in files)

    async def opened(self, event: Any) -> None:
        """Open an uploaded recipe, image, or session."""
        name = event.file.name
        data = await event.file.read()
        self.upload.reset()
        try:
            if name.endswith(".json") and is_session(_json_or_none(data)):
                await self.studio.open_session(session_from_bytes(data))
            else:
                recipe = await run.io_bound(_recipe_in, name, data)
                await self.studio.open_design(recipe)
        except (ValidationError, TypeError, ValueError, OSError) as error:
            ui.notify(f"{name}: {error_message(error)}", type="negative", multi_line=True)
            return
        self.status.text = f"Opened {name}"


def field_input(field: FormField) -> Any:
    """An input for a generated field, with the field's description as its tooltip."""
    if field.kind in ("number", "integer"):
        element = ui.number(
            field.label,
            min=field.minimum,
            max=field.maximum,
            precision=0 if field.kind == "integer" else None,
        )
    elif field.kind == "choice":
        element = ui.select(list(field.choices), label=field.label)
    elif field.kind == "switch":
        element = ui.switch(field.label)
    else:
        element = ui.input(field.label)
    element.classes("w-full").tooltip(field.description)
    return element


def error_message(error: Exception) -> str:
    """One line per problem, naming the field, from a validation error or another error."""
    if isinstance(error, ValidationError):
        return "\n".join(
            f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}"
            for problem in error.errors()
        )
    return str(error)


def _with_max_steps(recipe: Recipe, max_steps: int) -> Recipe:
    numerics = replace(recipe.model.numerics, max_steps=max_steps)
    return replace(recipe, model=replace(recipe.model, numerics=numerics))


def _stem(name: str) -> str:
    """A design's name without the round suffixes the gallery gives its variations."""
    return re.sub(r"(-r\d+-\d+)+$", "", name)


def _data_uri(image: Image.Image) -> str:
    """A PNG data URI, the compact form in which the gallery keeps its thumbnails."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _switch_with_value(label: str, value: float, on: bool, name: str) -> tuple[Any, Any]:
    """A switch that turns a fix on, and the number it takes, shown only while it is on."""
    with ui.row().classes("w-full no-wrap items-center"):
        switch = ui.switch(value=on).mark(name)
        number = ui.number(label, value=value, min=0.0).classes("grow").mark(f"{name}_mm")
        number.bind_enabled_from(switch, "value")
    return switch, number


def _image_bytes(specimen: Specimen, settings: RenderSettings, name: str) -> bytes:
    """The image as saved by naturans, with its recipe and provenance embedded."""
    with tempfile.TemporaryDirectory() as folder:
        return specimen.render(settings).save(Path(folder) / name).read_bytes()


def _part_files(part: Part, mesh: Mesh, name: str) -> list[tuple[str, bytes]]:
    """The file for a part, and its sidecar recipe when the format cannot hold one."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        if path.suffix in (".svg", ".dxf"):
            part.prepared.save(path)
        else:
            mesh.save(path)
        written = [path, sidecar_path(path)]
        return [(item.name, item.read_bytes()) for item in written if item.is_file()]


def _recipe_in(name: str, data: bytes) -> Recipe:
    """The recipe in an uploaded recipe file or image saved by naturans."""
    suffix = Path(name).suffix.lower()
    if suffix not in (".toml", ".json", *IMAGE_SUFFIXES):
        raise ValueError("the studio opens .toml and .json recipes, .png and .tif images")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"opened{suffix}"
        path.write_bytes(data)
        if suffix in IMAGE_SUFFIXES:
            return read_image_recipe(path)
        return load_recipe(path)


def _json_or_none(data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def _at(document: Any, path: tuple[Any, ...]) -> Any:
    for part in path:
        document = document[part]
    return document


def _key(path: tuple[Any, ...]) -> str:
    return "-".join(str(part) for part in path)


def _render_with(specimen: Specimen, settings: RenderSettings, size: int) -> Image.Image:
    return specimen.render(settings, size=size).image()


def _render(specimen: Specimen, size: int) -> Image.Image:
    return specimen.render(size=size).image()
