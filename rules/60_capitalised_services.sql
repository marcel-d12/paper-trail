-- criterion: An invoice of a services supplier was booked as a fixed asset.
-- exoneration: none in the free data (needs the investment request).
-- kind: profit_overstated
-- expect: the investment request and what was actually bought
-- standard: ISA 240 (improper capitalisation of expenses), ISA 540
select e.entry_number as entry_number, if(e.appr_id != '', e.appr_id, e.prep_id) as user_id, e.amt as amount,
       e.party as subject, 'supplier' as subject_type,
       concat(e.memo, ' | supplier category ', s.category, ' | approved by ', e.appr) as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from entries e join rec_company_supplier_list s on s.name = e.party
where has(e.dr, 'FIXED ASSET 001') and s.category not in ('equipment', 'goods')
