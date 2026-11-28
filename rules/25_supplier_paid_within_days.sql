-- note: this family is mostly look-alikes: a short delay is often simply the agreed payment term. One document decides, the purchase order or the supplier master record, both of which state the terms. The ratio is therefore modest; rule 20 (a supplier paid early against its OWN norm) is the sharper sibling.
-- note: the signals are a few typical invoices of the supplier (those nearest its median invoice amount), not its largest ones: any of them leads to the purchase order and the master record, and the flagged amount stays a typical exposure instead of the supplier's whole volume, which the detail states.
-- criterion: A supplier is paid within days as a rule, in a company whose suppliers are otherwise paid after weeks: the supplier's median delay from invoice to payment is at most a fixed share of the company's median over all suppliers.
-- exoneration: An employee declared an interest in this supplier in the register on or before its first posting (a disclosed related party). Whether the short delay is the agreed term is not in the free data.
-- kind: cash_out
-- needs: role:supplier_invoice, role:supplier_payment, party:supplier_invoice, inv_ref:supplier_invoice, party:supplier_payment
-- uses: record:disclosures
-- expect: the payment terms on the purchase order or in the supplier master record, who requested the order, who accepted the goods and who owns the supplier
-- standard: ISA 240 (related-party and fictitious-vendor indicators), ISA 550
with s as (select * from supplier_pay_stats
           where paid_invoices >= {always_fast_min_invoices:UInt32}
             and company_median_days >= {always_fast_min_company_days:Float64}
             and median_days <= company_median_days * {always_fast_ratio:Float64}),
     inv as (select e.entry_number as entry_number, e.party as party, e.amt as amt, e.appr_id as appr_id, e.prep_id as prep_id,
                    row_number() over (partition by e.party order by abs(e.amt - t.typical), e.entry_number) as rk
             from entries e join (select party, quantileExact(0.5)(amt) as typical from entries where role = 'supplier_invoice' group by party) t
                  on t.party = e.party
             where e.role = 'supplier_invoice' and e.party in (select party from s)),
     decl as (select d0.party as party, min(d0.filed_on) as first_filed, argMin(d0.employee, d0.filed_on) as declared_by,
                     argMin(d0.file, d0.filed_on) as reg_file, argMin(d0.line, d0.filed_on) as reg_line
              from (select party, assumeNotNull(filed) as filed_on, employee, file, line from declared_interests where filed is not null) d0
              group by d0.party)
select i.entry_number as entry_number, if(i.appr_id != '', i.appr_id, i.prep_id) as user_id, i.amt as amount,
       i.party as subject, 'supplier' as subject_type,
       concat(i.party, ': paid after a median of ', toString(s.median_days), ' days (', toString(s.min_days), ' to ', toString(s.max_days), ') over ',
              toString(s.paid_invoices), ' paid invoices of ', toString(round(s.paid_amount, 2)), ' in total; the company''s median over all suppliers is ',
              toString(s.company_median_days), ' days; first seen in the ledger on ', toString(f.first_day),
              '. The agreed payment term is not in the free data: the purchase order or the supplier master record states it.') as detail,
       toUInt8(ifNull(dc.party != '' and dc.first_filed <= f.first_day, 0)) as exonerated,
       if(exonerated = 1, concat('disclosed related party: ', dc.declared_by, ' declared an interest on ', toString(dc.first_filed),
                                 ', on or before the first posting on ', toString(f.first_day), ' (', dc.reg_file, ' line ', toString(dc.reg_line), ')'),
          'no declaration on or before the first posting; the payment terms are not in the free data') as exoneration
from inv i join s on s.party = i.party
left join supplier_first_seen f on f.party = i.party
left join decl dc on dc.party = i.party
where i.rk <= {always_fast_max_signals:UInt32}
