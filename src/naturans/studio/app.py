"""The studio's screens, built with NiceGUI.

root builds the page for each visitor, with its own state: the design being worked on, which
the Grow tab edits and the Gallery tab varies. Growing runs in threads, which the kernels
allow without freezing the page; results are handed to the page through lists that a timer
on the page drains, so that interface elements are only changed by the page itself.
"""

from dataclasses import asdict, dataclass, replace
from typing import Any

from nicegui import run, ui
from PIL import Image
from pydantic import ValidationError

from naturans.api import Specimen, explore, grow, with_changes
from naturans.explore import SYMBOLS
from naturans.presets import get_preset, presets
from naturans.recipe import Recipe, SnowCrystalNumerics, SnowCrystalParameters
from naturans.studio.forms import FormField, form_fields, read_form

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

    def build(self) -> None:
        with ui.header().classes("items-center"):
            ui.label("naturans studio").classes("text-h6")
        with ui.tabs() as self.tabs:
            self.grow_tab = ui.tab("Grow").mark("tab-grow")
            self.gallery_tab = ui.tab("Gallery").mark("tab-gallery")
        with ui.tab_panels(self.tabs, value=self.grow_tab).classes("w-full"):
            with ui.tab_panel(self.grow_tab):
                self.growing.build()
            with ui.tab_panel(self.gallery_tab):
                self.gallery.build()

    def current_recipe(self) -> Recipe:
        return self.growing.recipe()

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
                self.bar = ui.linear_progress(value=0.0, show_value=False).props("instant-feedback")
                self.status = ui.label("").mark("status")
            with ui.column().classes("items-center"):
                self.preview = ui.image().classes("w-[512px] h-[512px] bg-black").mark("preview")
                self.summary = ui.label("").mark("summary")
        ui.timer(0.2, self.show_progress)
        self.load_preset(DEFAULT_PRESET)

    def load_preset(self, preset_id: str) -> None:
        """Make a preset's recipe the current design."""
        self.load_recipe(get_preset(preset_id).recipe)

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
    """Grow variations of the current design, choose favorites, and refine around them."""

    def __init__(self, studio: Studio) -> None:
        self.studio = studio
        self.favorites: dict[str, Recipe] = {}
        self.cards: dict[str, Any] = {}
        self.arrived: list[tuple[Specimen, Recipe, Image.Image]] = []
        self.round = 0
        self.stalled = 0
        self.target = GALLERY_RADIUS
        self.expected = 1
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
        self.favorites.clear()
        await self.grow_round([design])

    async def refine(self) -> None:
        await self.grow_round(list(self.favorites.values()))

    async def grow_round(self, around: list[Recipe]) -> None:
        """Grow a round of variations, shared out among the designs in around, each of
        which comes first among its own variations."""
        count, spread, radius = int(self.count.value), float(self.spread.value), self.radius.value
        shares = [
            count // len(around) + (index < count % len(around)) for index in range(len(around))
        ]
        self.round += 1
        self.grid.clear()
        self.cards.clear()
        self.arrived.clear()
        self.stalled = 0
        self.target = int(radius)
        self.expected = count
        self.running = True
        self.stop_requested = False
        self.vary_button.disable()
        self.refine_button.disable()
        self.stop_button.enable()
        self.status.text = f"Round {self.round}: growing..."

        def check(*_: Any) -> None:
            if self.stop_requested:
                raise Stopped

        try:
            for design, share in zip(around, shares, strict=True):
                if share == 0:
                    continue
                full_steps = design.model.numerics.max_steps

                def report(
                    number: int, total: int, specimen: Specimen, full_steps: int = full_steps
                ) -> None:
                    # the step cap was for the gallery only: opening or refining a variation
                    # gives it the design's full budget again
                    recipe = _with_max_steps(specimen.recipe, full_steps)
                    self.arrived.append((specimen, recipe, _render(specimen, THUMBNAIL_SIZE)))
                    check()

                sized = with_changes(design, stop_radius=int(radius))
                grown = await run.io_bound(grow, sized, progress=check)
                cap = min(full_steps, STALL_FACTOR * grown.result.duration)
                await run.io_bound(
                    explore,
                    _with_max_steps(sized, cap),
                    count=share,
                    spread=spread,
                    seed=self.round,
                    progress=report,
                    growth_progress=check,
                )
        except Stopped:
            pass
        except (ValidationError, ValueError) as error:
            ui.notify(error_message(error), type="negative", multi_line=True)
        finally:
            self.running = False
            self.vary_button.enable()
            self.stop_button.disable()
        self.show_arrivals()
        stalled = f", {self.stalled} stalled" if self.stalled else ""
        if self.stop_requested:
            self.status.text = (
                f"Round {self.round}: stopped after {len(self.cards)} of {count} crystals{stalled}"
            )
        else:
            self.status.text = f"Round {self.round}: {len(self.cards)} crystals{stalled}"
        self.update_refine()

    def stop(self) -> None:
        """Ask the round to stop; the crystals already grown stay in the gallery."""
        self.stop_requested = True
        self.stop_button.disable()
        self.status.text = f"Round {self.round}: stopping..."

    def show_arrivals(self) -> None:
        while self.arrived:
            self.add_card(*self.arrived.pop(0))
        self.bar.value = len(self.cards) / self.expected if self.running else 0.0

    def add_card(self, specimen: Specimen, recipe: Recipe, image: Image.Image) -> None:
        name = specimen.name
        reached = specimen.result.extent
        caption = name
        if reached < self.target:
            self.stalled += 1
            caption = f"{name}, stalled at {reached:.0f} sites"
        with self.grid:
            card = ui.card().classes("p-1").mark(f"card-{name}")
            with card:
                picture = ui.image(image).classes("w-[240px] h-[240px] cursor-pointer")
                picture.mark(f"thumbnail-{name}")
                with ui.row().classes("w-full items-center justify-between no-wrap"):
                    ui.label(caption).classes("text-caption").mark(f"caption-{name}")
                    ui.button(
                        icon="open_in_new", on_click=lambda: self.studio.open_in_grow(recipe)
                    ).props("flat dense").tooltip("Open in Grow").mark(f"open-{name}")
        picture.on("click", lambda: self.toggle(name, recipe))
        self.cards[name] = card
        if name in self.favorites:
            card.classes(add=FAVORITE_RING)

    def toggle(self, name: str, recipe: Recipe) -> None:
        """Make a crystal a favorite, or no longer one."""
        if name in self.favorites:
            del self.favorites[name]
            self.cards[name].classes(remove=FAVORITE_RING)
        else:
            self.favorites[name] = recipe
            self.cards[name].classes(add=FAVORITE_RING)
        chosen = len(self.favorites)
        self.status.text = (
            f"Round {self.round}: {chosen} favorite{'' if chosen == 1 else 's'} of "
            f"{len(self.cards)} crystals"
        )
        self.update_refine()

    def update_refine(self) -> None:
        if self.favorites and not self.running:
            self.refine_button.enable()
        else:
            self.refine_button.disable()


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


def _render(specimen: Specimen, size: int) -> Image.Image:
    return specimen.render(size=size).image()
