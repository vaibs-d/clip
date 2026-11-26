// Named made-up cases. Each covers a shape of case the bank sees; the golden test locks every
// LA cell each one produces, and the invariant tests run their rules over all of them.
//
// The cases are generated once into tests/fixtures/scenarios/<name>.json by
// `node tests/harness/make_fixtures.js` and the tests read those files, so improving the
// generator never silently changes what the golden files were taken from.
const { world, caseFrom, ALL_DOCS } = require('./synth')

const CORE = [
  'trade_licence',
  'id',
  'cbrb',
  'aecb',
  'bank_statement',
  'financials',
  'spread',
  'vat_returns',
  'structure',
  'call_report',
  'cmr',
  'la_prior',
  'facility_request',
  'screening',
  'bank_exposure',
  'term_sheet',
  'rating',
]
const forParties = (w, type, role) => w.parties.filter(p => p.role === role).map(() => ({ type, party: role }))

const SCENARIOS = {
  // One company, every document, everything read.
  sole_borrower_full: () => {
    const w = world(101, { guarantors: 1 })
    return caseFrom(w, ALL_DOCS)
  },
  // Same, but reads come back half empty, as scanned packs often do.
  sole_borrower_sparse: () => {
    const w = world(102, { guarantors: 1 })
    return caseFrom(w, ALL_DOCS, { fill: 'sparse' })
  },
  // Two co-borrowers: each files its own licence, statements, financials and tax return.
  joint_two_coborrowers: () => {
    const w = world(103, { coborrowers: 2, guarantors: 2 })
    return caseFrom(w, [
      ...ALL_DOCS,
      ...forParties(w, 'trade_licence', 'coborrower'),
      ...forParties(w, 'bank_statement', 'coborrower'),
      ...forParties(w, 'financials_coborrower', 'coborrower'),
      ...forParties(w, 'corporate_tax_coborrower', 'coborrower'),
    ])
  },
  // Three personal guarantors with IDs and net-worth statements.
  three_guarantors: () => {
    const w = world(104, { guarantors: 3 })
    return caseFrom(w, [...CORE, ...forParties(w, 'id', 'guarantor'), ...forParties(w, 'networth', 'guarantor')])
  },
  // Related parties declared, with their own licences and CBRB rows.
  related_parties: () => {
    const w = world(105, { guarantors: 1, related: 3 })
    return caseFrom(w, [...CORE, ...forParties(w, 'trade_licence', 'related')])
  },
  // Above AED 4 Mn: the NTB / large-exposure block applies.
  above_4m: () => {
    const w = world(106, { guarantors: 2 })
    return caseFrom(w, ALL_DOCS, { intake: { limitBand: 'above4m' } })
  },
  // No prior LA: industry and sector stay for the RM.
  no_prior_la: () => {
    const w = world(107, { guarantors: 1 })
    return caseFrom(
      w,
      CORE.filter(d => d !== 'la_prior'),
      { intake: { priorLa: 'no' } },
    )
  },
  // Islamic product nature.
  islamic: () => {
    const w = world(108, { guarantors: 1 })
    return caseFrom(w, CORE, { intake: { productNature: 'islamic' } })
  },
  // Simplified route, non-financial LA.
  simplified_nonfinancial: () => {
    const w = world(109, { guarantors: 1 })
    return caseFrom(w, CORE, { intake: { simplifiedRoute: 'yes', laType: 'nonfinancial' } })
  },
  // Licence and IDs past expiry.
  expired_documents: () => {
    const w = world(110, { guarantors: 2 })
    return caseFrom(w, [
      ...CORE.map(t => (/trade_licence|^id$/.test(t) ? { type: t, expired: true } : t)),
      ...forParties(w, 'id', 'guarantor').map(d => Object.assign(d, { expired: true })),
    ])
  },
  // Only a trade licence so far: most of the LA is still to come.
  licence_only: () => {
    const w = world(111, { guarantors: 1 })
    return caseFrom(w, ['trade_licence'])
  },
  // A case opened with nothing uploaded.
  empty_case: () => {
    const w = world(112, { guarantors: 1 })
    return caseFrom(w, [])
  },
  // Every document uploaded, every read empty (the model found nothing).
  all_reads_empty: () => {
    const w = world(113, { guarantors: 1 })
    return caseFrom(w, ALL_DOCS, { fill: 'null' })
  },
  // Four statement packs across two banks and a co-borrower.
  many_statements: () => {
    const w = world(114, { coborrowers: 1, guarantors: 1 })
    return caseFrom(w, [
      ...CORE,
      'bank_statement',
      'bank_statement',
      { type: 'bank_statement', party: 'coborrower' },
      'avg_balance_report',
      'turnover_report',
    ])
  },
}

module.exports = { SCENARIOS, CORE }
