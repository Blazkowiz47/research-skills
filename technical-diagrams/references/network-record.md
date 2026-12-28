# Detailed network figures

One record describes one configuration. The default renderer draws a centered
vertical column of translucent network layers. Names and shapes sit on the left,
operation details on the right. The selected block is expanded below the output
using the same layout. Additional paths, a key and source notes follow. Keep the
editable figure and its record together.

## Start from the closest example

- [ConvNeXt-Tiny](../assets/examples/convnext.json) shows changes of resolution,
  3, 3, 9 and 3 separate blocks, the stem kernels and a residual block.
- [Distilled DeiT-Tiny](../assets/examples/deit.json) shows twelve transformer
  blocks, special tokens, both shortcuts and a training-only teacher.

Set `skill` to the directory containing this skill's SKILL.md and `out` to
a fresh directory outside the skill. The helper writes `.svg` and `.png` at the
given base path. Render and inspect the closer example, then draw the new model.

```sh
python3 "$skill/scripts/render_network.py" "$skill/assets/examples/deit.json" "$out/reference"
python3 "$skill/scripts/render_network.py" "$out/model.json" "$out/model"
```

Use an existing Python 3.9+ and Chrome, Chromium or Edge. Set `CHROME` to the
executable if needed. The helper uses an isolated local profile and no Python
packages. The default width is 1020. Use `--scale 2` for a denser PNG. For a
responsive page, `--width 680` or `--width 360` reflows labels and stacks.
Check all three with `--check` in place of the output path. It also accepts
an array of records. For an existing browser page, load [network.js](../scripts/network.js),
call `validateNetwork(record)`, mount `drawNetwork(record.name, record, width)`
and call `checkLayout(svg)` at native size. Use the same renderer across a series.

If custom SVG is needed, preserve the same top-down composition unless another
layout was requested. Show three translucent faces, sheets for channels or
tokens, gridded filters, numbered blocks with a count bracket and a linked
enlargement with skip paths. Keep supporting text outside the central path.

## Describe the model

Choose one variant, input and train or inference path. Trace the actual
source, including defaults and configuration overrides. Work out the shapes
and counts before drawing. A proposal can use symbols and explicit assumptions.
A method or diagnostic may need just the relevant path and measurement.

Write UTF-8 JSON using the chosen example. Replace its facts and sources.
The following fields describe the record.

- `name` and `variant` identify the network, configuration and input.
  Set `whole: true` only for a verified complete path from input to readout.
  Otherwise omit it. State what the path covers.
- `stages` lists `[type, label, output shape, operation details, repeat count]`
  in execution order. Preserve the model's actual axis order. Use the × character
  and include B for batch size when tracing batched tensors, e.g. B×3×384×384
  or B×1029×192. Define B once.
  A single convolution or patch projection can append a sixth field such as
  `{"kernel": 4, "stride": 4}` for a square filter badge. Omit unknown stride.
  For multiple or asymmetric kernels put the exact settings in the details.
  Use compact labels. Write widths like `192→768→192`, head counts like
  `3 heads`, and token counts like `196 patches + 1 class + 1 distillation`.
- Count **consecutive uses** only. Heads, channels and parallel branches do
  not increase this count. Show different stages separately. Identify shared
  weights. Long stacks elide the middle while keeping end indices and count.
- `focus` is the zero-based index into stages. `detail` names the exact
  block being enlarged. `ops` lists `[type, label, specifics]` for that block.
  Include the block input for residuals. The guide typically used 4–13 stages
  and 4–11 operations. Split an overloaded view before shrinking the text.
- Both lists use `image`, `conv`, `tokens`, `attn`, `mlp`, `norm`, `pool`,
  `route`, `add`, `head`, `measure` or `other`. Reserve `add` for a real sum.
- Consecutive operations already have data arrows. `edges` lists additional
  `[from, to, kind]` using zero-based **operation** indices. Use `[]` for
  a chain, `skip` to an add, `data` for a forward side input, `control`
  for a decision or weight, and `loop` for a return to an earlier operation.
  An adjacent control replaces the default arrow. If one operation reads a
  side input independently of the preceding row, omit that default arrow with
  `"breakBefore": [4]` and supply `[2, 4, "data"]` in edges. Here both
  rows 3 and 4 read row 2. Identify the carried values.
  Use the same notation with optional `stageEdges` and `stageBreakBefore`
  for the main path, indexed into `stages`. For example,
  `"stageEdges": [[7, 2, "loop"]]` draws a return from stage 7 to stage 2. Label the
  state and the rounds that use it in the corresponding stage details.
  Use `branches` with `title`, `text` and `lanes` of `[lane title, stages]`
  for parallel paths as in DeiT. If the implicit arrows are wrong, regroup
  the operations or adapt the SVG to show the real graph.
- `note` states the important qualification, such as a difference between
  the paper and released code. Use `sources` for short file or section labels,
  `paper` for the source URL, `refs` for physical PDF `[page, label]` pairs
  and `code` for official `[URL, label]` pairs as applicable. Keep links and
  optional `summary` in the record and accompanying prose, outside the artwork.

## Review before delivery

Follow the central arrows from input to output with the labels covered.
Check that the names and shapes on the left align with the operation notes
on the right, including at narrow widths. Trace the result against the source.
Recompute one transition, count the numbered layers and special tokens, and
follow each skip, loop and control to its destination. Check that the expansion
matches its highlighted stage and that the legend matches the marks. Look at the PNG at its
display size beside the reference. The helper catches malformed records,
out-of-bounds geometry and text collisions. It cannot judge the graph,
readability or factual accuracy. Correct the record and render again.

For an explanatory summary, use the guide's short paragraph as a model
(roughly 45–70 words). Start with the problem, follow the distinctive operation
on a concrete input and explain its consequence. Include one bounded finding
when supported. Keep training and inference distinct. Link the implementation
or paper pages behind the claim. Omit unsupported results and unrequested prose.
