# Python API

`import naturans as nat` gives the functions and classes below. Three steps cover most work: `nat.grow` grows a preset or a recipe; the specimen's `render` and the rendering's `save` make an image; and `nat.explore`, `nat.sweep`, and `nat.describe` find and compare designs. The lower-level pieces live in `naturans.simulation`, `naturans.results`, `naturans.recipe`, `naturans.look`, `naturans.render`, `naturans.cache`, and `naturans.descriptors`.

## Growing and loading

```{eval-rst}
.. autofunction:: naturans.grow
.. autofunction:: naturans.load
.. autofunction:: naturans.provenance
.. autoclass:: naturans.Specimen
   :members: render, save, name
.. autoclass:: naturans.Rendering
   :members: image, save
```

## Exploring

```{eval-rst}
.. autofunction:: naturans.explore
.. autofunction:: naturans.sweep
.. autoclass:: naturans.Sweep
   :members: at
.. autofunction:: naturans.describe
.. autoclass:: naturans.Descriptors
```

## Making things

```{eval-rst}
.. autoclass:: naturans.Shape2D
   :members: save, area_mm2, size_mm
.. autofunction:: naturans.fabricate
.. autofunction:: naturans.fit
.. autoclass:: naturans.Fit
.. autofunction:: naturans.processes
.. autofunction:: naturans.get_process
.. autoclass:: naturans.Process
.. autoclass:: naturans.FabricationCheck
.. autoclass:: naturans.Part
   :members: report, save, solid, save_comparison, comparison, mesh, relief
.. autoclass:: naturans.Mesh
   :members: save
.. autofunction:: naturans.extrude
.. autofunction:: naturans.relief
.. autofunction:: naturans.engraving
.. autoclass:: naturans.Engraving
   :members: save, size_mm
.. autofunction:: naturans.check_mesh
.. autoclass:: naturans.MeshCheck
```

## Presets, recipes, and looks

```{eval-rst}
.. autofunction:: naturans.presets
.. autofunction:: naturans.get_preset
.. autoclass:: naturans.Preset
.. autoclass:: naturans.Recipe
.. autoclass:: naturans.Fabrication
.. autoclass:: naturans.ReliefSettings
.. autofunction:: naturans.load_recipe
.. autofunction:: naturans.save_recipe
.. autofunction:: naturans.looks
.. autofunction:: naturans.get_look
.. autofunction:: naturans.palettes
.. autoclass:: naturans.RenderSettings
.. autofunction:: naturans.load_render_settings
.. autofunction:: naturans.save_render_settings
```
