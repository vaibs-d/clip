// Made-up case generator for the test harness.
//
// Builds document reads (extractions) that LOOK like real ones - same field names, date
// formats, number sizes and choice words - but every value is invented. The look comes from
// shapes.json (learned from UAT cases: formats and choice words only, never values) and
// schemas.json (the backend's extraction schemas). Seeded, so a seed always gives the same case.
//
//   const {world, doc, caseFrom} = require('./harness/synth');
//   const w = world(7, {coborrowers: 1, guarantors: 2});
//   const c = caseFrom(w, ['trade_licence', 'cbrb', 'bank_statement'], {fill: 'full'});
//   page.load(c);
const SHAPES = require('./shapes.json')
const SCHEMAS = require('./schemas.json')

// ---- seeded random ------------------------------------------------------------------
function rng(seed) {
  let a = seed >>> 0 || 1
  const next = () => {
    a |= 0
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
  const r = {
    next,
    int: (lo, hi) => lo + Math.floor(next() * (hi - lo + 1)),
    pick: xs => xs[Math.floor(next() * xs.length)],
    chance: p => next() < p,
    weighted(pairs) {
      const tot = pairs.reduce((s, p) => s + p[1], 0)
      let x = next() * tot
      for (const [v, w] of pairs) {
        if ((x -= w) < 0) return v
      }
      return pairs[pairs.length - 1][0]
    },
  }
  return r
}

// ---- invented names -------------------------------------------------------------------
const CO_A = [
  'BRIGHTWAY',
  'NOVA',
  'SILVERLINE',
  'CEDAR',
  'ORBIT',
  'MERIDIAN',
  'TALLAN',
  'QUARTZ',
  'HARBOR',
  'ZENITH',
  'ALDER',
  'COBALT',
  'PRAIRIE',
  'LUMEN',
  'VERTEX',
  'SABLE',
  'FALCONET',
  'IVORY',
  'MARLOW',
  'OASIS',
]
const CO_B = [
  'HARBOUR',
  'CRATE',
  'STEEL',
  'TEXTILE',
  'FREIGHT',
  'FOODSTUFF',
  'BUILDING MATERIALS',
  'ELECTRONICS',
  'PACKAGING',
  'MARINE',
]
const CO_C = ['TRADING LLC', 'GENERAL TRADING LLC', 'FZCO', 'LLC', 'TRADING L.L.C', 'INDUSTRIES LLC']
const FIRST = [
  'OMAR',
  'LENA',
  'RAVI',
  'SARA',
  'TARIQ',
  'MAYA',
  'IVAN',
  'NOOR',
  'DEV',
  'ELISE',
  'KAREEM',
  'ANIKA',
  'JONAS',
  'FARAH',
]
const LAST = [
  'KADER',
  'MARIS',
  'TOVE',
  'VALEN',
  'ORREN',
  'DASHEL',
  'QUILL',
  'BRANTE',
  'SOLVI',
  'HADRIN',
  'PELLAR',
  'MORVAN',
]
const BANKS = ['RAKBANK', 'Emirates Islamic', 'ADCB', 'Dubai Islamic Bank', 'Mashreq', 'FAB']
const EMIRATES = ['Dubai', 'Sharjah', 'Ajman', 'Abu Dhabi', 'Ras Al Khaimah']
const WORDS = [
  'account',
  'facility',
  'limit',
  'renewal',
  'trading',
  'goods',
  'payment',
  'statement',
  'review',
  'customer',
  'business',
  'supply',
  'invoice',
  'monthly',
  'balance',
  'credit',
  'transfer',
  'cheque',
  'deposit',
  'repayment',
]

function company(r) {
  return `${r.pick(CO_A)} ${r.pick(CO_B)} ${r.pick(CO_C)}`
}
function person(r) {
  return `${r.pick(FIRST)} ${r.pick(FIRST)} ${r.pick(LAST)}`
}
function cif(r) {
  return String(r.int(1000000, 9899999))
}

// ---- the case's "world": who is in it, when, how big ----------------------------------
// opts: coborrowers, guarantors, related, asOf ('YYYY-MM-DD'), limitBand, priorLa, ...
function world(seed, opts = {}) {
  const r = rng(seed)
  const used = new Set()
  const uniq = f => {
    for (let i = 0; i < 50; i++) {
      const v = f(r)
      if (!used.has(v)) {
        used.add(v)
        return v
      }
    }
    return f(r) + ' ' + used.size
  }
  const borrower = { name: uniq(company), cif: cif(r), role: 'borrower' }
  const coborrowers = Array.from({ length: opts.coborrowers || 0 }, () => ({
    name: uniq(company),
    cif: cif(r),
    role: 'coborrower',
  }))
  const guarantors = Array.from({ length: opts.guarantors == null ? 1 : opts.guarantors }, () => ({
    name: uniq(person),
    cif: cif(r),
    role: 'guarantor',
  }))
  const related = Array.from({ length: opts.related || 0 }, () => ({
    name: uniq(company),
    cif: cif(r),
    role: 'related',
  }))
  const asOf = new Date((opts.asOf || '2026-10-15') + 'T00:00:00Z')
  const scale = Math.pow(10, r.int(5, 7)) * r.int(1, 9) // turnover scale, AED
  return {
    seed,
    r,
    borrower,
    coborrowers,
    guarantors,
    related,
    asOf,
    scale,
    parties: [borrower, ...coborrowers, ...guarantors, ...related],
    emirate: r.pick(EMIRATES),
    bank: 'RAKBANK',
    opts,
  }
}

// ---- values by shape ------------------------------------------------------------------
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const pad = n => String(n).padStart(2, '0')
function fmtDate(d, f) {
  const dd = pad(d.getUTCDate()),
    mm = pad(d.getUTCMonth() + 1),
    y = d.getUTCFullYear(),
    mon = MON[d.getUTCMonth()]
  switch (f) {
    case 'yyyy-mm-dd':
      return `${y}-${mm}-${dd}`
    case 'yyyy-mm':
      return `${y}-${mm}`
    case 'mm/yyyy':
      return `${mm}/${y}`
    case 'Mon-yyyy':
      return `${mon}-${y}`
    case 'dd-mm-yyyy':
      return `${dd}-${mm}-${y}`
    case 'dd-Mon-yyyy':
      return `${dd}-${mon}-${y}`
    case 'dd Mon yyyy':
      return `${+dd} ${mon} ${y}`
    case 'Mon yyyy':
      return `${mon} ${y}`
    case 'Mon-yy':
      return `${mon}-${String(y).slice(2)}`
    case 'yyyy':
      return String(y)
    case 'dd.mm.yyyy':
      return `${dd}.${mm}.${y}`
    default:
      return `${dd}/${mm}/${y}`
  }
}
// A date for a field, by its name: expiries mostly ahead of the case date, issue /
// statement / report dates behind it. opts.expired forces expiries into the past.
function dateFor(w, field, opts) {
  const r = w.r,
    day = 86400000
  const f = field.toLowerCase()
  let off
  // A month in a list of months: item i is i months before the case date, so a run of
  // months is consecutive the way a statement's are.
  if (/^month$|^period$|month_label/.test(f) && opts.i != null) {
    const d = new Date(Date.UTC(w.asOf.getUTCFullYear(), w.asOf.getUTCMonth() - 1 - opts.i, 1))
    return d
  }
  if (/expir|valid_until|maturity|end_date|to_date|renewal_date|due/.test(f))
    off = opts.expired ? -r.int(5, 200) : r.int(20, 700)
  else if (/birth|dob/.test(f)) off = -r.int(25, 65) * 365
  else if (/establish|incorporat|since|opening/.test(f)) off = -r.int(2, 25) * 365
  else off = -r.int(1, 400)
  return new Date(w.asOf.getTime() + off * day)
}
// Names come from the case's own parties, so the page's name matching finds them. Inside
// a list, item i speaks for party i (borrower, co-borrowers, guarantors, related), the way
// a CBRB grid or a screening print lists one row per party.
const ROLE_WORD = { borrower: 'borrower', coborrower: 'co-borrower', guarantor: 'partner', related: 'related entity' }
function partyFor(w, ctx, people) {
  const pool = people ? w.parties.filter(p => p.role === 'guarantor') : w.parties
  if (ctx.i != null && pool.length) return pool[ctx.i % pool.length]
  return (!people && w.parties.find(x => x.role === ctx.party)) || pool[0] || w.borrower
}
function nameFor(w, field, ctx) {
  const f = field.toLowerCase()
  if (/bank_name|^bank$|^banks?$|institution|lender/.test(f)) return w.r.pick(BANKS)
  if (/relationship|^role$|party_type|capacity/.test(f)) return ROLE_WORD[partyFor(w, ctx).role]
  if (
    /partner|shareholder|signator|guarantor|manager|owner|holder_name|person|director|individual|nationality_holder/.test(
      f,
    )
  )
    return (partyFor(w, ctx, true) || { name: person(w.r) }).name
  if (/name|subject|customer|entity|company|borrower|account_title|title_of_account|holder/.test(f))
    return partyFor(w, ctx).name
  return null
}
function numFor(w, field, shape) {
  const r = w.r,
    f = field.toLowerCase()
  if (/pct|percent|ratio|share|margin|rate/.test(f)) return +(r.next() * (f.includes('share') ? 100 : 30)).toFixed(2)
  if (/count|number_of|months|days|no_of|tenor|employees|staff|banks/.test(f)) return r.int(0, 24)
  const digits = shape && shape[2] != null ? shape[2] : 6
  if (digits <= 1) return r.int(0, 9)
  const mag = Math.pow(10, Math.max(0, digits - 1)),
    v = mag * (1 + r.next() * 8.9)
  return shape && shape[1] === 'int' ? notCardLike(Math.round(v)) : +v.toFixed(2)
}
// Bank standard: no payment card numbers, not even made-up ones. A long whole number that
// happens to pass the card checksum (Luhn) is moved off it.
function luhnValid(digits) {
  let sum = 0
  for (let i = 0; i < digits.length; i++) {
    let d = +digits[digits.length - 1 - i]
    if (i % 2) d = d * 2 > 9 ? d * 2 - 9 : d * 2
    sum += d
  }
  return sum % 10 === 0
}
function notCardLike(n) {
  const s = String(n)
  return s.length >= 13 && s.length <= 19 && luhnValid(s) ? n + 1 : n
}
function textFor(w, n) {
  const r = w.r,
    k = Math.max(2, Math.min(40, (n || 1) * 4))
  return Array.from({ length: r.int(2, k) }, () => r.pick(WORDS)).join(' ')
}

// children of every shapes path, so a document can be built top-down
const CHILD = {}
for (const p of Object.keys(SHAPES)) {
  const m = /^(.*?)(\.[^.[\]]+|\[\])$/.exec(p)
  if (m) {
    ;(CHILD[m[1]] = CHILD[m[1]] || []).push(m[2])
  }
}

function shapeValue(w, path, field, ctx, depth) {
  const s = SHAPES[path]
  if (!s || depth > 6) return null
  const r = w.r
  if (ctx.fill === 'null') return null
  // the most common non-null shape, weighted by how often it was seen
  const shapes = s.shapes.filter(([sh]) => sh[0] !== 'null')
  if (!shapes.length) return null
  if (ctx.fill === 'sparse' && r.chance(0.45)) return null
  const sh = r.weighted(shapes.map(([x, c]) => [x, c]))
  switch (sh[0]) {
    case 'bool':
      return r.chance(0.5)
    case 'num':
      return numFor(w, field, sh)
    case 'numstr': {
      const v = numFor(w, field, ['num', 'float', sh[1]])
      return Number(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    }
    case 'pctstr':
      return r.int(0, 100) + '%'
    case 'date':
      return fmtDate(dateFor(w, field, ctx), sh[1])
    case 'str': {
      const nm = nameFor(w, field, ctx)
      if (nm) return nm
      if (s.choices && s.choices.length && r.chance(0.85)) return r.pick(s.choices)
      return textFor(w, sh[1])
    }
    case 'list': {
      const lens = (s.len || [[1, 1]]).map(([l, c]) => [Math.max(0, Math.min(+l, 13)), c])
      const n = Math.max(ctx.fill === 'full' ? 1 : 0, r.weighted(lens))
      return Array.from({ length: n }, (_, i) =>
        shapeValue(w, path + '[]', field, Object.assign({}, ctx, { i }), depth + 1),
      ).filter(x => x != null)
    }
    case 'obj': {
      const o = {}
      for (const c of CHILD[path] || []) {
        if (c === '[]' || c === '.*') continue
        const f = c.slice(1)
        if (f === '_party' || f === '_file' || f === '_fileId' || f === '_pages') continue
        o[f] = shapeValue(w, path + c, f, ctx, depth + 1)
      }
      // Data-keyed entries (an account label, an item id): made-up keys of the same kind.
      if ((CHILD[path] || []).includes('.*') && s.keys) {
        const kind = r.weighted(s.keys.classes.length ? s.keys.classes : [['label', 1]])
        for (let i = 0, n = r.int(1, 3); i < n; i++) {
          const k =
            kind === 'id'
              ? `item_${i + 1}`
              : kind === 'index'
                ? String(i)
                : kind === 'month'
                  ? fmtDate(new Date(w.asOf.getTime() - (i + 1) * 30 * 86400000), 'Mon yyyy')
                  : kind === 'year'
                    ? String(w.asOf.getUTCFullYear() - 1 - i)
                    : `${r.pick(BANKS)} AED ${String(r.int(1000, 9999))}`
          o[k] = shapeValue(w, path + '.*', k, ctx, depth + 1)
        }
      }
      return o
    }
    default:
      return null
  }
}

// One document read. opts: party ('borrower' | 'coborrower' | 'guarantor' | 'related'),
// fill ('full' | 'sparse' | 'null'), expired (expiry dates in the past), file, part.
function doc(w, docType, opts = {}) {
  const ctx = Object.assign({ fill: 'full', party: 'borrower' }, opts)
  let body = SHAPES[docType] ? shapeValue(w, docType, docType, ctx, 0) : {}
  if (!body || typeof body !== 'object' || Array.isArray(body)) body = {}
  // Schema fields the UAT reads never filled still get a key, so the page sees every field.
  const props = (SCHEMAS[docType] || {}).properties || {}
  for (const k of Object.keys(props)) if (!(k in body) && !k.startsWith('_')) body[k] = null
  const p = w.parties.find(x => x.role === ctx.party) || w.borrower
  return Object.assign(body, {
    _file: opts.file || `${docType.toUpperCase()} ${p.name}.pdf`,
    _fileId: `file_${docType}_${opts.part || 0}_${w.seed}`,
    _pages: 'p1-2',
    _party: ctx.party,
  })
}

// A whole case: intake as the Declare step saves it, plus reads for the listed docs.
// docs: array of docType or {type, party, fill, expired, file}.
function caseFrom(w, docs, opts = {}) {
  const ex = {},
    n = {}
  for (const d of docs) {
    const spec = typeof d === 'string' ? { type: d } : d
    const t = spec.type
    const part = (n[t] = n[t] == null ? 0 : n[t] + 1)
    ex[`${t}#part${part}`] = doc(w, t, Object.assign({ fill: opts.fill || 'full', part }, spec))
  }
  const intake = Object.assign(
    {
      borrowerName: w.borrower.name,
      structure: w.coborrowers.length ? 'joint' : 'borrower',
      coBorrowerNames: w.coborrowers.map(p => p.name).join('; '),
      guarantorNames: w.guarantors.map(p => p.name).join('; '),
      relatedPartyNames: w.related.map(p => p.name).join('; '),
      relatedParties: w.related.length ? 'yes' : 'no',
      limitBand: 'under4m',
      laType: 'financial',
      priorLa: 'yes',
      productNature: 'conventional',
      simplifiedRoute: 'no',
      partyCifs: Object.fromEntries(w.parties.map(p => [p.name, p.cif])),
    },
    opts.intake || {},
  )
  return { cif: w.borrower.cif, caseId: 'LA-' + w.borrower.cif, intake, extractions: ex }
}

const ALL_DOCS = Object.keys(SCHEMAS).sort()
module.exports = { rng, world, doc, caseFrom, fmtDate, luhnValid, ALL_DOCS, SHAPES, SCHEMAS }
