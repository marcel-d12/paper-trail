-- criterion: An invoice of a supplier whose invoices are otherwise booked as expenses or stock was booked as a fixed asset (the supplier's own usual booking is the base rate).
-- exoneration: none in the free data (needs the investment request).
-- kind: profit_overstated
-- needs: role:supplier_invoice, party:supplier_invoice, account:fixed_assets
-- expect: the investment request and what was actually bought
-- standard: ISA 240 (improper capitalisation of expenses), ISA 540
with inv as (select *, toUInt8(has(dr_roles, 'fixed_assets')) as cap from entries where role = 'supplier_invoice' and party != ''),
     per as (select party, count() as n, sum(cap) as k from inv group by party)
select i.entry_number as entry_number, if(i.appr_id != '', i.appr_id, i.prep_id) as user_id, i.amt as amount,
       i.party as subject, 'supplier' as subject_type,
       concat(i.memo, ' | booked as a fixed asset; only ', toString(p.k), ' of this supplier''s ', toString(p.n), ' invoices are | approved by ', i.appr) as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from inv i join per p on p.party = i.party
where i.cap = 1 and p.n >= 5 and p.k / p.n <= 0.2
