"""The studio's screens, built with NiceGUI.

root builds the page for each visitor, with its own state. Growing runs in a thread, which
the kernels allow without freezing the page, and reports its progress as the tip radius
reached so far.
"""

from dataclasses import asdict, dataclass, replace
from typing import Any

from nicegui import run, ui
from pydantic import ValidationError

from naturans.api import Specimen, grow, with_changes
from naturans.explore import SYMBOLS
from naturans.presets import get_preset, presets
from naturans.recipe import Recipe, SnowCrystalNumerics, SnowCrystalParameters
from naturans.studio.forms import FormField, form_fields, read_form

DEFAULT_PRESET = "lace"
PREVIEW_SIZE = 512


def root() -> None:
    """The studio page."""
    GrowingScreen().build()


@dataclass
class Progress:
    """Written by the growing thread, read by the page's timer."""

    fraction: float = 0.0
    running: bool = False


class GrowingScreen:
    """Choose a preset, change its size, seed, or physical parameters, and grow it."""

    def __init__(self) -> None:
        self.inputs: dict[str, Any] = {}
        self.progress = Progress()
        self.specimen: Specimen | None = None

    def build(self) -> None:
        with ui.header().classes("items-center"):
            ui.label("naturans studio").classes("text-h6")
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
                numerics = {field.name: field for field in form_fields(SnowCrystalNumerics)}
                self.stop_radius = self.field_input(
                    replace(numerics["stop_radius"], label="Tip radius in sites")
                ).mark("stop_radius")
                self.seed = ui.number("Seed", min=0, precision=0).classes("w-full").mark("seed")
                with ui.expansion("Advanced: physical parameters").classes("w-full"):
                    for field in form_fields(SnowCrystalParameters, SYMBOLS):
                        self.inputs[field.name] = self.field_input(field).mark(
                            f"parameter-{field.name}"
                        )
                self.grow_button = ui.button("Grow", on_click=self.grow).mark("grow")
                self.bar = ui.linear_progress(value=0.0, show_value=False).props("instant-feedback")
                self.status = ui.label("").mark("status")
            with ui.column().classes("items-center"):
                self.preview = ui.image().classes("w-[512px] h-[512px] bg-black").mark("preview")
                self.summary = ui.label("").mark("summary")
        ui.timer(0.2, self.show_progress)
        self.load_preset(DEFAULT_PRESET)

    def field_input(self, field: FormField) -> Any:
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

    def load_preset(self, preset_id: str) -> None:
        """Fill the form with a preset's recipe."""
        model = get_preset(preset_id).recipe.model
        self.stop_radius.value = model.numerics.stop_radius
        self.seed.value = model.seed
        for name, value in asdict(model.parameters).items():
            self.inputs[name].value = value

    def recipe(self) -> Recipe:
        """The preset's recipe with the form's values; raises ValidationError if one is wrong."""
        base = get_preset(self.preset.value).recipe
        parameters = read_form(
            SnowCrystalParameters, {name: element.value for name, element in self.inputs.items()}
        )
        recipe = replace(base, model=replace(base.model, parameters=parameters))
        return with_changes(
            recipe, seed=int(self.seed.value), stop_radius=int(self.stop_radius.value)
        )

    async def grow(self) -> None:
        try:
            recipe = self.recipe()
        except (ValidationError, TypeError, ValueError) as error:
            ui.notify(_message(error), type="negative", multi_line=True)
            return
        target = recipe.model.numerics.stop_radius
        self.grow_button.disable()
        self.progress = Progress(running=True)
        self.status.text = "Growing..."

        def report(step: int, tip_radius: int) -> None:
            self.progress.fraction = min(tip_radius / target, 1.0)

        try:
            self.specimen = await run.io_bound(grow, recipe, progress=report)
            image = await run.io_bound(_preview, self.specimen)
        finally:
            self.progress.running = False
            self.grow_button.enable()
        self.preview.set_source(image)
        result = self.specimen.result
        self.status.text = "Grown."
        self.summary.text = (
            f"{self.specimen.name}: tip radius {result.extent:.0f} sites "
            f"after {result.duration} steps"
        )

    def show_progress(self) -> None:
        self.bar.value = self.progress.fraction if self.progress.running else 0.0


def _preview(specimen: Specimen):
    return specimen.render(size=PREVIEW_SIZE).image()


def _message(error: Exception) -> str:
    """One line per problem, naming the field, from a validation error or another error."""
    if isinstance(error, ValidationError):
        return "\n".join(
            f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}"
            for problem in error.errors()
        )
    return str(error)
