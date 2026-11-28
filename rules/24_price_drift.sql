-- criterion: One supplier's invoice amounts rise steadily through the year, far more than those of the other suppliers (rank correlation of amount with time, set against the median and spread of all suppliers), and its late invoices are larger than its early ones.
-- exoneration: none in the free data. The ledger shows only invoice totals; whether the unit price of the same item rises, and who approved each price, is only visible on the purchase orders and invoices.
-- kind: cash_out
-- needs: role:supplier_invoice, party:supplier_invoice
-- expect: purchase orders and invoices of this supplier early and late in the year: unit prices of the same item, and who approved them
-- standard: ISA 240 (kickbacks and overbilling), ISA 500
with inv as (select party, entry_number, assumeNotNull(d) as d, amt, appr_id, prep_id from entries where role = 'supplier_invoice' and party != '' and d is not null),
     t as (select party, count() as n, quantileExact(0.33)(d) as d1, quantileExact(0.67)(d) as d2,
                  rankCorr(toFloat64(toRelativeDayNum(d)), toFloat64(amt)) as rho
           from inv group by party having n >= {price_drift_min_invoices:UInt32}),
     m as (select i.party as party, any(t.rho) as rho, any(t.n) as n, any(t.d2) as d2,
                  quantileExactIf(0.5)(i.amt, i.d <= t.d1) as early_med, quantileExactIf(0.5)(i.amt, i.d >= t.d2) as late_med
           from inv i join t on t.party = i.party group by i.party),
     c as (select quantileExact(0.5)(rho) as med_rho from m),
     s as (select (select med_rho from c) as med_rho, quantileExact(0.5)(abs(rho - (select med_rho from c))) as mad_rho from m)
select i.entry_number as entry_number, if(i.appr_id != '', i.appr_id, i.prep_id) as user_id, i.amt as amount,
       i.party as subject, 'supplier' as subject_type,
       concat(i.party, ' invoice of ', toString(i.amt), ' on ', toString(i.d), ': amounts of this supplier rise through the year (rank correlation ',
              toString(round(m.rho, 2)), ' over ', toString(m.n), ' invoices; all suppliers: median ', toString(round((select med_rho from s), 2)),
              ', spread ', toString(round((select mad_rho from s), 2)), '); median invoice early ', toString(m.early_med), ', late ', toString(m.late_med)) as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from inv i join m on m.party = i.party
where m.rho >= {price_drift_min_rho:Float64} and m.late_med > m.early_med and i.d >= m.d2
  and m.rho > (select med_rho + {price_drift_mad:Float64} * 1.4826 * mad_rho from s)
