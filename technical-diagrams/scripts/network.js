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

// Volumes grow with the logarithm of their size. A wide network and a small one then fit the same page.
function stageArt([type, , size, details, count, kernelSpec], bands, room, limit, grow) {
  const dims = (size.match(/\d[\d,]*(?:×\d[\d,]*)+/) || [''])[0].replace(/,/g, '').split('×').map(Number).slice(-3);
  const side = n => clamp(14 * Math.log2(n || 1) - 1, 24, 108);
  let h = 72, d = 52, t = 14;
  if (dims.length === 3 || dims.length === 2 && /image|conv|pool/.test(type)) {
    [h, d] = dims.map(side);
    t = dims[2] ? clamp(3.2 * Math.log2(dims[2]) - 7, 4, 30) : 14;
  } else if (dims.length === 2) {
    h = dims[0] < 6 ? 8 + dims[0] * 9 : clamp(10 * Math.log2(dims[0]) + 24, 44, 104);
    d = clamp(8 * Math.log2(dims[1] || 1), 24, 84);
  }
  if (/other|route|head/.test(type) && count === 1) [h, d] = [Math.max(h, 60), Math.min(d, 52)];
  if (type === 'pool' && count === 1) [h, d] = [60, 60];
  [h, d, t] = [h, d, t].map(value => value * grow);
  if (count === 1) {
    // Never borrow a stride from another operation or mistake a feature map for a kernel.
    const {kernel: k, stride} = kernelSpec || {};
    const art = glyph(type, type === 'conv' ? '' : size + ' ' + details, h, d, t);
    if (type !== 'conv' || !k) return art;
    // Show the kernel first, then the volume that it produces.
    const kernel = glyph('conv', k + '×' + k, 28, 28, 7), size1 = k + '×' + k, size2 = stride ? 'stride ' + stride : '';
    const wide = Math.max(kernel.w, measure(size1, 12, 700), measure(size2, 12, 400));
    const edge = (wide + kernel.w) / 2, start = px(Math.max(edge + 20, wide + 5));
    const label = (y, text, attrs) => caption(wide / 2, y, 12, text, {'text-anchor': 'middle', ...attrs});
    return {
      w: start + art.w, up: Math.max(art.up, 26), down: Math.max(art.down, 48),
      parts: [
        shape('g', {transform: `translate(${px(edge - kernel.w)})`}, ...kernel.parts),
        shape('path', {d: `M${px(edge)} -23L${start} 0L${px(edge)} 5z`, fill: TYPES.conv[0], 'fill-opacity': .45}),
        label(30, size1, {'font-weight': 700}), ...(size2 ? [label(44, size2, {fill: SOFT})] : []),
        shape('g', {transform: `translate(${start})`}, ...art.parts)
      ]
    };
  }
  const layers = (bands || [[type, clamp(t, 9, 16)]]).map(([band, size]) => [band, size * grow]);
  const thick = layers.reduce((sum, [, size]) => sum + size, 0);
  const [dx, dy] = lift(d);
  const marks = count > limit ? [1, 2, 3, 4, 5, 6, 0, count - 1, count] : Array.from({length: count}, (_, i) => i + 1);
  const pitch = Math.min(Math.max(thick + 9 * grow, count > limit ? 30 : 23), (room - dx) / marks.length);
  const scale = Math.min(1, (pitch - 6) / thick), parts = [];
  marks.forEach((mark, i) => {
    let x = i * pitch;
    if (!mark) {
      for (const step of [.25, .5, .75]) parts.push(shape('circle', {cx: px(x + pitch * step), cy: 0, r: 2, fill: TYPES[type][1]}));
      return;
    }
    parts.push(caption(x + thick * scale / 2, h / 2 + 15, 11.5, mark, {fill: SOFT, 'text-anchor': 'middle'}));
    for (const [band, size] of layers) {
      parts.push(box(x, -h / 2, size * scale, h, d, TYPES[band]));
      x += size * scale;
    }
  });
  const w = (marks.length - 1) * pitch + thick * scale + dx, y = -h / 2 - dy - 8;
  parts.push(trace(`M.5 ${px(y + 5)}v-5H${px(w)}v5`, {stroke: STRONG, 'stroke-width': 1.3}),
    caption(w / 2, y - 6, 15, '×' + count, {fill: STRONG, 'font-weight': 700, 'text-anchor': 'middle'}));
  return {w, up: h / 2 + dy + 28, down: h / 2 + 18, parts};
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
  const {variant, stages, focus, detail, ops, edges, note, refs = [], branches, whole, code = [], sources = []} = net;
  const column = width < 500, pad = column ? 8 : 24, inset = column ? 14 : 22, parts = [];
  const place = (art, x, y) => parts.push(shape('g', {transform: `translate(${px(x)} ${px(y)})`}, ...art.parts));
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
  const card = (x, y, w, title, body) => {
    const at = parts.length;
    const bottom = body(print(block([[title, 17, 700, INK]], w - 2 * inset), x + inset, y + 16) + 8) + 18;
    parts.splice(at, 0, shape('rect', {x, y: px(y), width: w, height: px(bottom - y), rx: 12, fill: 'white', stroke: '#dbe1ea'}));
    return bottom;
  };

  // Colour each repeated block by its inner operations. Other stages share the colours
  // only when their description matches the magnified stage apart from the numbers.
  const kinds = ops.slice(1).map(([type]) => type).filter(type => !/add|other|image|tokens/.test(type));
  const bands = kinds.filter((type, i) => type !== kinds[i - 1]).map(type => [type, type === 'norm' ? 3 : 9]);
  const outline = ([type, , , details]) => type + details.replace(/\d+/g, '');
  const banded = stage => bands.length > 1 && outline(stage) === outline(stages[focus]);

  const path = (list, x, y, w, magnified) => {
    const cells = list.map((stage, i) => {
      const [, label, size, details] = stage;
      const art = stageArt(stage, magnified !== undefined && banded(stage) ? bands : null, column ? w : w - 60, column ? 12 : 24, width > 900 ? 1.2 : 1);
      const beside = column && art.w <= 132;
      const room = column ? w - (beside ? 144 : 0) : Math.max(art.w, 142);
      const text = block([[label, 14.5, 700, INK], [size, 13.5, 700, STRONG], [details, 12.5, 400, SOFT],
        ...(i === magnified ? [['Magnified below', 12.5, 700, STRONG]] : [])], room);
      return {art, beside, room, text, focused: i === magnified};
    });
    const tint = (left, top, right, bottom) => parts.push(shape('rect', {
      x: px(left), y: px(top), width: px(right - left), height: px(bottom - top), rx: 10,
      fill: '#e9f5f1', stroke: '#74b8a6', 'stroke-dasharray': '4 3'
    }));
    if (column) {
      cells.forEach(({art, beside, text, focused}, i) => {
        if (i) {
          parts.push(wire([[x + 22, y + 3], [x + 22, y + 27]], FLOW));
          y += 32;
        }
        const reach = art.up + art.down, high = beside ? Math.max(reach, tall(text)) : reach + 10 + tall(text);
        if (focused) tint(x - 8, y - 4, x + w + 8, y + high + 6);
        place(art, x, beside ? y + (high - reach) / 2 + art.up : y + art.up);
        print(text, x + (beside ? 144 : 0), beside ? y + (high - tall(text)) / 2 : y + reach + 10);
        y += high + (focused ? 6 : 0);
      });
      return y;
    }
    // Use as few rows as possible, then make them as even as possible.
    const gap = 40;
    const split = limit => cells.reduce((rows, cell) => {
      const row = rows.at(-1), used = row.reduce((sum, {room}) => sum + room + gap, 0);
      if (row.length && used + cell.room > limit) rows.push([cell]);
      else row.push(cell);
      return rows;
    }, [[]]);
    let rows = split(w - 60);
    for (let limit = w - 70; limit > 200 && split(limit).length === rows.length; limit -= 10) rows = split(limit);
    let tail;
    rows.forEach((row, r) => {
      const used = row.reduce((sum, {room}) => sum + room, 0);
      const space = row.length > 1 ? Math.min((w - 60 - used) / (row.length - 1), 90) : 0;
      const middle = y + Math.max(...row.map(({art}) => art.up));
      const under = middle + Math.max(...row.map(({art}) => art.down)) + 10;
      const bottom = under + Math.max(...row.map(({text}) => tall(text)));
      let left = x + (w - used - space * (row.length - 1)) / 2;
      for (const {art, room, text, focused} of row) {
        const start = left + (room - art.w) / 2;
        if (focused) tint(left - 9, y - 8, left + room + 9, under + tall(text) + 8);
        if (tail) {
          const enter = start - 5;
          parts.push(wire(tail.r === r ? [[tail.x, middle], [enter, middle]] :
            [[tail.x, tail.y], [tail.edge, tail.y], [tail.edge, y - 24], [left - 28, y - 24], [left - 28, middle], [enter, middle]], FLOW));
        }
        place(art, start, middle);
        print(text, left + room / 2, under, {'text-anchor': 'middle'});
        tail = {r, x: start + art.w + 5, y: middle, edge: left + room + 24};
        left += room + space;
      }
      y = bottom + (r < rows.length - 1 ? 48 : 0);
    });
    return y;
  };

  const magnify = (x, y, w) => card(x, y, w, (whole ? 'Inside the network · ' : 'Magnified part · ') + detail, top => {
    const lanes = {left: [], right: []};
    const controls = new Set();
    const sideEdges = [];
    const onLeft = kind => kind === 'skip' || kind === 'data';
    for (const [from, to, kind] of edges) {
      if (kind === 'control' && to === from + 1) {
        controls.add(to);
        continue;
      }
      const side = lanes[onLeft(kind) ? 'left' : 'right'], span = [Math.min(from, to), Math.max(from, to)];
      let lane = side.findIndex(taken => taken.every(([a, b]) => b <= span[0] || a >= span[1]));
      if (lane < 0) lane = side.push([]) - 1;
      side[lane].push(span);
      sideEdges.push({from, to, kind, lane});
    }
    const left = x + inset + (lanes.left.length ? 8 + 14 * lanes.left.length : 0);
    const right = x + w - inset - (lanes.right.length ? 8 + 14 * lanes.right.length : 0);
    const art = ops.map(([type, label, details]) => glyph(type, label + ' ' + details, 34, 34));
    const spots = [];
    const labelStart = Math.max(110, ...art.map(item => Math.ceil(item.w) + 10));
    const axis = labelStart === 110 ? 54 : labelStart / 2;
    if (right - left - labelStart < 80) throw new Error('Too many side paths or wide operations. Split the detail into separate views.');
    ops.forEach(([, label, details], i) => {
      const text = block([[label, 14.5, 700, INK], [details, 12.5, 400, SOFT]], right - left - labelStart - 8);
      const high = Math.max(art[i].up + art[i].down + 12, tall(text) + 16, 50);
      if (i) {
        if (!net.breakBefore?.includes(i)) {
          const control = controls.has(i);
          parts.push(wire([[left + axis, top + 1], [left + axis, top + 19]], control ? WIRES.control[0] : FLOW, control));
        }
        top += 20;
      }
      parts.push(shape('rect', {x: px(left), y: px(top), width: px(right - left), height: px(high), rx: 8, fill: '#f7f9fc', stroke: '#dbe1ea'}));
      const center = top + (high + art[i].up - art[i].down) / 2;
      place(art[i], left + axis - art[i].w / 2, center);
      print(text, left + labelStart, top + (high - tall(text)) / 2);
      spots.push({y: center, sum: ops[i][0] === 'add'});
      top += high;
    });
    for (const {from, to, kind, lane} of sideEdges) {
      const leftSide = onLeft(kind), sign = leftSide ? -1 : 1;
      const edge = leftSide ? left : right, rail = edge + sign * (12 + 14 * lane);
      const touch = i => kind === 'skip' && spots[i].sum ? left + axis - 13 : edge;
      const start = spots[from].y + (kind === 'data' ? 15 : 5);
      const end = spots[to].y - (kind === 'data' ? 15 : 5);
      parts.push(wire([[touch(from) + sign * 2, start], [rail, start], [rail, end], [touch(to) + sign * 2, end]],
        kind === 'data' ? FLOW : WIRES[kind][0], kind === 'control'));
    }
    return top;
  });

  const key = (x, y, w) => card(x, y, w, 'How to read this figure', top => {
    const every = [...stages, ...ops, ...(branches ? branches.lanes.flatMap(([, list]) => list) : [])];
    const used = new Set(every.map(([type]) => type)), tokens = every.filter(([type]) => type === 'tokens').join(' ');
    const rows = Object.keys(TYPES).filter(type => used.has(type)).map(type => [TYPES[type][2], glyph(type, type === 'mlp' ? '1→4' : '×3', 18, 18, 9)]);
    for (const [test, tint] of [[/(^|\s|,)1 class/i, CLASS], [/(^|\s|,)1 distill/i, DISTILL]]) {
      if (test.test(tokens)) rows.push([tint[2], {w: 17, up: 8, down: 5, parts: [box(0, -4, 9, 8, 18, tint)]}]);
    }
    const line = (color, dashed) => ({w: 30, up: 5, down: 5, parts: [wire([[0, 0], [30, 0]], color, dashed)]});
    rows.push(['Data flow', line(FLOW)]);
    for (const [kind, [color, label]] of Object.entries(WIRES)) {
      if (edges.some(edge => edge[2] === kind)) rows.push([label, line(color, kind === 'control')]);
    }
    const across = w > 560 ? 2 : 1, wide = (w - 2 * inset) / across;
    rows.forEach(([label, art], i) => {
      const left = x + inset + (i % across) * wide, middle = top + Math.floor(i / across) * 29 + 14;
      place(art, left + 22 - art.w / 2, middle + (art.up - art.down) / 2);
      parts.push(caption(left + 56, middle + 4.5, 13, label, {fill: SOFT}));
    });
    top += Math.ceil(rows.length / across) * 29 + 10;
    const notes = [
      [[(stages.some(stage => stage[4] > 1) ? 'Numbered slabs are consecutive steps. ' : '') +
        (stages.some(stage => stage[4] > 1 && banded(stage)) ? 'Their colours follow the operations in the magnified block. ' : '') +
        'Shapes are schematic. Go by the printed dimensions.', 13, 400, SOFT]],
      [[note, 13, 400, INK]],
      ...(refs.length ? [[['Sources in the PDF', 13, 700, INK], ...refs.map(([page, label]) => ['Page ' + page + ' · ' + label, 13, 400, SOFT])]] : []),
      ...(sources.length ? [[['Sources', 13, 700, INK], ...sources.map(label => [label, 13, 400, SOFT])]] : []),
      ...(code.length ? [[['Official code', 13, 700, INK], ...code.map(([, label]) => [label, 13, 400, SOFT])]] : [])
    ];
    return notes.reduce((at, items) => print(block(items, w - 2 * inset), x + inset, at) + 10, top) - 10;
  });

  const inner = width - 2 * pad;
  let y = print(block([[name, 24, 700, INK], [variant, 15, 400, SOFT]], inner - 2 * inset), pad + (column ? inset : 0), 18) + 14;
  y = card(pad, y, inner, whole ? 'Full network' : 'From input to result', top => path(stages, pad + inset, top + (column ? 0 : 6), inner - 2 * inset, focus)) + 16;
  if (branches) {
    y = card(pad, y, inner, branches.title, top => {
      top = print(block([[branches.text, 13, 400, SOFT]], inner - 2 * inset), pad + inset, top) + 14;
      for (const [title, list] of branches.lanes) {
        top = print(block([[title, 14.5, 700, STRONG]], inner - 2 * inset), pad + inset, top) + 14;
        top = path(list, pad + inset, top, inner - 2 * inset) + 24;
      }
      return top - 24;
    }) + 16;
  }
  if (width > 900) {
    const side = 330;
    y = Math.max(magnify(pad, y, inner - side - 16), key(width - pad - side, y, side));
  } else {
    y = magnify(pad, y, inner) + 16;
    y = key(pad, y, inner);
  }
  const height = Math.ceil(y + pad);
  const said = ([, label, size, details, count]) => `${label}, ${size}, ${details}${count > 1 ? ', repeated ' + count + ' times' : ''}`;
  return shape('svg', {viewBox: `0 0 ${width} ${height}`, width, height, role: 'img', 'font-family': FONT},
    shape('title', {}, name + (whole ? ' detailed network diagram' : ' detailed diagram')),
    shape('desc', {}, `${variant}. ${stages.map(said).join('. ')}. ${detail}. ${ops.map(op => op.slice(1).join(', ')).join('. ')}. ${note}`),
    shape('rect', {width, height, rx: 14, fill: '#f5f7fb'}),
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
  if (!Array.isArray(net.edges)) fail('Specify edges, using [] for a straight chain');
  const seen = new Set();
  for (const edge of net.edges) {
    if (!Array.isArray(edge) || edge.length !== 3) fail('Invalid edge');
    const [a, b, kind] = edge;
    if (!index(a, net.ops) || !index(b, net.ops) || !text(kind) || (kind !== 'data' && !Object.hasOwn(WIRES, kind)) ||
        (kind === 'loop' ? a <= b : a >= b)) fail('Invalid edge direction, index or kind at ' + edge);
    if (kind === 'skip' && net.ops[b][0] !== 'add') fail('Residual skip must land on an add at ' + edge);
    if (seen.has(a + ',' + b) || (b === a + 1 && kind !== 'control')) fail('Duplicate connection at ' + edge);
    seen.add(a + ',' + b);
  }
  if ('breakBefore' in net) {
    for (const i of rows(net.breakBefore, 'breakBefore')) {
      if (!index(i, net.ops) || seen.has((i - 1) + ',' + i) ||
          !net.edges.some(([a, b, kind]) => b === i && a < i && kind === 'data')) {
        fail('breakBefore requires a separate data input and no adjacent edge at ' + i);
      }
    }
  }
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
