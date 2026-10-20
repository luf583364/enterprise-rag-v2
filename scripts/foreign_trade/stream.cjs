// Reuse the migrated classifier; source files remain the evidence of record.
const readline = require('node:readline');
const { clean, ruleHash } = require('./clean_records.cjs');
const { once } = require('node:events');

(async () => {
  let index = 0;
  for await (const line of readline.createInterface({ input: process.stdin, crlfDelay: Infinity })) {
    const row = JSON.parse(line);
    if (typeof row.id !== 'string' || !row.id || row.data_source !== 'IMP_AMERICA_BL_SEA') {
      throw new Error('Unsupported source or missing string record ID');
    }
    const result = clean(row)._cleaning;
    const n = result.normalized;
    const record = {
      source: row.data_source, id: row.id, source_index: index++,
      date: n.dates.source_date, buyer: n.buyer, supplier: n.supplier,
      origin: n.origin_country_code, destination: n.destination_country_code,
      bucket: result.default_business_bucket, product: result.classification_after.product_name,
      description: String(row.prod_desc ?? ''), hs_code: String(row.hs_code ?? ''),
      bill: String(row.sub_bill_no || row.master_bill_no || ''),
      rule_hash: ruleHash, human_verified: false,
      review_flags: result.classification_after.review_flags,
    };
    if (!process.stdout.write(JSON.stringify(record) + '\n')) await once(process.stdout, 'drain');
  }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
