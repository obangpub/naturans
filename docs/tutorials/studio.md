# Your first design in the studio

This tutorial makes a snow crystal design in naturans studio, without writing any code, and takes it to two finished files: an image you can print, and an ornament 90 mm across for a 3D printer. It takes about fifteen minutes. If naturans is not installed yet, start with [installing naturans](../install.md).

Open the studio:

```bash
naturans studio
```

It opens in your web browser. The tabs across the top are the steps of this tutorial: Grow, Gallery, Look, Make, and Export. Pointing at a physical parameter or a look setting shows what it does.

## Grow a crystal

![The Grow tab, with fern-star grown to a tip radius of 122 sites](../_static/studio-grow.png)

A crystal grows outward from a single frozen cell, cell by cell, until its farthest tip reaches the tip radius. The presets are parameter sets from the paper that introduced the model, and variations of them made for naturans.

1. Under **Preset**, choose **fern-star**.
2. Set **Tip radius in sites** to **122**. At this size, the branches come out wide enough for a 3D printer when the ornament is 90 mm across, which matters later in the Make tab.
3. Press **Grow**.

The crystal appears after a second or two. **Advanced: physical parameters** opens the parameters of the model itself; you can leave them as they are. If a growth takes too long, **Stop** ends it.

## Find a variation you like

![The Gallery tab, with twelve variations of fern-star and two favorites](../_static/studio-gallery.png)

The gallery grows variations of the current design, each with its parameters changed a little at random, so you can choose by eye.

1. Open the **Gallery** tab and press **Vary the current design**. Twelve crystals appear one after another, the design itself first.
2. Click the crystals you like best. They get a blue frame: these are your favorites.
3. Press **Refine around favorites** for a new round of variations of your favorites.

Every round stays under **Rounds**, so you can go back to an earlier one and refine it in another direction. **Spread** sets how far the variations stray; a smaller spread gives closer variations. A crystal marked "stalled" stopped growing before it reached the gallery's size; it is shown where it stopped.

When one crystal is the one, press the arrow icon beside its name: it becomes the current design, on the Grow tab. Gallery crystals are grown smaller, at a tip radius of 100 sites, to be quick, and the Grow tab takes that size with the design; set **Tip radius in sites** back to **122** and press **Grow**. A crystal grown larger develops more side branches, so look at it again before going on.

## Choose a look

![The Look tab, with fern-star in the frosted-glass look](../_static/studio-look.png)

1. Open the **Look** tab. It shows the crystal you last grew.
2. Under **Look**, try each of the four looks: dark-field ice, frosted glass, ink line, and paper cut.

The sections below the choice hold every setting of the look: the background, the placement of the crystal, each layer, and the effects applied last. Change any of them, and the preview follows. The look belongs to the design, so the Grow tab and the gallery show it too.

## Save a print-quality image

1. Open the **Export** tab.
2. Set **Size in pixels** to the size you need. For a print, 300 pixels per inch is a good rule: 4096 pixels gives a print about 35 cm across.
3. Choose **PNG**, or **TIFF** for printing services that ask for it, and press **Download the image**.

The image goes to your browser's downloads folder. It carries its recipe, so the studio, or naturans in Python, can grow the same crystal and make the same image again from the file alone.

## Prepare the ornament

![The Make tab, with fern-star prepared for FDM printing at 90 mm with a hanging loop](../_static/studio-make.png)

Every crystal has branches that taper to nothing and side branches held on by narrow necks, and a printer cannot make a wall much narrower than twice its nozzle. The Make tab checks whether a process can make the design at your size, and fixes what it cannot.

1. Open the **Make** tab. **Process** is set to **fdm-0.4mm**, a desktop 3D printer with a 0.4 mm nozzle, and **Diameter** to **90** mm.
2. Leave **Hanging loop** on, with a 3 mm hole for a thread or ribbon.
3. Press **Prepare**.

The report on the right shows the check before and after, and every change with the area it added. At a tip radius of 122 sites, fern-star can be made as it is, so the only change is the loop, drawn in red. A larger crystal has narrower branches at the same diameter: try **Prepare** after growing fern-star at 200 sites, and the report shows how much the branches had to be widened.

Under **Part**, **Flat** makes an ornament of even thickness; **Relief** raises the crystal on top, toward the center, where the ice is oldest, and along the ridges of the branches; **Rise with age** and **Rise along the ridges** set how much of each. The line under the report gives the part's size and confirms that it is closed, so a slicer can print it.

## Save the files for making

![The Export tab](../_static/studio-export.png)

On the **Export** tab, under **Files for making**:

- **3MF** for a 3D printer: open it in your slicer (PrusaSlicer, Bambu Studio, OrcaSlicer, or Cura). It is in millimeters, so it needs no scaling. Place it on the build plate if the slicer does not, then slice it.
- **SVG** or **DXF** for a laser cutter: the outline, in millimeters, as red cut lines.

## Keep your work

**Download the recipe** saves the design, with its look and, once you have prepared a part, the choices on the Make tab, as a small text file. **Download the session** saves everything: the design, the choices on the Make tab, and every gallery round with its favorites. To come back to either, open the Export tab and choose the file under **Choose a file to open**; the studio grows the design again and puts everything back as it was. A recipe from the studio also works in Python and on the command line: `nat.grow("fern-star.toml")` grows the same crystal, and `naturans fabricate fern-star.toml fern-star.3mf` makes the same ornament file.
