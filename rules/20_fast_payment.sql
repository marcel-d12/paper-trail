-- criterion: A supplier is paid early (within half its own usual days) far more often than the company-wide base rate (binomial test).
-- exoneration: none in the free data (needs the order, the goods receipt and who asked for early payment).
-- kind: cash_out
-- expect: who requested the order, who accepted the goods, who asked for early payment and who owns the supplier
-- standard: ISA 240 (related-party and fictitious-vendor indicators), ISA 550
with inv as (select party, inv_ref, min(d) as inv_d, any(entry_number) as inv_entry, any(appr_id) as appr_id, any(prep_id) as prep_id, sum(amt) as amt
             from entries where src = 'Accounts Payable' and has(cr, 'AP 001') and party != '' group by party, inv_ref),
     pay as (select party, inv_ref, min(d) as pay_d, any(entry_number) as pay_entry from entries where src = 'Cash Disbursements' group by party, inv_ref),
     j as (select i.party as party, i.inv_ref as inv_ref, i.inv_entry as inv_entry, i.appr_id as appr_id, i.prep_id as prep_id, i.amt as amt,
                  p.pay_entry as pay_entry, dateDiff('day', i.inv_d, p.pay_d) as days
           from inv i join pay p on p.party = i.party and p.inv_ref = i.inv_ref),
     per as (select party, quantileExact(0.5)(days) as med, count() as n from j group by party),
     e as (select j.party as party, j.inv_ref as inv_ref, j.inv_entry as inv_entry, j.appr_id as appr_id, j.prep_id as prep_id, j.amt as amt,
                  j.pay_entry as pay_entry, j.days as days, per.med as med, per.n as n, toUInt8(j.days <= per.med / 2) as early
           from j join per on per.party = j.party),
     tot as (select count() as n_all, sum(early) as k_all from e),
     sup as (select party, any(e.med) as med, toFloat64(count()) as n, toFloat64(sum(e.early)) as k,
                    greatest(ifNull(((select k_all from tot) - sum(e.early)) / ((select n_all from tot) - count()), 0), 1e-9) as p0
             from e group by party),
     flagged as (select party, med, n, k, p0,
                        arraySum(i -> exp(lgamma(n + 1) - lgamma(i + 1) - lgamma(n - i + 1) + i * log(p0) + (n - i) * log(1 - p0)),
                                 range(toUInt32(k), toUInt32(n) + 1)) as tail
                 from sup where k >= {fast_payment_min_early:UInt32})
select e.inv_entry as entry_number, if(e.appr_id != '', e.appr_id, e.prep_id) as user_id, e.amt as amount,
       e.party as subject, 'supplier' as subject_type,
       concat(e.party, ' inv ', e.inv_ref, ' paid after ', toString(e.days), ' days (payment ', e.pay_entry, '); this supplier is usually paid after ', toString(f.med),
              ' days; ', toString(toUInt32(f.k)), ' of its ', toString(toUInt32(f.n)), ' invoices were paid early, against a company base rate of ',
              toString(round(f.p0 * 100, 1)), ' percent (binomial tail ', toString(f.tail), ')') as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from e join flagged f on f.party = e.party
where e.early = 1 and f.tail < {fast_payment_tail:Float64}
