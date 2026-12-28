// Adapted from the image-only vision guide, revision 679cada.
// Browser script. Geometry uses the same fonts and measurements as the final SVG.
'use strict';

const FONT = 'Arial, Helvetica, sans-serif';
const pen = document.createElement('canvas').getContext('2d');
function measure(text, size, weight) {
  pen.font = weight + ' ' + size + 'px ' + FONT;
  return pen.measureText(text.trimEnd()).width;
}
// Break after spaces, hyphens and slashes. Split a word only when it cannot fit on a line.
function wrap(text, width, size, weight) {
  const fits = str => measure(str, size, weight) <= width;
  const lines = [''];
  for (const piece of text.match(/[^\s/–-]*[\s/–-]*/g).flatMap(part => fits(part) ? part : [...part])) {
    if (lines.at(-1) && !fits(lines.at(-1) + piece)) lines.push('');
    lines[lines.length - 1] += piece;
  }
  return lines.map(str => str.trim()).filter(Boolean);
}
function shape(tag, attrs, ...children) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}
// Detailed network figures. Depth runs up and to the right, so a volume shows its front, top and side.
// Each type has a fill, an outline and a name for the key.
const TYPES = {
  image: ['#a9d3f2', '#5b9bcb', 'Input image'],
  conv: ['#8fc4ed', '#4d8dbf', 'Convolution or feature map'],
  tokens: ['#74c8b1', '#3a937c', 'Token sequence'],
  attn: ['#b5a4e7', '#7f6bc4', 'Attention'],
  mlp: ['#e8bd73', '#b98631', 'Linear layers'],
  norm: ['#a9b8c6', '#74869a', 'Normalization'],
  pool: ['#8ad0dc', '#3f93a3', 'Pooling'],
  route: ['#e8a0a0', '#bf6464', 'Routing or selection'],
  add: ['#ffffff', '#20334a', 'Sum'],
  head: ['#a6d08f', '#5f9447', 'Output head or scores'],
  measure: ['#e3abd0', '#a9658f', 'Measurement or target'],
  other: ['#cdd3da', '#8793a1', 'Other operation']
};
const CLASS = ['#4e9d5b', '#2f7440', 'Class token'], DISTILL = ['#e58a4b', '#b35f24', 'Distillation token'];
const INK = '#20334a', SOFT = '#46586e', FLOW = '#55697f', STRONG = '#0b6b5d';
const WIRES = {
  skip: ['#3a7d6b', 'Residual skip'], control: ['#a8741a', 'Control signal'], loop: ['#a4502a', 'Loop back']
};
const px = value => Math.round(value * 10) / 10;
const clamp = (value, low, high) => Math.min(Math.max(value, low), high);
const lift = d => [d * .42, d * .32];
const trace = (d, attrs) => shape('path', {d, fill: 'none', ...attrs});
const caption = (x, y, size, text, attrs) =>
  shape('text', {x: px(x), y: px(y), 'font-size': size, fill: INK, ...attrs}, text);

function box(x, y, t, h, d, [fill, stroke], attrs) {
  const [dx, dy] = lift(d).map(px);
  [x, y, t, h] = [x, y, t, h].map(px);
  const face = (path, opacity) => shape('path', {d: path, 'fill-opacity': opacity});
  return shape('g', {fill, stroke, 'stroke-width': .9, 'stroke-linejoin': 'round', ...attrs},
    face(`M${x} ${y}h${t}v${h}h${-t}z`, .5),
    face(`M${x} ${y}l${dx} ${-dy}h${t}l${-dx} ${dy}z`, .28),
    face(`M${px(x + t)} ${y}l${dx} ${-dy}v${h}l${-dx} ${dy}z`, .4));
}
// Draw k by k cells on the side face of a box.
function mesh(x, y, h, d, k, stroke) {
  const [dx, dy] = lift(d);
  let path = '';
  for (let i = 1; i < k; i++) {
    path += `M${px(x + dx * i / k)} ${px(y - dy * i / k)}v${px(h)}M${px(x)} ${px(y + h * i / k)}l${px(dx)} ${px(-dy)}`;
  }
  return trace(path, {stroke, 'stroke-width': .7});
}
const arrows = text => (text.match(/\d+(?:→\d+)+/) || [''])[0].split('→').map(Number).filter(Boolean);

// Every drawing starts at x = 0 and is centred on y = 0. It reports its width and reach above and below.
function glyph(type, text, h, d, t = 12) {
  const color = TYPES[type], [dx, dy] = lift(d), top = -h / 2, parts = [];
  const add = (...args) => parts.push(box(...args));
  let w = t + dx, up = h / 2 + dy, down = h / 2;
  const slabs = (count, paint) => {
    const slots = Math.min(count, h < 50 ? 5 : 8), step = h / slots;
    for (let i = slots - 1; i >= 0; i--) {
      if (count > 8 && slots === 8 && i === 4) {
        for (const y of [3, 6.5, 10]) parts.push(shape('circle', {cx: px(t / 2 + dx / 2), cy: px(top + i * step + y - 4), r: 1.3, fill: color[1]}));
      } else add(0, top + i * step, t, step - 2.5, d, ...paint(i, slots));
    }
  };
  const layers = (values, colors) => {
    const logs = values.map(Math.log2), low = Math.min(...logs), high = Math.max(...logs);
    const tall = logs.map(value => high === low ? h * .8 : h * (.45 + .55 * (value - low) / (high - low)));
    const pitch = t * .7 + lift(d * .6)[0] + 10;
    tall.forEach((size, i) => {
      if (i) {
        const x = px((i - 1) * pitch + t * .7);
        parts.push(shape('path', {
          d: `M${x} ${px(-tall[i - 1] / 2)}L${px(i * pitch)} ${px(-size / 2)}V${px(size / 2)}L${x} ${px(tall[i - 1] / 2)}z`,
          fill: colors[0], 'fill-opacity': .22
        }));
      }
      add(i * pitch, -size / 2, t * .7, size, d * .6, colors);
    });
    w = (tall.length - 1) * pitch + t * .7 + lift(d * .6)[0];
    up = h / 2 + lift(d * .6)[1];
  };
  if (type === 'image') {
    if (/×3\b/.test(text)) {
      [['#f0a9a4', '#c76a64'], ['#a5d6a0', '#5f9f59'], ['#9cc3f0', '#4f86c0']].forEach((tint, i) => add(i * 7, top, 3, h, d, tint));
      w = 17 + dx;
    } else {
      add(0, top, 4, h, d, color);
      w = 4 + dx;
    }
  } else if (type === 'conv') {
    const [, k] = (h < 50 && text.match(/(?<![×\d])(\d+)×\1(?![×\d])/)) || [];
    if (k && /depthwise/i.test(text)) {
      for (let i = 0; i < 3; i++) {
        add(i * 13, top, 3, h, d, color);
        if (k > 1 && k < 9) parts.push(mesh(i * 13 + 3, top, h, d, +k, color[1]));
      }
      w = 29 + dx;
    } else {
      add(0, top, t, h, d, color);
      if (k > 1 && k < 9) parts.push(mesh(t, top, h, d, +k, color[1]));
      if (!k) {
        // Lines on the front and top show the channel sheets.
        const sheets = clamp(Math.round(t / 4), 1, 6);
        let path = '';
        for (let i = 1; i < sheets; i++) path += `M${px(t * i / sheets)} ${px(-top)}v${px(-h)}l${px(dx)} ${px(-dy)}`;
        parts.push(trace(path, {stroke: color[1], 'stroke-width': .6, 'stroke-opacity': .7}));
      }
    }
  } else if (type === 'tokens') {
    const [, count] = text.match(/(?:^|[^\d×])(\d+)×\d+(?![\d×])/) || [];
    const first = /(^|\s)1 class/i.test(text), last = /(^|\s)1 distill/i.test(text);
    slabs(+count || 9, (i, slots) => [first && i === 0 ? CLASS : last && i === slots - 1 ? DISTILL : color]);
  } else if (type === 'route') {
    slabs(6, i => i % 3 === 1 ? [color] : [['#e6e9ec', '#9aa5b1'], {'stroke-dasharray': '2 2'}]);
  } else if (type === 'head') {
    slabs(6, () => [color]);
  } else if (type === 'attn') {
    const heads = +(text.match(/(\d+)[ -]heads?\b/) || [])[1];
    if (/\bQ\b.*\bK\b.*\bV\b/.test(text)) {
      [...'QKV'].forEach((letter, i) => {
        const x = i * (21 + lift(d * .5)[0]);
        add(x, top, 17, h, d * .5, color);
        parts.push(caption(x + 8.5, 4.5, 12, letter, {'font-weight': 700, 'text-anchor': 'middle'}));
      });
      w = 59 + 3 * lift(d * .5)[0];
      up = h / 2 + lift(d * .5)[1];
    } else if (!heads && arrows(text).length) {
      layers(arrows(text), color);
    } else {
      // One sheet of attention weights for each head, up to twelve.
      const sheets = clamp(heads || 1, 1, 12), pitch = sheets > 1 ? clamp(33 / (sheets - 1), 3.5, 11) : 0;
      for (let i = 0; i < sheets; i++) add(i * pitch, top, 2.5, h, d, color);
      w = (sheets - 1) * pitch + 2.5 + dx;
      parts.push(mesh(w - dx, top, h, d, 5, color[1]));
    }
  } else if (type === 'mlp') {
    layers(arrows(text).length ? arrows(text) : [1, 4, 1], color);
  } else if (type === 'norm') {
    add(0, top, 5, h, d, color);
    w = 5 + dx;
  } else if (type === 'pool') {
    const small = Math.max(h * .22, 8), x = t * .8 + dx + 16;
    add(0, top, t * .8, h, d, color);
    parts.push(shape('path', {
      d: `M${px(t * .8 + dx / 2)} ${px(top)}L${px(x)} ${px(-small / 2)}V${px(small / 2)}L${px(t * .8 + dx / 2)} ${px(-top)}z`,
      fill: color[0], 'fill-opacity': .3
    }));
    add(x, -small / 2, t, small, small, color);
    w = x + t + lift(small)[0];
  } else if (type === 'add') {
    const r = h < 50 ? 13 : 20;
    parts.push(shape('circle', {cx: r, cy: 0, r, fill: 'white', stroke: color[1], 'stroke-width': 1.6}),
      trace(`M${r * .45} 0H${r * 1.55}M${r} ${-r * .55}V${r * .55}`, {stroke: color[1], 'stroke-width': 2}));
    w = 2 * r;
    up = down = r;
  } else if (type === 'measure') {
    const s = Math.min(h, 60);
    parts.push(shape('rect', {x: 0, y: -s / 2, width: s * 1.3, height: s, rx: 4, fill: color[0], 'fill-opacity': .3, stroke: color[1]}));
    [.4, .7, .5].forEach((size, i) => parts.push(shape('rect', {
      x: px(s * (.22 + i * .32)), y: px(s * (.36 - size)), width: px(s * .2), height: px(s * size), fill: color[0], stroke: color[1], 'stroke-width': .9
    })));
    parts.push(trace(`M${px(s * .12)} ${px(s * .36)}H${px(s * 1.18)}`, {stroke: color[1], 'stroke-width': 1.4}));
    w = s * 1.3;
    up = down = s / 2;
  } else add(0, top, t, h, d, color);
  return {w, up, down, parts};
}

// Shape the volume around the vertical data path. The drawing origin is
// the centre of the artwork. Side annotations and wires use the same bounds.
function networkArt([type, label, size, details, count, kernel], bands, room, detail) {
  const text = [label, size, details].join(' ');
  const dims = (size.match(/\d[\d,]*(?:×\d[\d,]*)+/) || [''])[0].replace(/,/g, '').split('×').map(Number);
  const side = type === 'image' && dims[0] === 3 ? dims[1] : dims[0];
  const span = clamp(20 + 18 * Math.log2(side || 64), 64, 156);
  const parts = [], color = TYPES[type];
  // Cuboids share a common axis, with gridded top faces for spatial data.
  function slab(y, w, h, depth, paint, cols = 0, rows = 0, cx = 0) {
    const [dx, dy] = lift(depth), x = cx - (w + dx) / 2, top = y + (dy - h) / 2;
    parts.push(box(x, top, w, h, depth, paint));
    let grid = '';
    for (let i = 1; i < cols; i++) grid += `M${px(x + i * w / cols)} ${px(top + h)}v${-h}l${px(dx)} ${px(-dy)}`;
    for (let i = 1; i < rows; i++) grid += `M${px(x + dx * i / rows)} ${px(top - dy * i / rows)}h${w}`;
    if (grid) parts.push(trace(grid, {stroke: paint[1], 'stroke-width': .7, 'stroke-opacity': .65}));
  }

  let w, h;
  if (count > 1) {
    // Consecutive units run down the page. Keep indices readable on phones.
    const marks = count > 16 ? [1, 2, 3, 4, 5, 6, 0, count - 1, count] : Array.from({length: count}, (_, i) => i + 1);
    const layers = bands?.length ? bands : [type];
    const step = Math.min(1, room / 236), face = span * step;
    const pitch = Math.max(19, (layers.length * 5 + 17) * step);
    w = face + lift(32 * step)[0];
    h = pitch * marks.length - 6;
    const edge = w / 2 + 5;
    marks.forEach((index, i) => {
      const y = pitch * (i - (marks.length - 1) / 2);
      if (index) {
        layers.forEach((t, j) => slab(y + (j - (layers.length - 1) / 2) * 5 * step, face, 5 * step, 32 * step, TYPES[t]));
      } else {
        for (const shift of [-5, 0, 5]) parts.push(shape('circle', {cx: 0, cy: y + shift, r: 1.3, fill: color[1]}));
      }
      if (index) parts.push(caption(edge, y + 4, 11.5, index, {fill: SOFT}));
    });
    parts.push(trace(`M${-edge} ${-h / 2}h-5v${h}h5`, {stroke: STRONG, 'stroke-width': 1.3}));
    return {w, h, parts};
  }

  if (type === 'image') {
    const rgb = /(?:^|×)3(?:×|\b)/.test(size) || /RGB/i.test(label);
    const planes = rgb ? [['#97c3ef', '#518ac1'], ['#9cd39c', '#5f9f59'], ['#f0a9a4', '#c76a64']] : [color];
    planes.forEach((paint, i) => slab((planes.length - 1 - 2 * i) * 5, span, 5, 135, paint));
    w = span + lift(135)[0]; h = 49 + (planes.length - 1) * 10;
  } else if (type === 'conv' && !detail) {
    const thickness = clamp(3 * Math.log2(dims[2] || 64), 12, 32);
    const depth = span * .9;
    slab(0, span, thickness, depth, color, 10, 10);
    const k = kernel?.kernel;
    if (k) {
      const n = Math.min(8, k);
      slab(-thickness / 2 - 4, n * 5, 6, n * 10, ['#6aa8de', '#30638f'], n, n, -span * .16);
    }
    w = span + lift(depth)[0]; h = thickness + Math.max(lift(depth)[1], k ? 41 : 0);
  } else if (!detail && type === 'attn') {
    const layers = bands?.length ? bands : [type];
    const thickness = layers.map(t => t === 'norm' ? 5 : 14);
    const total = thickness.reduce((sum, t) => sum + t + 3, -3);
    const breadth = clamp(18 * Math.log2(dims.at(-2) || 128) - 20, 66, 162);
    let y = -total / 2;
    layers.forEach((t, i) => {
      slab(y + thickness[i] / 2, breadth, thickness[i], 52, TYPES[t], t === 'attn' ? 6 : 0);
      y += thickness[i] + 3;
    });
    w = breadth + lift(52)[0]; h = total + lift(52)[1];
  } else if (type === 'tokens' || type === 'head') {
    const n = type === 'head' ? 10 : clamp(dims.at(-2) || 12, 1, 14);
    const segment = n === 1 ? 58 : n === 2 ? 34 : 12;
    const cls = /\b1 (?:class|CLS)\b/i.test(text), distill = /\b1 distill/i.test(text);
    for (let i = 0; i < n; i++) {
      slab(0, segment - 1, 17, 45, i === 0 && cls ? CLASS : i === n - 1 && distill ? DISTILL : color,
        0, 0, (i - (n - 1) / 2) * segment);
    }
    w = segment * n + lift(45)[0]; h = 32;
  } else if (type === 'pool') {
    slab(-16, 146, 8, 38, color, 12, 3);
    slab(16, 74, 8, 38, color, 6, 2);
    parts.push(shape('path', {d: 'M-81 -6H65L29 18H-45Z', fill: color[0], 'fill-opacity': .23, stroke: color[1]}));
    w = 162; h = 53;
  } else if (type === 'norm') {
    slab(0, 132, 6, 32, color);
    w = 146; h = 17;
  } else {
    const art = glyph(type, text, detail ? 38 : 54, 48, 18);
    w = art.w; h = art.up + art.down;
    parts.push(shape('g', {transform: `translate(${px(-w / 2)} ${px((art.up - art.down) / 2)})`}, ...art.parts));
  }
  const scale = Math.min(room / w, detail ? 1 : 1.15);
  return {w: w * scale, h: h * scale, parts: [shape('g', {transform: `scale(${scale})`}, ...parts)]};
}
function wire(points, color, dashed) {
  const [[ax, ay], [bx, by]] = points.slice(-2), ux = Math.sign(bx - ax), uy = Math.sign(by - ay);
  const path = [...points.slice(0, -1), [bx - 7 * ux, by - 7 * uy]].map(point => point.map(px).join(' ')).join('L');
  return shape('g', {},
    trace('M' + path, {stroke: color, 'stroke-width': 1.8, 'stroke-linejoin': 'round', ...(dashed && {'stroke-dasharray': '5 3'})}),
    shape('path', {
      d: `M${px(bx)} ${px(by)}L${px(bx - 9 * ux - 5 * uy)} ${px(by - 9 * uy - 5 * ux)}L${px(bx - 9 * ux + 5 * uy)} ${px(by - 9 * uy + 5 * ux)}z`,
      fill: color
    }));
}
function drawNetwork(name, net, width = 1020) {
  // Only a record marked whole claims to draw a full network. Others may trace one path or a study.
  const {variant, stages, focus, detail, ops, edges, stageEdges = [], note, refs = [], branches, whole, code = [], sources = []} = net;
  const column = width < 500, pad = column ? 8 : 24, parts = [];
  const block = (items, room) => items.flatMap(([text, size, weight, fill]) =>
    wrap(text, room, size, weight).map(line => ({line, size, weight, fill})));
  const tall = lines => lines.reduce((sum, {size}) => sum + size * 1.32, 0);
  const print = (lines, x, y, attrs) => {
    for (const {line, size, weight, fill} of lines) {
      parts.push(caption(x, y + size, size, line, {fill, 'font-weight': weight, ...attrs}));
      y += size * 1.32;
    }
    return y;
  };
  const middle = width / 2, gutter = Math.round(width * .19);
  const room = middle - gutter - pad;
  const centered = {'text-anchor': 'middle'};
  const large = width > 900;
  const titleSize = column ? 13 : large ? 21 : 17;
  const size = column ? 12 : large ? 18 : 15;
  const rule = y => parts.push(trace(`M${pad} ${px(y)}H${width - pad}`, {stroke: '#dfe6ed'}));
  const heading = (text, y) => {
    rule(y);
    return print(block([[text, large ? 22 : 16, 700, INK]], width - 2 * pad), middle, y + 14, centered) + 18;
  };
  const kinds = ops.slice(1).map(([type]) => type).filter(type => !/add|other|image|tokens/.test(type));
  const bands = kinds.filter((type, i) => type !== kinds[i - 1]);
  const outline = ([type, , , details]) => type + details.replace(/\d+/g, '');
  const banded = stage => bands.length > 1 && outline(stage) === outline(stages[focus]);

  // Use one centred axis for stages, the expanded unit and independent branch
  // lanes. Only tensor and operation glyphs occupy the path between the labels.
  function path(list, top, kind, connections = [], breaks = []) {
    const detailView = kind === 'detail';
    const lanes = {left: [], right: []}, controls = new Set(), sideEdges = [];
    for (const [from, to, style] of connections) {
      if (style === 'control' && to === from + 1) {
        controls.add(to);
        continue;
      }
      const sign = style === 'skip' || style === 'data' ? -1 : 1;
      const side = sign < 0 ? lanes.left : lanes.right, span = [Math.min(from, to), Math.max(from, to)];
      let lane = side.findIndex(taken => taken.every(([a, b]) => b <= span[0] || a >= span[1]));
      if (lane < 0) lane = side.push([]) - 1;
      side[lane].push(span);
      sideEdges.push({from, to, style, sign, lane});
    }
    const laneGap = column ? 7 : 14;
    const space = gutter - (column ? 8 : 18) - laneGap * Math.max(lanes.left.length, lanes.right.length);
    if (space < 24) throw new Error('Too many side paths. Split the detail into separate views.');
    const spots = [];
    list.forEach((row, i) => {
      const [, label, dims, specifics, count, kernel] = row;
      const art = networkArt(row, kind === 'main' && banded(row) ? bands : null, space * (column ? 1.42 : 1.53), detailView);
      const focused = kind === 'main' && i === focus;
      const labels = [[label, titleSize, 700, focused ? STRONG : INK]];
      if (!detailView) labels.push([dims, size, 700, STRONG]);
      if (count > 1) labels.push(['×' + count, size, 700, STRONG]);
      if (focused) labels.push(['Expanded below', size - 1, 600, STRONG]);
      const notes = [[detailView ? dims : specifics, size, 400, SOFT]];
      if (kernel) {
        // A record may put the kernel settings in the spec alone.
        const badge = [`${kernel.kernel}×${kernel.kernel}`];
        if (kernel.stride) badge.push('stride ' + kernel.stride);
        for (const setting of badge) {
          if (!specifics.includes(setting)) notes.push([setting, size - 1, 600, SOFT]);
        }
      }
      const left = block(labels, room), right = block(notes, room);
      const height = Math.max(art.h, tall(left), tall(right));
      const y = top + height / 2;
      const spot = {y, half: art.w / 2, top: y - art.h / 2, bottom: y + art.h / 2};
      if (i && !breaks.includes(i)) {
        const control = controls.has(i);
        parts.push(wire([[middle, spots[i - 1].bottom + 3], [middle, spot.top - 3]],
          control ? WIRES.control[0] : FLOW, control));
      }
      parts.push(shape('g', {'data-layer': kind, transform: `translate(${middle} ${px(y)})`}, ...art.parts));
      print(left, middle - gutter, y - tall(left) / 2, {'text-anchor': 'end'});
      print(right, middle + gutter, y - tall(right) / 2);
      spots.push(spot);
      top += height + (i + 1 < list.length ? (column ? 19 : 28) : 0);
    });
    for (const {from, to, style, sign, lane} of sideEdges) {
      const rail = middle + sign * (space + laneGap * lane);
      const edge = i => middle + sign * (spots[i].half + 1);
      const start = spots[from].y + 2, end = spots[to].y - 2;
      parts.push(wire([[edge(from), start], [rail, start], [rail, end], [edge(to), end]],
        style === 'data' ? FLOW : WIRES[style][0], style === 'control'));
    }
    return top + 24;
  }

  const inner = width - 2 * pad;
  let y = print(block([[name, large ? 31 : 23, 700, INK], [variant, size, 400, SOFT]], inner), middle, 12, centered) + 17;
  rule(y);
  y = path(stages, y + 22, 'main', stageEdges, net.stageBreakBefore);
  y = path(ops, heading(detail, y), 'detail', edges, net.breakBefore);
  if (branches) {
    y = heading(branches.title, y);
    y = print(block([[branches.text, size, 400, SOFT]], inner), middle, y, centered) + 18;
    for (const [title, list] of branches.lanes) {
      y = print(block([[title, titleSize, 700, STRONG]], inner), middle, y, centered) + 12;
      y = path(list, y, 'branch');
    }
  }
  rule(y);
  y += 14;
  const keys = [['Data flow', FLOW, false]];
  for (const [kind, [color, label]] of Object.entries(WIRES)) {
    if ([...stageEdges, ...edges].some(edge => edge[2] === kind)) keys.push([label, color, kind === 'control']);
  }
  const columns = Math.min(keys.length, Math.floor(inner / 150) || 1);
  keys.forEach(([label, color, dashed], i) => {
    const x = pad + (i % columns + .5) * inner / columns - (measure(label, 13, 400) + 42) / 2;
    const at = y + Math.floor(i / columns) * 25 + 10;
    parts.push(wire([[x, at], [x + 30, at]], color, dashed), caption(x + 42, at + 4, 13, label, {fill: SOFT}));
  });
  y += Math.ceil(keys.length / columns) * 25 + 7;
  const notes = [
    [note, size - 1, 400, INK],
    ...refs.map(([page, label]) => ['Page ' + page + ' · ' + label, 13, 400, SOFT]),
    ...[...sources, ...code.map(([, label]) => label)].map(label => [label, 13, 400, SOFT])
  ];
  y = print(block(notes, inner), middle, y, centered);
  const height = Math.ceil(y + pad);
  const said = ([, label, size, details, count]) => `${label}, ${size}, ${details}${count > 1 ? ', repeated ' + count + ' times' : ''}`;
  return shape('svg', {viewBox: `0 0 ${width} ${height}`, width, height, role: 'img', 'font-family': FONT},
    shape('title', {}, name + (whole ? ' detailed network diagram' : ' detailed diagram')),
    shape('desc', {}, `${variant}. ${stages.map(said).join('. ')}. ${detail}. ${ops.map(op => op.slice(1).join(', ')).join('. ')}. ${note}`),
    shape('rect', {width, height, rx: 14, fill: '#ffffff'}),
    ...parts);
}

// Use the same input checks for browser embeds, batch validation and the CLI.
function validateNetwork(net) {
  const fail = why => { throw new Error(why); };
  const text = x => typeof x === 'string' && x.trim().length > 0;
  const positive = x => Number.isSafeInteger(x) && x > 0;
  const index = (x, list) => Number.isInteger(x) && x >= 0 && x < list.length;
  const rows = (value, name) => {
    if (!Array.isArray(value) || !value.length) fail('Expected a nonempty list of ' + name);
    return value;
  };
  const pair = (v, first, second) => Array.isArray(v) && v.length === 2 && first(v[0]) && second(v[1]);
  function stages(list, name) {
    rows(list, name).forEach((row, i) => {
      if (!Array.isArray(row) || ![5, 6].includes(row.length) || !Object.hasOwn(TYPES, row[0]) ||
          !row.slice(0, 4).every(text) || !positive(row[4])) fail('Invalid stage or repeat count at ' + name + '[' + i + ']');
      if (row.length === 6) {
        const spec = row[5];
        if (row[0] !== 'conv' || row[4] !== 1 || !positive(spec?.kernel) ||
            (spec.stride !== undefined && !positive(spec.stride))) fail('Invalid kernel or stride at ' + name + '[' + i + ']');
      }
    });
  }
  for (const key of ['name', 'variant', 'detail', 'note']) if (!text(net?.[key])) fail('Missing ' + key);
  if ('whole' in net && typeof net.whole !== 'boolean') fail('whole must be boolean');
  stages(net.stages, 'stages');
  if (!index(net.focus, net.stages)) fail('focus must index an existing stage');
  rows(net.ops, 'ops').forEach((op, i) => {
    if (!Array.isArray(op) || op.length !== 3 || !op.every(text) || !Object.hasOwn(TYPES, op[0])) fail('Invalid ops[' + i + ']');
  });
  function wiring(list, edges, breaks) {
    if (!Array.isArray(edges)) fail('Specify edges, using [] for a straight chain');
    const seen = new Set();
    for (const edge of edges) {
      if (!Array.isArray(edge) || edge.length !== 3) fail('Invalid edge');
      const [a, b, kind] = edge;
      if (!index(a, list) || !index(b, list) || !text(kind) || (kind !== 'data' && !Object.hasOwn(WIRES, kind)) ||
          (kind === 'loop' ? a <= b : a >= b)) fail('Invalid edge direction, index or kind at ' + edge);
      if (kind === 'skip' && list[b][0] !== 'add') fail('Residual skip must land on an add at ' + edge);
      if (seen.has(a + ',' + b) || (b === a + 1 && kind !== 'control')) fail('Duplicate connection at ' + edge);
      seen.add(a + ',' + b);
    }
    if (breaks !== undefined) {
      for (const i of rows(breaks, 'breakBefore')) {
        if (!index(i, list) || seen.has((i - 1) + ',' + i) ||
            !edges.some(([a, b, kind]) => b === i && a < i && kind === 'data')) {
          fail('breakBefore requires a separate data input and no adjacent edge at ' + i);
        }
      }
    }
  }
  wiring(net.ops, net.edges, net.breakBefore);
  if ('stageEdges' in net || 'stageBreakBefore' in net) wiring(net.stages, net.stageEdges, net.stageBreakBefore);
  if ('branches' in net) {
    if (!text(net.branches?.title) || !text(net.branches.text)) fail('Missing branch title or explanation');
    for (const lane of rows(net.branches.lanes, 'lanes')) {
      if (!pair(lane, text, Array.isArray)) fail('Expected a branch title and stage list');
      stages(lane[1], lane[0]);
    }
  }
  for (const [key, valid] of [['refs', v => pair(v, positive, text)], ['code', v => pair(v, text, text)], ['sources', text]]) {
    if (key in net && (!Array.isArray(net[key]) || !net[key].every(valid))) fail('Invalid ' + key);
  }
}

// Inspect the mounted SVG at its native size. Source accuracy and wire routing still need visual review.
function checkLayout(svg) {
  const bounds = svg.getBoundingClientRect();
  const labels = [];
  for (const node of svg.querySelectorAll('text, path, rect, circle')) {
    const box = node.getBoundingClientRect();
    if (box.left < bounds.left - 1 || box.top < bounds.top - 1 || box.right > bounds.right + 1 || box.bottom > bounds.bottom + 1) {
      throw new Error('Outside SVG bounds: ' + (node.textContent || node.localName));
    }
    if (node.localName !== 'text') continue;
    for (const [other, label] of labels) {
      if (Math.min(box.right, other.right) - Math.max(box.left, other.left) > 1 &&
          Math.min(box.bottom, other.bottom) - Math.max(box.top, other.top) > 1) {
        throw new Error('Text overlap: ' + label + ' / ' + node.textContent);
      }
    }
    labels.push([box, node.textContent]);
  }
}
