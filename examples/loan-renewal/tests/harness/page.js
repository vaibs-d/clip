// Shared test harness: runs the CLIP page's own script in Node (DOM stubbed) and gives
// tests one way to load a case and read every LA cell.
//
//   const {newPage} = require('./harness/page');
//   const p = newPage();
//   p.load({intake, extractions, cif});
//   p.value('pre_screening!C236')        -> the cell's value as the reviewer sees it
//   p.cell('pre_screening!C236')         -> {v, from, cite, edited, kind, type, label}
//   p.cells()                            -> every cell, keyed 'section!addr'
//   p.workbook()                         -> laWorkbookValues(): what the downloaded LA holds
//   p.edit('header!C5', 'Renewal')       -> a reviewer's edit, as putEdit stores it
//
// Cell refs are '<section key>!<address>' (LA_SECTIONS[i].k), as the page keys edits.
const fs = require('fs'),
  path = require('path'),
  vm = require('vm')

const PAGE = process.env.CLIP_PAGE || path.join(__dirname, '..', '..', 'web', 'index.html')
let _script = null
function pageScript() {
  if (_script == null) {
    const html = fs.readFileSync(PAGE, 'utf8')
    _script = html
      .match(/<script>([\s\S]*?)<\/script>/g)
      .pop()
      .replace(/^<script>|<\/script>$/g, '')
  }
  return _script
}
let _compiled = null
function compiled() {
  if (!_compiled) _compiled = new vm.Script(pageScript(), { filename: 'index.html.js' })
  return _compiled
}

function stub() {
  const f = function () {
    return P
  }
  const P = new Proxy(f, {
    get(t, k) {
      if (k === Symbol.toPrimitive) return () => ''
      if (k === 'length') return 0
      if (k === Symbol.iterator) return function* () {}
      if (k === 'then') return undefined
      return P
    },
    set() {
      return true
    },
    apply() {
      return P
    },
    construct() {
      return P
    },
  })
  return P
}

function newPage(opts = {}) {
  const S = stub(),
    logs = []
  const quiet = {
    log: (...a) => logs.push(a.join(' ')),
    error: (...a) => logs.push('ERROR ' + a.join(' ')),
    warn: (...a) => logs.push('WARN ' + a.join(' ')),
    info() {},
    debug() {},
  }
  const store = () => {
    const m = new Map()
    return {
      getItem: k => (m.has(k) ? m.get(k) : null),
      setItem: (k, v) => m.set(k, String(v)),
      removeItem: k => m.delete(k),
      clear: () => m.clear(),
    }
  }
  const ctx = {
    console: opts.console || quiet,
    setTimeout: () => 0,
    clearTimeout() {},
    setInterval: () => 0,
    clearInterval() {},
    requestAnimationFrame: () => 0,
    document: S,
    location: { hash: '', search: '', pathname: '/', href: 'http://x/', origin: 'http://x' },
    navigator: { userAgent: 'node', clipboard: S },
    localStorage: store(),
    sessionStorage: store(),
    // Edit / undo events get an OK so putEdit / flowUndo complete; every other call stays
    // pending, as if the server were slow, so no test depends on a network answer.
    fetch:
      opts.fetch ||
      ((url, o) =>
        /\/events$/.test(String(url)) && o && o.method === 'POST'
          ? Promise.resolve({ ok: true, status: 200, json: async () => ({ ok: true }), text: async () => '{}' })
          : new Promise(() => {})),
    getComputedStyle: () => S,
    matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }),
    history: S,
    MutationObserver: function () {
      return S
    },
    ResizeObserver: function () {
      return S
    },
    IntersectionObserver: function () {
      return S
    },
    addEventListener() {},
    removeEventListener() {},
    performance: { now: () => Date.now() },
    URL,
    URLSearchParams,
    TextEncoder,
    TextDecoder,
    Blob: function () {
      return S
    },
    FileReader: function () {
      return S
    },
    Event: function () {
      return S
    },
    CustomEvent: function () {
      return S
    },
    HTMLElement: function () {},
    atob: s => Buffer.from(s, 'base64').toString('binary'),
    btoa: s => Buffer.from(s, 'binary').toString('base64'),
    crypto: require('crypto').webcrypto,
    Intl,
    structuredClone: x => JSON.parse(JSON.stringify(x)),
  }
  ctx.window = ctx
  ctx.self = ctx
  ctx.globalThis = ctx
  vm.createContext(ctx)
  compiled().runInContext(ctx)
  // The page's start-up routes to a screen once its boot promise settles, and routing
  // clears the open case (state = null). Tests load cases directly, so the router is a no-op.
  vm.runInContext('route = async function(){};', ctx)
  const run = code => vm.runInContext(code, ctx)
  // Pass values in and out as JSON so nothing crosses the sandbox boundary by reference.
  const call = (code, arg) => {
    ctx.__arg = JSON.stringify(arg === undefined ? null : arg)
    const out = run(`JSON.stringify((function(arg){ ${code} })(JSON.parse(__arg)))`)
    return out === undefined ? undefined : JSON.parse(out)
  }

  run(`var __H = {
    find(ref){ const i = ref.indexOf('!'); const k = ref.slice(0, i), a = ref.slice(i + 1);
      const sec = LA_SECTIONS.find(s => s.k === k); if(!sec) throw new Error('no LA section ' + k);
      const c = secCells(sec).find(x => x.addr === a); if(!c) throw new Error('no cell ' + ref); return [sec, c]; },
    shape(sec, c, v){ return {v: v && v.v != null ? v.v : null, from: v ? (v.from || null) : null,
      cite: v && v.cite ? (typeof v.cite === 'string' ? v.cite : (v.cite.file || v.cite.f || JSON.stringify(v.cite))) : null,
      edited: !!(v && v.edited), kind: c.it.kd, type: c.it.ty, label: c.it.l, sheet: sec.s || 'LA', source: c.it.sr || null}; }
  };`)

  const api = {
    ctx,
    run,
    call,
    logs,
    load({ intake = {}, extractions = {}, cif = '0000001', caseId, step = 'review', edits = {} } = {}) {
      call(
        `const a = arg;
        try{ _healPartyNames(a.intake); }catch(e){}
        state = {caseId: a.caseId || ('LA-' + a.cif), cif: a.cif, extractions: {}, rawExtractions: {}, citations: {}, files: [],
                 extractionsLoaded: true};
        flow = {step: a.step, files: [], quiz: {}, edits: a.edits, clsParty: 'all', declaredName: a.intake.borrowerName || '',
                declaredCif: a.cif, intake: a.intake};
        cvInvalidate(); applyExtractions(a.extractions); cvInvalidate(); return true;`,
        { intake, extractions, cif, caseId, step, edits },
      )
      return api
    },
    // Add documents to a loaded case, as an upload's reads arriving later do.
    addDocs(extractions) {
      call(
        `const all = Object.assign({}, state.rawExtractions || {}, arg); cvInvalidate(); applyExtractions(all); cvInvalidate(); return true;`,
        extractions,
      )
      return api
    },
    cell(ref) {
      return call(`const [s, c] = __H.find(arg); return __H.shape(s, c, cellValue(s, c));`, ref)
    },
    machine(ref) {
      return call(`const [s, c] = __H.find(arg); return __H.shape(s, c, _machineValue(s, c));`, ref)
    },
    value(ref) {
      return api.cell(ref).v
    },
    cells(filter) {
      return call(
        `const out = {};
        for(const s of LA_SECTIONS) for(const c of secCells(s)){
          const ref = s.k + '!' + c.addr;
          let v; try{ v = cellValue(s, c); }catch(e){ out[ref] = {error: String(e && e.stack || e).split('\\n').slice(0, 3).join(' | ')}; continue; }
          out[ref] = __H.shape(s, c, v);
        }
        return out;`,
        filter || null,
      )
    },
    workbook() {
      return call(`const w = laWorkbookValues(); return {values: w.values, overflow: w.overflow || {}};`)
    },
    // Exactly what 'Download filled LA' sends to the backend (the la.workbook event payload).
    download() {
      return call(`const w = laWorkbookValues(); return {values: w.values, overflow: w.overflow || {}, confidence: w.confidence || {},
      overwrite: w.overwrite || {}, formulas: w.formulas || {}, boldLead: w.boldLead || {}, held: w.held};`)
    },
    refs() {
      return call(
        `const out = []; for(const s of LA_SECTIONS) for(const c of secCells(s)) out.push(s.k + '!' + c.addr); return out;`,
      )
    },
    meta() {
      return call(`const out = {}; for(const s of LA_SECTIONS) for(const c of secCells(s))
      out[s.k + '!' + c.addr] = {sheet: s.s || 'LA', section: s.k, kind: c.it.kd, type: c.it.ty, label: c.it.l, source: c.it.sr || null,
        dropdown: _LA_DD_SET.has((s.s || 'LA') + '!' + (s.sh === 't' ? c.it.a + s.r0 : c.addr)), manual: c.it.kd === 'manual'};
      return out;`)
    },
    // A reviewer's edit and its clearing go through the page's own putEdit / clearEdit.
    edit(ref, value, was) {
      call(
        `const i = arg.ref.lastIndexOf('!'); putEdit(arg.ref.slice(0, i), arg.ref.slice(i + 1), arg.value, arg.was); return true;`,
        { ref, value, was },
      )
      return api
    },
    clearEdit(ref) {
      call(`const i = arg.lastIndexOf('!'); clearEdit(arg.slice(0, i), arg.slice(i + 1)); return true;`, ref)
      return api
    },
    // The Undo button: the page's flowUndo, with the screen re-render switched off.
    async undo() {
      ctx.__p = run(`(() => { const st = flow.step; flow.step = 'none';
        return flowUndo(null).finally(() => { flow.step = st; }); })()`)
      await ctx.__p
      return api
    },
    undoDepth() {
      return run('_undoStack.length')
    },
    newDocWarning() {
      return call(`return state.newDocWarn || null;`)
    },
  }
  return api
}

module.exports = { newPage, PAGE }
