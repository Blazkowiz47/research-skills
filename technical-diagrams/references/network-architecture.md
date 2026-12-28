# Network architecture

Use for neural-network structure and computation inside a layer or mechanism.

## Choose the scale

For **a model, its forward pass or a paper architecture**, start with the
[vertical network renderer](network-record.md). Render and inspect the closest
example before composing the figure. Follow an explicit layout request first.

### Default composition

- Center the input, feature volumes, token sheets, operations and output on one
  vertical axis. Connect the artwork directly. Continue downward on a taller
  canvas instead of restarting the flow in another row.
- Align each stage name and exact output shape to the left of its artwork.
  Keep kernel, stride, head count and other operation notes beside it on the
  right. Use short, unboxed labels. Reserve the center for the actual computation,
  including compact symbols such as Q, K, V and circled sums.
- Run residuals and feedback along the sides, inside the label margins. Return
  to the exact input that receives the update. Preserve parallel inputs and
  branches where the network actually forks. Keep arrows clear of annotations.
- Keep the path continuous from input to readout. Expand a representative
  block in place when clear, or mark it and show its internals below the
  completed path. Keep narrative, keys and sources outside the flow.
- For a comparison, give each model its own figure with matching scale, colors,
  stage order and label placement. Keep shared stages at the same height when
  possible. Respect a requested combined layout.

### What to show

- For a CNN, show the stem, each resolution change, channel widths, kernels,
  strides, repeated stages, pooling and head. Expand a real block with its
  channel changes, normalization, activation and shortcut in execution order.
- For a transformer, show patch or token formation, special tokens, positions,
  all stages and readout. In the expansion show Q, K and V, heads and widths,
  attention extent, projection, MLP widths, norms and both residuals as applicable.
- For adaptive or recurrent models, follow a concrete pass. Distinguish the
  persistent state from the smaller sequence seen by attention. Show counts
  before and after each selection, the decision inputs, what returns to the
  next step, which weights are shared and what changes on the last step.

For **one mechanism** such as a router or parallel experts, give its internal
graph the space. Inspect the [mechanism example](../assets/examples/network-architecture.png)
when relevant. Preserve fan-out, fan-in and control paths. Use custom SVG if
the renderer would force a false chain. Keep its tensor shapes, layer stacks,
operation glyphs and keyed connections where applicable. A requested simple
sketch, specific format or publication layout takes precedence.

## Visual vocabulary

- Feature tensors: translucent stacked sheets or volumes. Label axes/shapes when
  known; state which dimension the stack represents. Do not imply scale accuracy.
- Kernels or expert versions: separate gridded cuboids. Distinguish parameters
  from activations, and show selected/inactive versions with outlines and labels.
- Operators: compact symbols or labeled nodes for convolution, sums,
  concatenation, attention, normalization, and activation.
- Routers: distinct small components. Solid data arrows enter the router;
  dashed control/weight arrows leave it. A tensor sent to a router remains data.

## Operator notation

Use circled `+` for additive merge nodes throughout a figure family, including
weighted sums and bias/shared-branch additions. Do not alternate `+` and `Σ`
for the same merge. Use `×` for elementwise multiplication or scalar gating,
with shapes or labels making the distinction clear; use `@` for matrix
multiplication in explanatory formulas. Explicit publication notation can
override these defaults, but keep the chosen convention consistent.

Center glyphs visually inside operator nodes. Check the rendered glyph, not
just its text anchor. Keep convolution explicitly labeled; do not let a generic
multiplication symbol ambiguously stand for convolution.

Combine adjacent additive merges when mathematically valid and clearer, including
bias or shared-output inputs. Preserve gating, nonlinearities, shapes, and where
bias is applied; do not move an addition across a transformation or add bias twice.
Retain separate nodes if the intermediate result or execution order matters.

During inspection, trace tensor flow both into and within routers using solid
arrows, and decisions/gates using dashed arrows. Apply the shared inactive-state
rules to every nested operator and connection, not only expert containers.

## Preserve computation

Trace shapes, branch points, residual connections, and operator order. Distinguish
per-token, per-image, per-channel, and shared operations. Label repetition counts
and whether parameters are shared. Use symbolic dimensions if values are unknown.

Kernel mixing before convolution and mixing expert outputs are different graphs.
Do not substitute one for the other without a justified equivalence. Mark
proposed routing, illustrative weights, and unimplemented blocks as such.

## Modes

**Explain** with one connected figure. Mark the stage being magnified and use
the same operation colors inside its numbered blocks and the expansion. Pair
it with a short explanation of what the model does and why this step matters.

**Present** the main computational path and novel mechanism. Use an inset
for detail. Put routine definitions in the caption. Preserve dimensions,
selection scope, and operation ordering needed to understand the claim.

## Mechanism example

- [Accepted translucent MoE preview](../assets/examples/network-architecture.png)
- [Editable SVG](../assets/examples/network-architecture.svg)

This example depicts a proposed depthwise MoE with four versions and top-2
selection. Those are example settings. It retains the accepted translucent
appearance with the revised circled-add notation, solid tensor input to the
router, and neutral grey inactive branches.
