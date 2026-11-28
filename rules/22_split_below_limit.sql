-- criterion: A supplier's invoices bunch just under an approval limit of the authority matrix: far more of them fall in the ten percent below the limit than in the ten percent above it, measured against the same ratio for all other suppliers (binomial test).
-- exoneration: none in the free data (needs the purchase orders: one requirement split into several orders, and who requested them; the ledger does not name the requester).
-- kind: control_breach
-- needs: role:supplier_invoice, party:supplier_invoice, record:staff, record:authority
-- expect: the purchase orders: one requirement split into several orders, and who requested them
-- standard: ISA 240 (circumvention of authorisation limits)
with lims as (select distinct approval_limit as lim from person_limits where approval_limit > 0 and approval_limit < 1e17),
     inv as (select entry_number, party, amt, d, appr_id, prep_id from entries where role = 'supplier_invoice' and party != ''),
     band as (select i.entry_number as entry_number, i.party as party, i.amt as amt, i.d as d, i.appr_id as appr_id, i.prep_id as prep_id,
                     l.lim as lim, toUInt8(i.amt < l.lim) as below
              from inv i cross join lims l where i.amt >= 0.9 * l.lim and i.amt < 1.1 * l.lim),
     tot as (select lim, count() as n_all, sum(below) as k_all from band group by lim),
     sup as (select b.party as party, b.lim as lim, toFloat64(count()) as n, toFloat64(sum(b.below)) as k,
                    greatest(least(ifNull((any(t.k_all) - sum(b.below)) / nullIf(any(t.n_all) - count(), 0), 0.5), 1 - 1e-9), 1e-9) as p0
             from band b join tot t on t.lim = b.lim group by b.party, b.lim),
     flagged as (select party, lim, n, k, p0,
                        arraySum(i -> exp(lgamma(n + 1) - lgamma(i + 1) - lgamma(n - i + 1) + i * log(p0) + (n - i) * log(1 - p0)),
                                 range(toUInt32(k), toUInt32(n) + 1)) as tail
                 from sup where k >= {split_min_below:UInt32})
select b.entry_number as entry_number, if(b.appr_id != '', b.appr_id, b.prep_id) as user_id, b.amt as amount,
       b.party as subject, 'supplier' as subject_type,
       concat(b.party, ' invoice of ', toString(b.amt), ' on ', toString(b.d), ': just under the approval limit ', toString(f.lim), '; ',
              toString(toUInt32(f.k)), ' of this supplier''s ', toString(toUInt32(f.n)), ' invoices within ten percent of that limit lie below it, against ',
              toString(round(f.p0 * 100, 1)), ' percent for all other suppliers (binomial tail ', toString(f.tail), ')') as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from band b join flagged f on f.party = b.party and f.lim = b.lim
where b.below = 1 and f.tail < {split_tail:Float64}
