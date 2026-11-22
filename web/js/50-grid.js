let gridEditMode = false;   // "Order" on device grids (tabs and rooms)
let resizing = false;       // a gesture is in progress (resize/drag) -- do not repack

// Masonry for .grid.packed (every device grid): 8px tracks (see CSS), the span is computed from the real
// content height of the card. Recomputed after render, on resize and on the WS tick
// (card content changes height, e.g. a brightness slider that appeared).
// Tile width in columns: explicit (resized), otherwise 1
function tileW(cd, scope, cols){
  const s = (TILE_SIZES[scope] || {})[cd.dataset.dev] || {};
  if(s.w) return Math.min(s.w, cols);
  return 1;
}

function packGrid(g, resized){
  const rowH = 8, gap = GRID_GAP;
  const kids = Array.from(g.children);
  const cols = resized ? gridColsExplicit(g) : gridColCount(g);
  const scope = g.dataset.scope || activeTab;
  // after a resize every tile is measured at its new width: inside the grid, its rows kept
  if(resized) for(const cd of kids){ cd.style.gridColumnStart = '1'; cd.style.gridColumnEnd = 'span ' + tileW(cd, scope, cols); }
  // two passes (otherwise every card = a relayout of the whole grid): first let every
  // card release its height -- align-self:start gives the box its natural content height,
  // a stretched box cannot be measured; then place them all in one go
  for(const cd of kids){
    // do NOT reset gridRowStart/End: the grid would then reflow automatically, its
    // height would drop and the browser would clip scrollTop -- the page jumps up on
    // every refresh. align-self:start already gives the natural height.
    cd.style.alignSelf = 'start';
  }
  const hs = kids.map(cd => cd.getBoundingClientRect().height);
  // we lay out ourselves: pinned ones (col) go to their column, the rest to the
  // shortest one; free[c] = the first free 8px track of column c
  const free = new Array(cols).fill(0);
  kids.forEach((cd, i) => {
    cd.style.alignSelf = '';
    const s = (TILE_SIZES[scope] || {})[cd.dataset.dev] || {};
    const w = tileW(cd, scope, cols);
    const spanRows = Math.max(1, Math.ceil((hs[i] + gap) / (rowH + gap)));
    const pin = s[pinKey()];
    let col;
    if(Number.isInteger(pin) && pin >= 0){
      col = Math.min(pin, cols - w);
    }else{
      col = 0; let best = Infinity;
      for(let c = 0; c + w <= cols; c++){
        const m = Math.max(...free.slice(c, c + w));
        if(m < best){ best = m; col = c; }
      }
    }
    const row = Math.max(...free.slice(col, col + w));
    cd.style.gridColumnStart = String(col + 1);
    cd.style.gridColumnEnd = 'span ' + w;
    cd.style.gridRowStart = String(row + 1);
    cd.style.gridRowEnd = 'span ' + spanRows;
    for(let c = col; c < col + w; c++) free[c] = row + spanRows;
    cd.dataset.col = col;
    cd.dataset.colspan = w;
  });
}

// a pinned column per width class, as the heights: col on a wide screen, cn on a narrow one (<= 640 px)
function pinKey(){ return NARROW.matches ? 'cn' : 'col'; }

function packGrids(resized){
  const sc = document.scrollingElement || document.documentElement;
  const y = sc.scrollTop;
  document.querySelectorAll('.grid.packed').forEach(g => packGrid(g, resized));
  if(sc.scrollTop !== y) sc.scrollTop = y;
}

window.addEventListener('resize', ()=>{
  clearTimeout(window._packT);
  window._packT = setTimeout(() => packGrids(true), 120);
});

// Tile reorder mode: a shield over the card swallows clicks on its controls
// (otherwise dragging would flip switches), drag is on the card, the corner
// handle resizes.
function armGridDrag(cd, g, scope, persistOrder){
  cd.classList.add('editing');
  const shield = el('div');
  shield.style.cssText = 'position:absolute;inset:0;z-index:4';
  shield.onclick = ev => ev.stopPropagation();
  cd.append(shield);
  cd.addEventListener('pointerdown', () => { g._orderBefore = Array.from(g.children).map(x => x.dataset.dev).filter(Boolean); });
  attachDragReorder(cd, '.card', (parent, info) => {
    if(g.classList.contains('packed') && info && info.x != null){
      dropIntoColumn(g, scope, cd, info.x, info.y, () => persistOrder(parent));
    }else{
      persistOrder(parent);
    }
  });
  attachResizer(cd, g, scope);
}

// Manual placement: a dropped tile is PINNED to the column under the pointer
// and placed vertically where it was dropped; unpinned ones keep finding their own place.
async function dropIntoColumn(g, scope, cd, x, y, persistOrder){
  const cols = gridColCount(g);
  const gr = g.getBoundingClientRect();
  const colW = (gr.width - (cols - 1) * GRID_GAP) / cols;
  const w = tileW(cd, scope, cols);
  const rtl = getComputedStyle(g).direction === 'rtl';            // right to left: the first column is on the right
  const col = Math.max(0, Math.min(
    Math.floor((rtl ? gr.right - x : x - gr.left) / (colW + GRID_GAP)), cols - w));
  // position within the column: before its first tile whose centre is below the drop point
  const inCol = Array.from(g.children).filter(k => {
    if(k === cd) return false;
    const c0 = +k.dataset.col, cw = +k.dataset.colspan || 1;
    return c0 <= col && col < c0 + cw;
  }).sort((a, b) => (+a.style.gridRowStart || 0) - (+b.style.gridRowStart || 0));
  const before = inCol.find(k => {
    const r = k.getBoundingClientRect();
    return y < r.top + r.height / 2;
  });
  if(before) g.insertBefore(cd, before);
  else if(inCol.length) g.insertBefore(cd, inCol[inCol.length - 1].nextSibling);
  const s = (TILE_SIZES[scope] = TILE_SIZES[scope] || {})[cd.dataset.dev] || {};
  TILE_SIZES[scope][cd.dataset.dev] = {...s, [pinKey()]: col};
  packGrid(g);
  persistOrder();
  await saveTileSize(scope, cd.dataset.dev, {[pinKey()]: col});
}

const GRID_GAP = 10;

function gridColCount(g){
  return getComputedStyle(g).gridTemplateColumns.split(' ').length;
}
// after a resize the tiles still stand in the columns of the old width: past the new last one they make implicit
// columns, which the grid's tracks count too; an empty copy of the grid, as wide, has the real ones alone
function gridColsExplicit(g){
  const p = g.cloneNode(false), cs = getComputedStyle(g);
  p.removeAttribute('id');
  p.style.cssText = 'position:absolute;visibility:hidden;height:0;width:' + cs.width;
  g.after(p);
  const n = gridColCount(p);
  p.remove();
  return n;
}

// Saved tile size: w in columns (clamped to what fits), min-height h, on a narrow screen hn
function applyTileSize(cd, scope, dev, g){
  const s = (TILE_SIZES[scope] || {})[dev];
  if(!s) return;
  if(s.w) cd.style.gridColumn = 'span ' + Math.min(s.w, gridColCount(g));
  const h = NARROW.matches ? s.hn : s.h;
  cd.style.minHeight = h ? h + 'px' : '';
}
if(NARROW.addEventListener) NARROW.addEventListener('change', () => {      // a turn or a resize across 640 px: the other height, pins and order
  document.querySelectorAll('.grid.packed').forEach(g => {
    const scope = g.dataset.scope || activeTab;
    for(const cd of g.children) if(cd.dataset.dev) applyTileSize(cd, scope, cd.dataset.dev, g);
    if(!resizing) applyTabOrder(scope, Array.from(g.children).filter(cd => cd.dataset.dev).map(cd => ({id: cd.dataset.dev, cd}))).forEach(x => g.append(x.cd));
  });
  packGrids(true);
});

// change = only the fields this act sets, over the entry as the server has it now: another screen's h or hn is never
// overwritten from this one's memory; hn and cn are sent only when changed (the server keeps them otherwise)
async function saveTileSize(scope, dev, change){
  try{
    const cur = ((await api('/api/tile_sizes'))[scope] || {})[dev] || {};
    const s = {...cur, ...change};
    if(!s.w && !s.h && !s.hn && !(s.col >= 0) && !(s.cn >= 0)){ if(TILE_SIZES[scope]) delete TILE_SIZES[scope][dev]; }
    else (TILE_SIZES[scope] = TILE_SIZES[scope] || {})[dev] = s;
    await api('/api/tile_sizes/'+encodeURIComponent(scope), {
      method:'PUT', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({device: dev, w: s.w || 0, h: s.h || 0, col: Number.isInteger(s.col) ? s.col : -1,
                            ...('hn' in change ? {hn: change.hn || 0} : {}),
                            ...('cn' in change ? {cn: Number.isInteger(change.cn) ? change.cn : -1} : {})})
    });
  }catch(e){ notifyFail(i18n('Not saved: ') + e.message); }
}

function attachResizer(cd, g, scope){
  const rz = el('div','resizer', icon('resize', 16));
  rz.title = i18n('Resize the tile; double-click for auto size');
  cd.append(rz);
  rz.ondblclick = async ev=>{                     // auto size for this screen only: a narrow one forgets hn, cn, a wide one w, h, col
    ev.stopPropagation();
    cd.style.minHeight = '';
    if(!NARROW.matches) cd.style.gridColumn = '';
    const change = NARROW.matches ? {hn: 0, cn: -1} : {w: 0, h: 0, col: -1};
    const s = (TILE_SIZES[scope] = TILE_SIZES[scope] || {})[cd.dataset.dev] || {};
    TILE_SIZES[scope][cd.dataset.dev] = {...s, ...change};   // drawn at once, as on release
    if(g.classList.contains('packed')) packGrid(g);
    await saveTileSize(scope, cd.dataset.dev, change);
  };
  rz.addEventListener('pointerdown', e=>{
    if(e.pointerType === 'mouse' && e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    const pid = e.pointerId;
    const cols = gridColCount(g);
    const gs = getComputedStyle(g);                  // the columns share the content box: the grid's padding is no column's
    const colW = (g.clientWidth - parseFloat(gs.paddingLeft) - parseFloat(gs.paddingRight) - (cols-1)*GRID_GAP) / cols;
    const start = cd.getBoundingClientRect();
    let moved = false;
    const out = getComputedStyle(g).direction === 'rtl' ? -1 : 1;   // right to left the handle is bottom-left: outward = to the left
    let w = Math.max(1, Math.round((start.width + GRID_GAP) / (colW + GRID_GAP)));
    let h = Math.round(start.height);
    // leave the grid alone during the gesture (otherwise the tile jumps under the hand):
    // draw a ghost of the future size, apply once on release
    resizing = true;
    const ghost = el('div','rzghost');
    if(out < 0) ghost.style.right = (document.documentElement.clientWidth - start.right) + 'px';   // grows from the right edge
    else ghost.style.left = start.left + 'px';
    ghost.style.top = start.top + 'px';
    document.body.append(ghost);
    const draw = ()=>{
      ghost.style.width = (w*colW + (w-1)*GRID_GAP) + 'px';
      ghost.style.height = h + 'px';
      ghost.textContent = w + i18n(' qty \u00d7 ') + h + 'px';
    };
    draw();
    const move = ev=>{
      if(ev.pointerId !== pid) return;
      ev.preventDefault();
      if(Math.abs(ev.clientX - e.clientX) > 2 || Math.abs(ev.clientY - e.clientY) > 2) moved = true;
      w = Math.min(cols, Math.max(1, Math.round(
            (start.width + (ev.clientX - e.clientX) * out + GRID_GAP) / (colW + GRID_GAP))));
      h = Math.max(40, Math.round(start.height + ev.clientY - e.clientY));
      draw();
    };
    const up = async ev=>{
      if(ev.pointerId !== pid) return;
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', up);
      resizing = false;
      ghost.remove();
      // the click of this release is no click on the card (it opened the device's window); a press
      // without a move (a double click's) changes nothing and saves nothing, so no save outruns the auto size
      const eat = c => { c.stopPropagation(); c.preventDefault(); };
      window.addEventListener('click', eat, true);
      setTimeout(() => window.removeEventListener('click', eat, true), 0);
      if(ev.type === 'pointercancel' || !moved) return;
      cd.style.gridColumn = 'span ' + w;
      // height not above the natural one -- do not fix it (let the content decide)
      cd.style.minHeight = ''; cd.style.alignSelf = 'start';
      const nat = cd.getBoundingClientRect().height;
      cd.style.alignSelf = '';
      const hKeep = h > nat + 8 ? h : 0;
      if(hKeep) cd.style.minHeight = hKeep + 'px';
      const hk = NARROW.matches ? 'hn' : 'h', s = (TILE_SIZES[scope] = TILE_SIZES[scope] || {})[cd.dataset.dev] || {};
      TILE_SIZES[scope][cd.dataset.dev] = {...s, w, [hk]: hKeep};   // the packing reads the new width at once, not after the save
      if(g.classList.contains('packed')) packGrid(g);
      await saveTileSize(scope, cd.dataset.dev, {w, [hk]: hKeep});
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
  });
}

// the order is kept per width class too (orderKey); the other width, with none of its own yet, keeps the order it drew
// till now (the one before this drag), so an arrangement on a phone never moves a desktop's tiles, and back
async function saveTabOrder(tabId, parent){
  const order = Array.from(parent.children).map(x => x.dataset.dev).filter(Boolean);
  const other = orderKey(tabId, !NARROW.matches), was = parent._orderBefore;
  const put = async (key, ids) => {
    TAB_ORDER[key] = ids;
    await api('/api/tab_order/'+encodeURIComponent(key), {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({order: ids})
    });
  };
  try{
    if(!Array.isArray(TAB_ORDER[other]) && Array.isArray(was)) await put(other, was);
    await put(orderKey(tabId, NARROW.matches), order);
  }catch(e){ notifyFail(i18n('Not saved: ') + e.message); }
}

