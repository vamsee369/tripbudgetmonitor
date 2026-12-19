
// ── Greeting ──
function setGreeting() {
  const h = new Date().getHours();
  document.getElementById('w-greeting').textContent =
    h < 5 ? 'Good Night' : h < 12 ? 'Good Morning' : h < 17 ? 'Good Afternoon' : h < 21 ? 'Good Evening' : 'Good Night';
}
setGreeting();

// ── WMO descriptions ──
const WMO_DESC = {
  0:'Clear sky',1:'Mainly clear',2:'Partly cloudy',3:'Overcast',
  45:'Foggy',48:'Icy fog',51:'Light drizzle',53:'Drizzle',55:'Heavy drizzle',
  56:'Freezing drizzle',57:'Heavy freezing drizzle',
  61:'Slight rain',63:'Moderate rain',65:'Heavy rain',66:'Freezing rain',67:'Heavy freezing rain',
  71:'Slight snow',73:'Moderate snow',75:'Heavy snow',77:'Snow grains',
  80:'Rain showers',81:'Moderate showers',82:'Violent showers',85:'Snow showers',86:'Heavy snow showers',
  95:'Thunderstorm',96:'Thunderstorm with hail',99:'Severe thunderstorm with hail'
};
const DAYS = ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];

// ── Reveal card ──
function revealCard() {
  const skeleton = document.getElementById('weather-skeleton');
  const card     = document.getElementById('weather-card');
  skeleton.style.transition = 'opacity 0.3s ease';
  skeleton.style.opacity = '0';
  setTimeout(() => {
    skeleton.style.display = 'none';
    card.style.display = 'block';
  }, 300);
}

// ── Animated weather icons (inline SVG, CSS-animated) ────────────────────────
const WICON = (function () {
  const cloud = (x, y, s, fill) =>
    '<g transform="translate(' + x + ' ' + y + ') scale(' + s + ')"><g class="wi-drift" fill="url(#' + (fill || 'wi-cloud') + ')">' +
    '<circle cx="15" cy="31" r="7"/><circle cx="24" cy="25" r="9.5"/><circle cx="34" cy="29" r="8"/>' +
    '<rect x="15" y="30" width="19" height="8" rx="4"/></g></g>';

  function sun(cx, cy, r) {
    let rays = '';
    for (let i = 0; i < 8; i++) {
      const a = i * Math.PI / 4, c = Math.cos(a), s = Math.sin(a);
      rays += '<line x1="' + (cx + c * (r + 3)).toFixed(1) + '" y1="' + (cy + s * (r + 3)).toFixed(1) +
              '" x2="' + (cx + c * (r + 7)).toFixed(1) + '" y2="' + (cy + s * (r + 7)).toFixed(1) + '"/>';
    }
    return '<g class="wi-spin" stroke="#ffc83d" stroke-width="2.6" stroke-linecap="round">' + rays + '</g>' +
           '<circle class="wi-pulse" cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="url(#wi-sun)"/>';
  }

  function moon(x, y) {
    return '<g transform="translate(' + x + ' ' + y + ')"><path class="wi-pulse" d="M21.8 13 A13 13 0 1 0 34.5 29.4 A11 11 0 0 1 21.8 13 Z" fill="url(#wi-moon)"/></g>' +
           '<path class="wi-twinkle" d="M38 9 l1.3 3.2 3.2 1.3 -3.2 1.3 -1.3 3.2 -1.3 -3.2 -3.2 -1.3 3.2 -1.3z" fill="#fff"/>' +
           '<path class="wi-twinkle d2" d="M30 4 l.8 2 2 .8 -2 .8 -.8 2 -.8 -2 -2 -.8 2 -.8z" fill="#dbe7ff"/>';
  }

  function drops(n, fast, color) {
    const xs = [17, 24, 31, 38].slice(0, n);
    return xs.map((x, i) =>
      '<line class="wi-fall' + (fast ? ' fast' : '') + '" style="animation-delay:' + (i * 0.22).toFixed(2) + 's" x1="' + x + '" y1="38" x2="' + (x - 2.5) + '" y2="43" stroke="' + (color || '#6fc3ff') + '" stroke-width="2.4" stroke-linecap="round"/>'
    ).join('');
  }

  function flakes(n) {
    const xs = [16, 24, 32, 38].slice(0, n);
    return xs.map((x, i) =>
      '<circle class="wi-snow" style="animation-delay:' + (i * 0.45).toFixed(2) + 's" cx="' + x + '" cy="40" r="2" fill="#fff"/>'
    ).join('');
  }

  function fogLines() {
    return '<g stroke="#dfe6ee" stroke-width="2.6" stroke-linecap="round">' +
      '<line class="wi-slide" x1="12" y1="39" x2="34" y2="39"/>' +
      '<line class="wi-slide b" x1="16" y1="44" x2="38" y2="44"/></g>';
  }

  const bolt = '<path class="wi-bolt" d="M27 31 L20 41 h5 l-3 7 l10 -11 h-5 l3 -6 z" fill="#ffd23f"/>';

  function svg(inner) {
    return '<svg class="wi" viewBox="0 0 48 48" width="100%" height="100%" aria-hidden="true">' + inner + '</svg>';
  }

  function forCode(code, isDay) {
    isDay = isDay !== false;
    if (code === 0) return svg(isDay ? sun(24, 24, 9) : moon(0, 0));
    if (code === 1) return svg((isDay ? sun(20, 19, 7) : moon(-4, -4)) + cloud(8, 5, 0.75));
    if (code === 2) return svg((isDay ? sun(31, 15, 7) : moon(5, -9)) + cloud(0, 2, 0.95));
    if (code === 3) return svg(cloud(8, -4, 0.8, 'wi-cloudg') + cloud(-1, 4, 0.95));
    if (code === 45 || code === 48) return svg(cloud(0, -6, 0.95) + fogLines());
    if ([51, 53, 55, 56, 57].includes(code)) return svg(cloud(0, -6, 0.95, 'wi-cloudg') + drops(code === 51 ? 2 : 3, false, '#8fd0ff'));
    if ([61, 63, 65, 66, 67].includes(code)) return svg(cloud(0, -6, 0.95, 'wi-cloudg') + drops(code === 61 ? 3 : 4, code === 65));
    if (code === 80) return svg((isDay ? sun(33, 12, 6) : '') + cloud(0, -5, 0.95, 'wi-cloudg') + drops(3, false));
    if (code === 81 || code === 82) return svg(cloud(0, -6, 0.95, 'wi-cloudd') + drops(4, true));
    if ([71, 73, 75, 77, 85, 86].includes(code)) return svg(cloud(0, -6, 0.95, 'wi-cloudg') + flakes(code === 71 ? 2 : 4));
    if (code >= 95) return svg(cloud(0, -7, 0.95, 'wi-cloudd') + bolt);
    return svg(isDay ? sun(24, 24, 9) : moon(0, 0));
  }

  return { forCode: forCode };
})();

// ── Weather scene engine ─────────────────────────────────────────────────────
// Time-based (dt) animation: clouds drift, rain streaks fall with wind and
// splash, snow sways, fog rolls, lightning forks, stars twinkle. Every WMO
// weather code gets its own scene, with separate day / night / golden-hour looks.
const WX = (function () {
  const TAU = Math.PI * 2;
  const rnd = (a, b) => a + Math.random() * (b - a);
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const rgba = (c, a) => 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',' + a + ')';

  /* ───────── sky palettes (top → middle → bottom) ───────── */
  const SKY = {
    clear:    { day:['#0e4a9a','#2877cc','#5da6ea'], night:['#02040f','#091433','#14264f'], golden:['#1d3566','#a8527a','#f2a65e'] },
    partly:   { day:['#26599a','#4a82bd','#86adcf'], night:['#060b1c','#0f1b3a','#1b2b52'], golden:['#2a3f72','#a4607e','#e49a68'] },
    overcast: { day:['#47515f','#65707d','#87919c'], night:['#0e1219','#18202a','#252e3b'] },
    rain:     { day:['#27333f','#3d4b5b','#566574'], night:['#080c12','#111820','#1b2530'] },
    storm:    { day:['#161b26','#262d3b','#384254'], night:['#04060a','#0a0e16','#131925'] },
    snow:     { day:['#3f5578','#5e789b','#7f98b6'], night:['#0e1829','#1a2a44','#2a3e5e'] },
    fog:      { day:['#515c68','#6f7985','#8f98a2'], night:['#12171f','#1d242e','#2a323d'] }
  };

  /* ───────── cloud tones (light / mid / shade) ───────── */
  const TONES = {
    white:     { l:[255,255,255], m:[226,235,247], s:[158,175,200] },
    warm:      { l:[255,226,196], m:[238,176,160], s:[132,96,128] },
    grey:      { l:[206,213,222], m:[148,160,175], s:[84,96,112] },
    dark:      { l:[132,142,158], m:[78,88,104],   s:[36,43,56] },
    night:     { l:[148,164,196], m:[78,94,128],   s:[28,38,62] },
    nightgrey: { l:[104,116,142], m:[56,66,88],    s:[22,28,44] },
    nightdark: { l:[84,94,116],   m:[44,52,70],    s:[16,20,30] }
  };

  /* ───────── scene description from WMO weather code ───────── */
  function sceneFor(code, isDay, hour) {
    const s = {
      code: code, isDay: isDay, kind: 'clear', tone: 'white', clouds: 2, cover: 0.1, lit: 1, wispy: false,
      rain: 0, drizzle: false, shower: false, snow: 0, grain: false, fog: 0, bolt: false, hail: false, ice: false
    };
    const set = (o) => Object.assign(s, o);
    if (code === 0)       set({ kind:'clear',    clouds:2,  cover:0.10, lit:1,    wispy:true });
    else if (code === 1)  set({ kind:'clear',    clouds:4,  cover:0.25, lit:1,    wispy:true });
    else if (code === 2)  set({ kind:'partly',   clouds:7,  cover:0.55, lit:0.85 });
    else if (code === 3)  set({ kind:'overcast', clouds:11, cover:1,    lit:0.18, tone:'grey' });
    else if (code === 45 || code === 48) set({ kind:'fog', fog:1, clouds:3, cover:0.8, lit:0.2, tone:'grey' });
    else if ([51,53,55,56,57].includes(code)) {
      set({ kind:'rain', rain:{51:0.22,53:0.34,55:0.48,56:0.28,57:0.45}[code], drizzle:true, ice:code >= 56,
            clouds:9, cover:0.95, lit:0.1, tone:'grey' });
    }
    else if ([61,63,65,66,67].includes(code)) {
      set({ kind:'rain', rain:{61:0.4,63:0.7,65:1,66:0.55,67:0.9}[code], ice:code >= 66,
            clouds:10, cover:1, lit:0.05, tone: code === 65 ? 'dark' : 'grey' });
    }
    else if ([80,81,82].includes(code)) {
      set({ kind: code === 82 ? 'storm' : 'rain', rain:{80:0.5,81:0.8,82:1.2}[code], shower:true,
            clouds:9, cover:0.9, lit: code === 80 ? 0.3 : 0.1, tone: code === 82 ? 'dark' : 'grey' });
    }
    else if ([71,73,75,77,85,86].includes(code)) {
      set({ kind:'snow', snow:{71:0.35,73:0.65,75:1,77:0.5,85:0.55,86:1}[code], grain:code === 77,
            clouds:9, cover:0.95, lit:0.12, tone:'grey' });
    }
    else if ([95,96,99].includes(code)) {
      set({ kind:'storm', rain: code === 95 ? 0.85 : 1.1, bolt:true, hail:code >= 96,
            clouds:12, cover:1, lit:0, tone:'dark' });
    }

    s.golden = isDay && (hour < 7.5 || hour >= 17) && (s.kind === 'clear' || s.kind === 'partly');
    if (s.golden && s.tone === 'white') s.tone = 'warm';
    if (!isDay) {
      s.tone = s.tone === 'dark' ? 'nightdark' : (s.tone === 'grey' ? 'nightgrey' : 'night');
    }
    s.sun  = isDay ? s.lit : 0;
    s.moon = isDay ? 0 : s.lit;
    s.stars = isDay ? 0 : clamp(1 - s.cover * 0.9, 0, 1);
    const pal = SKY[s.kind];
    s.sky = isDay ? (s.golden && pal.golden ? pal.golden : pal.day) : pal.night;
    return s;
  }

  /* ───────── sprites (rendered once, drawn many times) ───────── */
  const spriteCache = {};
  function cloudSprite(tone, variant) {
    const key = tone + variant;
    if (spriteCache[key]) return spriteCache[key];
    // drawn small and scaled up on screen: the upscale itself softens every edge
    const W = 240, H = 108;
    const cv = document.createElement('canvas'); cv.width = W; cv.height = H;
    const g = cv.getContext('2d'), T = TONES[tone];
    const puffs = [];
    const n = 46 + Math.floor(Math.random() * 14);
    for (let i = 0; i < n; i++) {
      const u = Math.random();
      const cap = Math.pow(Math.sin(Math.PI * u), 0.8);
      puffs.push({ x: W * (0.12 + 0.76 * u), y: H * 0.64 - cap * H * 0.34 * Math.random(),
                   r: H * (0.1 + 0.16 * Math.random()) * (0.75 + 0.5 * cap) });
    }
    for (let i = 0; i < 8; i++) puffs.push({ x: W * (0.16 + 0.68 * i / 7), y: H * 0.7, r: H * (0.12 + 0.05 * Math.random()) });
    puffs.sort((a, b) => a.y - b.y);
    puffs.forEach(p => {
      p.r = Math.max(3, Math.min(p.r, p.y - 2, p.x - 2, W - 2 - p.x, H - 2 - p.y));
      const gr = g.createRadialGradient(p.x - p.r * 0.2, p.y - p.r * 0.35, p.r * 0.05, p.x, p.y, p.r);
      gr.addColorStop(0,    rgba(T.l, 0.6));
      gr.addColorStop(0.4,  rgba(T.m, 0.5));
      gr.addColorStop(0.75, rgba(T.s, 0.22));
      gr.addColorStop(1,    rgba(T.s, 0));
      g.fillStyle = gr; g.beginPath(); g.arc(p.x, p.y, p.r, 0, TAU); g.fill();
    });
    g.globalCompositeOperation = 'source-atop';
    const sh = g.createLinearGradient(0, H * 0.35, 0, H * 0.82);
    sh.addColorStop(0, rgba(T.s, 0)); sh.addColorStop(1, rgba(T.s, 0.5));
    g.fillStyle = sh; g.fillRect(0, 0, W, H);
    return (spriteCache[key] = { cv: cv, W: W, H: H });
  }

  let fogSpr = null;
  function fogSprite() {
    if (fogSpr) return fogSpr;
    const cv = document.createElement('canvas'); cv.width = 640; cv.height = 200;
    const g = cv.getContext('2d');
    [[320,100,320,0.55],[170,108,200,0.35],[470,92,220,0.38]].forEach(b => {
      g.save(); g.translate(b[0], b[1]); g.scale(1, 0.32);
      const gr = g.createRadialGradient(0, 0, 0, 0, 0, b[2]);
      gr.addColorStop(0, 'rgba(226,233,241,' + b[3] + ')'); gr.addColorStop(1, 'rgba(226,233,241,0)');
      g.fillStyle = gr; g.beginPath(); g.arc(0, 0, b[2], 0, TAU); g.fill(); g.restore();
    });
    return (fogSpr = cv);
  }

  let flakeSpr = null;
  function flakeSprite() {
    if (flakeSpr) return flakeSpr;
    const cv = document.createElement('canvas'); cv.width = cv.height = 48;
    const g = cv.getContext('2d');
    const gr = g.createRadialGradient(24, 24, 0, 24, 24, 24);
    gr.addColorStop(0, 'rgba(255,255,255,1)'); gr.addColorStop(0.3, 'rgba(255,255,255,0.85)');
    gr.addColorStop(0.65, 'rgba(235,244,255,0.25)'); gr.addColorStop(1, 'rgba(235,244,255,0)');
    g.fillStyle = gr; g.fillRect(0, 0, 48, 48);
    return (flakeSpr = cv);
  }

  /* ───────── layer builders ───────── */
  function makeClouds(s, W, H, wind) {
    const list = [];
    for (let i = 0; i < s.clouds; i++) {
      const depth = rnd(0.45, 1);
      const sp = cloudSprite(s.tone, i % 3);
      const w = W * rnd(0.45, 0.85) * (0.55 + 0.6 * depth) * (s.cover > 0.9 ? 1.25 : 1);
      const h = w * sp.H / sp.W;
      const band = s.cover > 0.9 ? 0.62 : 0.5;
      list.push({
        sp: sp, w: w, h: h, flip: i % 2 === 1, depth: depth,
        x: rnd(-w, W), y: rnd(-h * 0.35, H * band - h * 0.3),
        speed: (6 + wind * 0.9) * (0.35 + 0.9 * depth) * (1 + s.cover * 0.2),
        alpha: (0.5 + 0.5 * depth) * (s.wispy ? 0.55 : (s.cover > 0.9 ? 0.95 : 0.85)),
        ph: rnd(0, TAU), bob: rnd(1.5, 4)
      });
    }
    list.sort((a, b) => a.depth - b.depth);
    return list;
  }

  function makeStars(W, H) {
    return Array.from({ length: Math.round(W * H / 2600) }, () => ({
      x: rnd(0, W), y: rnd(0, H * 0.78), r: rnd(0.4, 1.5), ph: rnd(0, TAU), sp: rnd(0.6, 2.2), a: rnd(0.4, 1),
      c: Math.random() < 0.2 ? '255,230,200' : (Math.random() < 0.3 ? '190,215,255' : '255,255,255')
    }));
  }

  function makeRain(s, W, H) {
    const area = W * H / (360 * 300);
    const n = Math.round((30 + 300 * Math.pow(s.rain, 1.3)) * area);
    return Array.from({ length: n }, () => ({ x: rnd(-80, W + 40), y: rnd(-H, H), d: rnd(0.35, 1) }));
  }

  function makeSnow(s, W, H) {
    const area = W * H / (360 * 300);
    const n = Math.round((40 + 170 * clamp(s.snow, 0, 1)) * area * (s.grain ? 1.3 : 1));
    return Array.from({ length: n }, () => ({ x: rnd(0, W), y: rnd(-20, H), d: rnd(0.3, 1), ph: rnd(0, TAU) }));
  }

  function makeHail(W, H) {
    const n = Math.round(60 * W * H / (360 * 300));
    return Array.from({ length: n }, () => ({
      x: rnd(0, W), y: rnd(-H, H), vy: rnd(780, 1000), vx: rnd(60, 140), r: rnd(1.3, 2.6), b: 0, a: 1
    }));
  }

  function makeFog(W, H) {
    return Array.from({ length: 9 }, () => {
      const depth = rnd(0.4, 1), w = W * rnd(0.8, 1.6);
      return { w: w, h: w * 0.31, x: rnd(-w, W), y: H * rnd(0.12, 0.95), speed: rnd(5, 16) * (0.5 + depth),
               alpha: rnd(0.45, 0.8), ph: rnd(0, TAU) };
    });
  }

  function makeBolt(W, H) {
    const segs = [];
    function branch(x, y, ang, len, depth, width) {
      let cx = x, cy = y;
      const steps = Math.max(3, Math.floor(len / 16));
      for (let i = 0; i < steps; i++) {
        const nx = cx + Math.sin(ang) * 16 + rnd(-11, 11), ny = cy + Math.cos(ang) * 16 + rnd(0, 5);
        segs.push([cx, cy, nx, ny, width]);
        cx = nx; cy = ny;
        if (depth < 2 && Math.random() < 0.14) branch(cx, cy, ang + rnd(-0.9, 0.9), len * rnd(0.3, 0.55), depth + 1, width * 0.55);
      }
    }
    const x0 = rnd(W * 0.15, W * 0.85);
    branch(x0, -6, rnd(-0.18, 0.18), H * rnd(0.62, 0.85), 0, 2.4);
    return { segs: segs, x0: x0 };
  }

  /* ───────── drawing helpers ───────── */
  function skyPos(isDay, hour) {
    if (isDay) {
      const p = clamp((hour - 6) / 12, 0, 1);
      return { x: 0.5 + 0.38 * p, y: 0.66 - 0.54 * Math.sin(Math.PI * p) };
    }
    const n = clamp((hour >= 18 ? hour - 18 : hour + 6) / 12, 0, 1);
    return { x: 0.5 + 0.38 * n, y: 0.6 - 0.46 * Math.sin(Math.PI * n) };
  }

  function drawSun(g, W, H, t, pos, vis, warm) {
    const sx = pos.x * W, sy = pos.y * H, R = Math.min(W, H * 1.6);
    const core = warm ? [255, 190, 110] : [255, 236, 170];
    g.save(); g.globalCompositeOperation = 'lighter';
    let gr = g.createRadialGradient(sx, sy, 0, sx, sy, R * 0.9);
    gr.addColorStop(0,    rgba(core, 0.5 * vis));
    gr.addColorStop(0.25, rgba(core, 0.16 * vis));
    gr.addColorStop(1,    rgba(core, 0));
    g.fillStyle = gr; g.beginPath(); g.arc(sx, sy, R * 0.9, 0, TAU); g.fill();
    for (let i = 0; i < 16; i++) {
      const a = i / 16 * TAU + t * 0.05, sp = 0.035 + 0.02 * Math.sin(t * 0.6 + i * 1.7);
      const len = R * (0.55 + 0.2 * Math.sin(t * 0.4 + i * 2.1));
      g.beginPath(); g.moveTo(sx, sy);
      g.lineTo(sx + Math.cos(a - sp) * len, sy + Math.sin(a - sp) * len);
      g.lineTo(sx + Math.cos(a + sp) * len, sy + Math.sin(a + sp) * len);
      g.closePath();
      const rg = g.createLinearGradient(sx, sy, sx + Math.cos(a) * len, sy + Math.sin(a) * len);
      rg.addColorStop(0, rgba(core, 0.11 * vis)); rg.addColorStop(1, rgba(core, 0));
      g.fillStyle = rg; g.fill();
    }
    const pulse = 1 + 0.04 * Math.sin(t * 1.4);
    gr = g.createRadialGradient(sx, sy, 0, sx, sy, R * 0.045 * pulse);
    gr.addColorStop(0,   'rgba(255,255,236,' + vis + ')');
    gr.addColorStop(0.45, rgba(core, 0.9 * vis));
    gr.addColorStop(1,   rgba(core, 0));
    g.fillStyle = gr; g.beginPath(); g.arc(sx, sy, R * 0.045 * pulse, 0, TAU); g.fill();
    if (vis > 0.6) {
      const cx = W * 0.5, cy = H * 0.5;
      [[0.4, 0.05, 0.10], [0.62, 0.09, 0.06], [0.85, 0.04, 0.09], [1.25, 0.12, 0.05]].forEach((f, i) => {
        const fx = sx + (cx - sx) * f[0] + Math.sin(t * 0.3 + i) * 4, fy = sy + (cy - sy) * f[0], fr = R * f[1];
        const fg = g.createRadialGradient(fx, fy, 0, fx, fy, fr);
        const col = i % 2 ? [150, 200, 255] : [255, 200, 120];
        fg.addColorStop(0, rgba(col, f[2] * vis)); fg.addColorStop(1, rgba(col, 0));
        g.fillStyle = fg; g.beginPath(); g.arc(fx, fy, fr, 0, TAU); g.fill();
      });
    }
    g.restore();
  }

  function drawMoon(g, W, H, t, pos, vis) {
    const mx = pos.x * W, my = pos.y * H, r = Math.min(W, H) * 0.075;
    g.save(); g.globalCompositeOperation = 'lighter';
    const breath = 1 + 0.05 * Math.sin(t * 0.8);
    let gr = g.createRadialGradient(mx, my, r * 0.8, mx, my, r * 6 * breath);
    gr.addColorStop(0, 'rgba(180,200,255,' + (0.3 * vis) + ')'); gr.addColorStop(1, 'rgba(180,200,255,0)');
    g.fillStyle = gr; g.beginPath(); g.arc(mx, my, r * 6 * breath, 0, TAU); g.fill();
    g.restore();
    g.save(); g.globalAlpha = vis;
    gr = g.createRadialGradient(mx - r * 0.3, my - r * 0.3, r * 0.1, mx, my, r);
    gr.addColorStop(0, '#fffef6'); gr.addColorStop(0.6, '#e9ecf5'); gr.addColorStop(1, '#c5cce0');
    g.fillStyle = gr; g.beginPath(); g.arc(mx, my, r, 0, TAU); g.fill();
    g.clip();
    g.fillStyle = 'rgba(140,152,185,0.32)';
    [[-0.3, -0.2, 0.22], [0.25, 0.15, 0.28], [-0.1, 0.4, 0.15], [0.35, -0.35, 0.12]].forEach(c => {
      g.beginPath(); g.arc(mx + c[0] * r, my + c[1] * r, c[2] * r, 0, TAU); g.fill();
    });
    const tg = g.createLinearGradient(mx - r, my, mx + r, my);
    tg.addColorStop(0, 'rgba(10,18,40,0)'); tg.addColorStop(0.6, 'rgba(10,18,40,0.05)'); tg.addColorStop(1, 'rgba(10,18,40,0.5)');
    g.fillStyle = tg; g.fillRect(mx - r, my - r, r * 2, r * 2);
    g.restore();
  }

  /* ───────── scene runner ───────── */
  let raf = 0, ro = null, io = null, visHandler = null, pageHandler = null, active = null;

  function stop() {
    if (raf) cancelAnimationFrame(raf); raf = 0;
    if (ro) { ro.disconnect(); ro = null; }
    if (io) { io.disconnect(); io = null; }
    if (visHandler) { document.removeEventListener('visibilitychange', visHandler); visHandler = null; }
    if (pageHandler) { window.removeEventListener('pageshow', pageHandler); window.removeEventListener('focus', pageHandler); pageHandler = null; }
    active = null;
  }

  function start(canvas, card, opts) {
    stop();
    let g = canvas.getContext('2d');
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const hour = opts.hour != null ? opts.hour : new Date().getHours() + new Date().getMinutes() / 60;
    const scene = sceneFor(opts.code, opts.isDay !== false, hour);
    const wind = clamp(opts.wind || 0, 0, 60);
    const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const S = { W: 0, H: 0, t: 0, running: true };
    active = S;

    // per-scene state (rebuilt on resize)
    let clouds = [], stars = [], rain = [], snow = [], hail = [], fog = [], sparkles = [], splashes = [], shoot = null;
    const L = { next: rnd(1.2, 3), t: 0, on: false, bolt: null, x: 0 };
    const pos = skyPos(scene.isDay, hour);

    // After the app sits in the background, Android Chrome can leave the canvas' GPU texture
    // half-painted (white block / torn tiles). Resetting canvas.width does not fix that, but
    // swapping in a brand-new <canvas> element forces a fresh texture.
    function freshCanvas() {
      const nc = document.createElement('canvas');
      nc.id = canvas.id; nc.className = canvas.className;
      nc.setAttribute('aria-hidden', 'true');
      canvas.replaceWith(nc);
      canvas = nc;
      g = canvas.getContext('2d');
    }

    function build() {
      const w = card.clientWidth, h = card.clientHeight;
      if (!w || !h) return;
      S.W = w; S.H = h;
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      canvas.style.width = w + 'px'; canvas.style.height = h + 'px';
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      clouds = makeClouds(scene, w, h, wind);
      stars = scene.stars > 0 ? makeStars(w, h) : [];
      rain = scene.rain > 0 ? makeRain(scene, w, h) : [];
      snow = scene.snow > 0 ? makeSnow(scene, w, h) : [];
      hail = scene.hail ? makeHail(w, h) : [];
      fog = scene.fog ? makeFog(w, h) : [];
      sparkles = scene.ice ? Array.from({ length: 22 }, () => ({ x: rnd(0, w), y: rnd(0, h), s: rnd(2, 5), ph: rnd(0, TAU), sp: rnd(1.2, 3) })) : [];
      splashes = [];
    }
    build();   // if the card has no size yet (page still restoring) the ResizeObserver below builds it later

    /* — one frame — */
    function draw(dt, t) {
      const W = S.W, H = S.H;
      // sky
      const sk = g.createLinearGradient(0, 0, 0, H);
      sk.addColorStop(0, scene.sky[0]); sk.addColorStop(0.55, scene.sky[1]); sk.addColorStop(1, scene.sky[2]);
      g.fillStyle = sk; g.fillRect(0, 0, W, H);

      // stars
      if (stars.length) {
        stars.forEach(st => {
          const tw = 0.45 + 0.55 * (0.5 + 0.5 * Math.sin(t * st.sp + st.ph));
          g.globalAlpha = scene.stars * st.a * tw;
          g.fillStyle = 'rgb(' + st.c + ')';
          g.beginPath(); g.arc(st.x, st.y, st.r, 0, TAU); g.fill();
          if (st.r > 1.2 && tw > 0.8) {
            g.strokeStyle = 'rgba(' + st.c + ',0.5)'; g.lineWidth = 0.6;
            g.beginPath(); g.moveTo(st.x - 3, st.y); g.lineTo(st.x + 3, st.y); g.moveTo(st.x, st.y - 3); g.lineTo(st.x, st.y + 3); g.stroke();
          }
        });
        g.globalAlpha = 1;
        // shooting star on clear nights
        if (scene.kind === 'clear' && scene.stars > 0.7) {
          if (!shoot && Math.random() < dt / 9) {
            shoot = { x: rnd(W * 0.1, W * 0.7), y: rnd(0, H * 0.3), vx: rnd(260, 380), vy: rnd(90, 160), life: 0 };
          }
          if (shoot) {
            shoot.life += dt; shoot.x += shoot.vx * dt; shoot.y += shoot.vy * dt;
            const a = Math.sin(clamp(shoot.life / 0.9, 0, 1) * Math.PI);
            const tl = 46, n = Math.hypot(shoot.vx, shoot.vy);
            const tx = shoot.x - shoot.vx / n * tl, ty = shoot.y - shoot.vy / n * tl;
            const sg = g.createLinearGradient(tx, ty, shoot.x, shoot.y);
            sg.addColorStop(0, 'rgba(255,255,255,0)'); sg.addColorStop(1, 'rgba(255,255,255,' + (0.9 * a) + ')');
            g.strokeStyle = sg; g.lineWidth = 1.6; g.lineCap = 'round';
            g.beginPath(); g.moveTo(tx, ty); g.lineTo(shoot.x, shoot.y); g.stroke();
            if (shoot.life > 0.9) shoot = null;
          }
        }
      }

      // sun / moon
      if (scene.sun > 0)  drawSun(g, W, H, t, pos, scene.sun, scene.golden);
      if (scene.moon > 0) drawMoon(g, W, H, t, pos, scene.moon);

      // back clouds
      const split = Math.floor(clouds.length * 0.55);
      drawClouds(g, clouds, 0, split, dt, t, W);

      // fog banks
      if (fog.length) {
        const fs = fogSprite();
        fog.forEach(f => {
          f.x += f.speed * dt; if (f.x > W) f.x = -f.w;
          g.globalAlpha = f.alpha * (0.75 + 0.25 * Math.sin(t * 0.3 + f.ph));
          g.drawImage(fs, f.x, f.y - f.h / 2, f.w, f.h);
        });
        g.globalAlpha = 1;
        const hz = g.createLinearGradient(0, H * 0.35, 0, H);
        hz.addColorStop(0, 'rgba(215,223,232,0)'); hz.addColorStop(1, 'rgba(215,223,232,0.3)');
        g.fillStyle = hz; g.fillRect(0, H * 0.35, W, H * 0.65);
      }

      // front clouds
      drawClouds(g, clouds, split, clouds.length, dt, t, W);

      // rain
      if (rain.length) drawRain(g, dt, t, W, H);

      // hail
      if (hail.length) drawHail(g, dt, W, H);

      // snow
      if (snow.length) drawSnow(g, dt, t, W, H);

      // ice sparkles
      if (sparkles.length) {
        g.save(); g.globalCompositeOperation = 'lighter';
        sparkles.forEach(sp => {
          const a = Math.pow(Math.max(0, Math.sin(t * sp.sp + sp.ph)), 6);
          if (a < 0.02) return;
          g.strokeStyle = 'rgba(210,235,255,' + (0.9 * a) + ')'; g.lineWidth = 1;
          g.beginPath();
          g.moveTo(sp.x - sp.s, sp.y); g.lineTo(sp.x + sp.s, sp.y);
          g.moveTo(sp.x, sp.y - sp.s); g.lineTo(sp.x, sp.y + sp.s);
          g.stroke();
        });
        g.restore();
      }

      // heavy rain mist
      if (scene.rain > 0.6) {
        const ms = g.createLinearGradient(0, H * 0.55, 0, H);
        ms.addColorStop(0, 'rgba(170,190,210,0)'); ms.addColorStop(1, 'rgba(170,190,210,' + (0.12 * Math.min(scene.rain, 1.2)) + ')');
        g.fillStyle = ms; g.fillRect(0, H * 0.55, W, H * 0.45);
      }

      // lightning
      if (scene.bolt) drawLightning(g, dt, W, H);

      // soft vignette so text and tiles stay readable
      const vg = g.createLinearGradient(0, H * 0.55, 0, H);
      vg.addColorStop(0, 'rgba(0,0,0,0)'); vg.addColorStop(1, 'rgba(0,0,0,0.22)');
      g.fillStyle = vg; g.fillRect(0, H * 0.55, W, H * 0.45);
    }

    function drawClouds(g, list, from, to, dt, t, W) {
      for (let i = from; i < to; i++) {
        const c = list[i];
        c.x += c.speed * dt;
        if (c.x > W) c.x = -c.w;
        const y = c.y + Math.sin(t * 0.35 + c.ph) * c.bob;
        g.globalAlpha = clamp(c.alpha * (0.92 + 0.08 * Math.sin(t * 0.2 + c.ph)), 0, 1);
        if (c.flip) {
          g.save(); g.translate(c.x + c.w, y); g.scale(-1, 1); g.drawImage(c.sp.cv, 0, 0, c.w, c.h); g.restore();
        } else {
          g.drawImage(c.sp.cv, c.x, y, c.w, c.h);
        }
      }
      g.globalAlpha = 1;
    }

    function drawRain(g, dt, t, W, H) {
      const base = clamp(wind * 5, 0, 220) * (scene.shower ? 1.2 : 1);
      const wx = base + Math.sin(t * 0.5) * 25 * scene.rain;
      const buckets = [[], [], []];
      const lenK = (7 + 17 * Math.pow(scene.rain, 0.6)) * (scene.drizzle ? 0.6 : 1);
      for (let i = 0; i < rain.length; i++) {
        const d = rain[i];
        const speed = (620 + 520 * scene.rain) * (0.55 + 0.6 * d.d);
        const vx = wx * (0.5 + 0.5 * d.d);
        d.y += speed * dt; d.x += vx * dt;
        const len = lenK * (0.5 + 0.7 * d.d);
        if (d.y - len > H) {
          if (d.d > 0.75 && splashes.length < 60 && Math.random() < 0.5) {
            splashes.push({ x: d.x, y: H - rnd(1, 12), t: 0, life: rnd(0.3, 0.5), r: rnd(5, 10),
                            dots: [rnd(-40, 40), rnd(-90, -40), rnd(-40, 40), rnd(-80, -35)] });
          }
          d.y = -rnd(0, 30) - len; d.x = rnd(-wx * H / speed - 20, W + 20);
        }
        const n = Math.hypot(vx, speed);
        const b = buckets[Math.min(2, Math.floor(d.d * 3))];
        b.push(d.x, d.y, d.x - vx / n * len, d.y - speed / n * len);
      }
      g.lineCap = 'round';
      for (let k = 0; k < 3; k++) {
        const arr = buckets[k]; if (!arr.length) continue;
        g.strokeStyle = 'rgba(200,222,246,' + (0.18 + 0.2 * k + 0.1 * Math.min(scene.rain, 1)) + ')';
        g.lineWidth = 0.6 + 0.45 * k;
        g.beginPath();
        for (let j = 0; j < arr.length; j += 4) { g.moveTo(arr[j], arr[j + 1]); g.lineTo(arr[j + 2], arr[j + 3]); }
        g.stroke();
      }
      // splashes
      for (let i = splashes.length - 1; i >= 0; i--) {
        const sp = splashes[i]; sp.t += dt;
        const k = sp.t / sp.life;
        if (k >= 1) { splashes.splice(i, 1); continue; }
        g.strokeStyle = 'rgba(215,232,250,' + (0.4 * (1 - k)) + ')'; g.lineWidth = 1;
        g.beginPath(); g.ellipse(sp.x, sp.y, sp.r * k + 1, (sp.r * k + 1) * 0.32, 0, 0, TAU); g.stroke();
        g.fillStyle = 'rgba(225,238,252,' + (0.55 * (1 - k)) + ')';
        for (let q = 0; q < 2; q++) {
          const px = sp.x + sp.dots[q * 2] * sp.t, py = sp.y + sp.dots[q * 2 + 1] * sp.t + 450 * sp.t * sp.t;
          g.beginPath(); g.arc(px, py, 0.9, 0, TAU); g.fill();
        }
      }
    }

    function drawHail(g, dt, W, H) {
      hail.forEach(p => {
        p.vy += 0; p.y += p.vy * dt; p.x += p.vx * dt;
        if (p.y > H - 4) {
          p.b++; p.y = H - 4; p.vy = -p.vy * 0.38;
          if (p.b > 2) { p.y = -rnd(0, H * 0.6); p.x = rnd(-60, W); p.vy = rnd(780, 1000); p.b = 0; p.a = 1; }
        } else if (p.b > 0) {
          p.vy += 2400 * dt;
        }
        g.fillStyle = 'rgba(238,246,255,' + (0.9 * p.a) + ')';
        g.beginPath(); g.arc(p.x, p.y, p.r, 0, TAU); g.fill();
        g.fillStyle = 'rgba(255,255,255,0.7)';
        g.beginPath(); g.arc(p.x - p.r * 0.3, p.y - p.r * 0.3, p.r * 0.35, 0, TAU); g.fill();
      });
    }

    function drawSnow(g, dt, t, W, H) {
      const fs = flakeSprite();
      const wx = clamp(wind * 1.6, 0, 60);
      for (let i = 0; i < snow.length; i++) {
        const f = snow[i];
        const vy = (scene.grain ? 90 : 22 + 46 * f.d) * (0.7 + 0.6 * scene.snow);
        f.y += vy * dt;
        f.x += (Math.sin(t * (0.6 + f.d) + f.ph) * 18 * f.d + wx * f.d) * dt;
        if (f.y > H + 6) { f.y = -6; f.x = rnd(0, W); }
        if (f.x > W + 6) f.x = -6; else if (f.x < -6) f.x = W + 6;
        const r = scene.grain ? 0.8 + 1.2 * f.d : 1 + 3.2 * f.d;
        g.globalAlpha = 0.5 + 0.45 * f.d;
        g.drawImage(fs, f.x - r * 1.6, f.y - r * 1.6, r * 3.2, r * 3.2);
      }
      g.globalAlpha = 1;
      const gg = g.createLinearGradient(0, H * 0.7, 0, H);
      gg.addColorStop(0, 'rgba(235,244,255,0)'); gg.addColorStop(1, 'rgba(235,244,255,0.10)');
      g.fillStyle = gg; g.fillRect(0, H * 0.7, W, H * 0.3);
    }

    function drawLightning(g, dt, W, H) {
      L.next -= dt;
      if (!L.on && L.next <= 0) {
        L.on = true; L.t = 0;
        L.bolt = Math.random() < 0.65 ? makeBolt(W, H) : null;
        L.x = L.bolt ? L.bolt.x0 : rnd(W * 0.2, W * 0.8);
        L.next = rnd(3, 8);
      }
      if (!L.on) return;
      L.t += dt;
      const t = L.t;
      let I = 0;
      if (t < 0.06) I = 1; else if (t < 0.12) I = 0.25; else if (t < 0.2) I = 0.9;
      else if (t < 0.32) I = 0.35; else if (t < 0.5) I = (1 - (t - 0.32) / 0.18) * 0.3;
      else { L.on = false; return; }
      g.save(); g.globalCompositeOperation = 'lighter';
      const fg = g.createRadialGradient(L.x, H * 0.1, 0, L.x, H * 0.1, W * 0.9);
      fg.addColorStop(0, 'rgba(185,200,255,' + (0.38 * I) + ')'); fg.addColorStop(1, 'rgba(185,200,255,0)');
      g.fillStyle = fg; g.fillRect(0, 0, W, H);
      g.fillStyle = 'rgba(200,215,255,' + (0.09 * I) + ')'; g.fillRect(0, 0, W, H);
      g.restore();
      if (L.bolt && I > 0.2) {
        g.save(); g.lineCap = 'round'; g.lineJoin = 'round';
        g.shadowColor = 'rgba(170,190,255,1)'; g.shadowBlur = 18;
        L.bolt.segs.forEach(s => {
          g.strokeStyle = 'rgba(170,190,255,' + (0.28 * I) + ')'; g.lineWidth = s[4] * 3;
          g.beginPath(); g.moveTo(s[0], s[1]); g.lineTo(s[2], s[3]); g.stroke();
        });
        L.bolt.segs.forEach(s => {
          g.strokeStyle = 'rgba(240,244,255,' + I + ')'; g.lineWidth = s[4];
          g.beginPath(); g.moveTo(s[0], s[1]); g.lineTo(s[2], s[3]); g.stroke();
        });
        g.restore();
      }
    }

    /* — loop control — */
    let last = performance.now();
    function frame(now) {
      raf = 0;
      if (!S.running) return;
      const dt = Math.min(0.05, (now - last) / 1000); last = now;
      S.t += dt;
      draw(dt, S.t);
      raf = requestAnimationFrame(frame);
    }
    function run() { if (!raf && !reduce && S.W && !document.hidden) { last = performance.now(); raf = requestAnimationFrame(frame); } }
    function pause() { if (raf) { cancelAnimationFrame(raf); raf = 0; } }

    // Coming back from the background (home button -> recent apps): the browser may have
    // dropped the canvas bitmap or resized the card, so rebuild the scene and restart cleanly.
    let resumeTimer = 0;
    function resume() {
      if (document.hidden) return;
      clearTimeout(resumeTimer);
      pause();
      // let the browser finish restoring the page before touching the canvas
      resumeTimer = setTimeout(() => {
        if (document.hidden) return;
        freshCanvas();
        build();
        L.on = false; L.t = 0; L.next = rnd(1.2, 3); shoot = null;
        if (reduce) { if (S.W) draw(0, S.t); } else run();
      }, 150);
    }

    if (reduce) {
      // respect reduced-motion: one calm still frame, no animation
      if (S.W) { S.t = 4; draw(0, 4); }
    } else {
      run();
      if ('IntersectionObserver' in window) {
        io = new IntersectionObserver(es => { es[0].isIntersecting ? run() : pause(); });
        io.observe(card);
      }
    }
    visHandler = function () { if (document.hidden) pause(); else resume(); };
    document.addEventListener('visibilitychange', visHandler);
    pageHandler = function () { resume(); };   // bfcache restore, or app brought back from recent apps
    window.addEventListener('pageshow', pageHandler);
    window.addEventListener('focus', pageHandler);
    if ('ResizeObserver' in window) {
      let rt = 0;
      ro = new ResizeObserver(() => {
        clearTimeout(rt);
        rt = setTimeout(() => { build(); if (reduce) { if (S.W) draw(0, S.t); } else run(); }, 120);
      });
      ro.observe(card);
    }
  }

  // CSS gradient for the card background (matches the canvas sky, so there is no flash before the first frame)
  function skyCss(code, isDay) {
    const d = new Date(), sc = sceneFor(code, isDay !== false, d.getHours() + d.getMinutes() / 60);
    return 'linear-gradient(180deg,' + sc.sky[0] + ' 0%,' + sc.sky[1] + ' 55%,' + sc.sky[2] + ' 100%)';
  }

  return { start: start, stop: stop, skyCss: skyCss };
})();

// Placeholder icon while the forecast loads
(function () {
  const hr = new Date().getHours(), day = hr >= 6 && hr < 19;
  document.getElementById('w-icon').innerHTML = WICON.forCode(day ? 1 : 0, day);
})();

// ── Weather init ──
let lastCoords = null, wxRetries = 0, hiddenAt = 0;
const COORDS_KEY = 'tbm_last_coords';

function initWeather() {
  if (!navigator.geolocation) { revealCard(); return; }
  // Prefer the last known good position over a generic fallback
  let fallback = { lat: 20.5937, lon: 78.9629 };   // centre of India
  try { const c = JSON.parse(localStorage.getItem(COORDS_KEY) || 'null'); if (c && isFinite(c.lat) && isFinite(c.lon)) fallback = c; } catch (e) {}
  let done = false, guard = 0;
  const go = (lat, lon, save) => {
    if (done) return; done = true; clearTimeout(guard);
    if (save) { try { localStorage.setItem(COORDS_KEY, JSON.stringify({ lat: lat, lon: lon })); } catch (e) {} }
    fetchWeather(lat, lon);
  };
  // getCurrentPosition can hang right after the app is resumed, so never wait on it forever
  guard = setTimeout(() => go(fallback.lat, fallback.lon, false), 8000);
  navigator.geolocation.getCurrentPosition(
    pos => go(pos.coords.latitude, pos.coords.longitude, true),
    ()  => go(fallback.lat, fallback.lon, false),
    { timeout: 6000, maximumAge: 10 * 60 * 1000 }
  );
}

// Coming back after a long time away: refresh greeting + weather (scene may be stale, e.g. day -> night)
document.addEventListener('visibilitychange', function () {
  if (document.hidden) { hiddenAt = Date.now(); return; }
  if (hiddenAt && Date.now() - hiddenAt > 10 * 60 * 1000 && lastCoords) {
    setGreeting();
    wxRetries = 0;
    fetchWeather(lastCoords.lat, lastCoords.lon);
  }
  hiddenAt = 0;
});

async function fetchWeather(lat, lon) {
  lastCoords = { lat: lat, lon: lon };
  try {
    let cityName = '';
    try {
      const geo = await fetch(`https://nominatim.openstreetmap.org/reverse?lat=${lat}&lon=${lon}&format=json`);
      const gd  = await geo.json();
      cityName  = gd.address?.city || gd.address?.town || gd.address?.village || gd.address?.state || '';
    } catch(e) {}

    const url = `https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}`
      + `&current=temperature_2m,apparent_temperature,precipitation_probability,weathercode,windspeed_10m,is_day`
      + `&daily=weathercode,temperature_2m_max,temperature_2m_min,precipitation_probability_max`
      + `&timezone=auto&forecast_days=4`;
    const res  = await fetch(url);
    const data = await res.json();
    const cur  = data.current;
    const dai  = data.daily;
    const code = cur.weathercode;
    const temp = Math.round(cur.temperature_2m);

    const isDay = cur.is_day !== 0;
    document.getElementById('w-icon').innerHTML     = WICON.forCode(code, isDay);
    document.getElementById('w-temp').textContent   = temp + '°C';
    document.getElementById('w-desc').textContent   = WMO_DESC[code] || '';
    const locEl = document.getElementById('w-loc');
    locEl.textContent = '';
    const pin = document.createElement('i'); pin.className = 'ti ti-map-pin wx-pin';
    locEl.appendChild(pin);
    locEl.appendChild(document.createTextNode(' ' + (cityName || 'Your location')));
    document.getElementById('w-feels').textContent  = Math.round(cur.apparent_temperature) + '°C';
    document.getElementById('w-rain').textContent   = (cur.precipitation_probability ?? 0) + '%';
    document.getElementById('w-wind').textContent   = Math.round(cur.windspeed_10m) + ' km/h';

    const fc = document.getElementById('weather-forecast');
    fc.innerHTML = '';
    for (let i = 1; i <= 3; i++) {
      const d   = new Date(dai.time[i] + 'T00:00:00');
      const div = document.createElement('div');
      div.className = 'wf-day';
      div.innerHTML = `
        <div class="wf-label">${DAYS[d.getDay()]}</div>
        <div class="wf-ico">${WICON.forCode(dai.weathercode[i], true)}</div>
        <div class="wf-hi">${Math.round(dai.temperature_2m_max[i])}°</div>
        <div class="wf-lo">${Math.round(dai.temperature_2m_min[i])}°</div>
        <div style="font-size:.7rem;color:rgba(255,255,255,.4);margin-top:2px;"><i class="ti ti-droplet"></i> ${dai.precipitation_probability_max[i]}%</div>
      `;
      fc.appendChild(div);
    }

    const card = document.getElementById('weather-card');
    card.style.background = WX.skyCss(code, isDay);
    card.style.boxShadow  = '0 8px 36px rgba(0,0,0,0.4)';
    revealCard();

    setTimeout(() => {
      WX.start(document.getElementById('weather-canvas'), card, { code: code, isDay: isDay, wind: cur.windspeed_10m });
    }, 400);

    wxRetries = 0;
  } catch(e) {
    // network is often not back yet right after resuming the app: retry before showing the empty card
    if (wxRetries < 3) { wxRetries++; setTimeout(() => fetchWeather(lat, lon), 3000); }
    else revealCard();
  }
}

initWeather();
