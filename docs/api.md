# Python API

`import naturans as nat` gives the functions and classes below. The modules they come from hold the lower-level pieces: the simulation (`naturans.simulation`), results (`naturans.results`), recipes (`naturans.recipe`), looks (`naturans.look`), the renderer (`naturans.render`), the cache (`naturans.cache`), and the measures (`naturans.descriptors`).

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

## Presets, recipes, and looks

```{eval-rst}
.. autofunction:: naturans.presets
.. autofunction:: naturans.get_preset
.. autoclass:: naturans.Preset
.. autoclass:: naturans.Recipe
.. autofunction:: naturans.load_recipe
.. autofunction:: naturans.save_recipe
.. autofunction:: naturans.looks
.. autofunction:: naturans.get_look
.. autofunction:: naturans.palettes
.. autoclass:: naturans.RenderSettings
.. autofunction:: naturans.load_render_settings
.. autofunction:: naturans.save_render_settings
```
