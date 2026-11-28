-- note: an aggravating circumstance for rule 25, kept as its own rule so that its weight is visible: both hit the same supplier and their ratios multiply.
-- note: the signals are a few typical invoices of the supplier (those nearest its median invoice amount), not its largest ones: any of them leads to the purchase order and the master record, and the flagged amount stays a typical exposure instead of the supplier's whole volume, which the detail states.
-- criterion: A supplier that is paid within days as a rule (rule 25) first appears in the ledger during the year: its first invoice comes at least a set number of days after the ledger starts, and with its number of invoices a supplier that had been there from the start would almost certainly show one earlier (the chance of so late a first invoice, with dates spread evenly, is below a set tail probability).
-- exoneration: An employee declared an interest in this supplier in the register on or before its first posting (a disclosed related party).
-- kind: cash_out
-- needs: role:supplier_invoice, role:supplier_payment, party:supplier_invoice, inv_ref:supplier_invoice, party:supplier_payment
-- uses: record:disclosures
-- expect: who brought the supplier in and when, the payment terms, who requested the orders and who owns the supplier
-- standard: ISA 240 (related-party and fictitious-vendor indicators), ISA 550
with s as (select * from supplier_pay_stats
           where paid_invoices >= {always_fast_min_invoices:UInt32}
             and company_median_days >= {always_fast_min_company_days:Float64}
             and median_days <= company_median_days * {always_fast_ratio:Float64}),
     late as (select f.party as party, f.first_day as first_day, f.invoices as invoices,
                     dateDiff('day', (select first_day from ledger_span), f.first_day) as waited,
                     pow(greatest(1 - waited / (select days from ledger_span), 0), f.invoices) as tail
              from supplier_first_seen f where f.party in (select party from s)),
     inv as (select e.entry_number as entry_number, e.party as party, e.amt as amt, e.appr_id as appr_id, e.prep_id as prep_id,
                    row_number() over (partition by e.party order by abs(e.amt - t.typical), e.entry_number) as rk
             from entries e join (select party, quantileExact(0.5)(amt) as typical from entries where role = 'supplier_invoice' group by party) t
                  on t.party = e.party
             where e.role = 'supplier_invoice'
               and e.party in (select party from late where waited >= {new_supplier_min_days:UInt32} and tail < {new_supplier_tail:Float64})),
     decl as (select d0.party as party, min(d0.filed_on) as first_filed, argMin(d0.employee, d0.filed_on) as declared_by,
                     argMin(d0.file, d0.filed_on) as reg_file, argMin(d0.line, d0.filed_on) as reg_line
              from (select party, assumeNotNull(filed) as filed_on, employee, file, line from declared_interests where filed is not null) d0
              group by d0.party)
select i.entry_number as entry_number, if(i.appr_id != '', i.appr_id, i.prep_id) as user_id, i.amt as amount,
       i.party as subject, 'supplier' as subject_type,
       concat(i.party, ': first seen in the ledger on ', toString(l.first_day), ', ', toString(l.waited), ' days after the ledger starts, and paid within days from then on; with ',
              toString(l.invoices), ' invoices a supplier present from the start would show so late a first invoice with probability ', toString(round(l.tail, 6))) as detail,
       toUInt8(ifNull(dc.party != '' and dc.first_filed <= l.first_day, 0)) as exonerated,
       if(exonerated = 1, concat('disclosed related party: ', dc.declared_by, ' declared an interest on ', toString(dc.first_filed),
                                 ', on or before the first posting on ', toString(l.first_day), ' (', dc.reg_file, ' line ', toString(dc.reg_line), ')'),
          'no declaration on or before the first posting') as exoneration
from inv i join late l on l.party = i.party
left join decl dc on dc.party = i.party
where i.rk <= {always_fast_max_signals:UInt32}
