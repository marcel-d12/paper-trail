-- criterion: An accrual older than two months was never reversed.
-- exoneration: A reversal entry cites the accrual.
-- kind: profit_overstated
-- needs: account:accrued, role:journal
-- expect: the calculation behind the accrual and why it was not released
-- standard: ISA 540 (accounting estimates), ISA 240 (earnings management)
with acc as (select * from entries where role = 'journal' and has(cr_roles, 'accrued') and not has(dr_roles, 'accrued')),
     rev as (select ref_entry, any(entry_number) as rev_entry from entries where role = 'journal' and has(dr_roles, 'accrued') and ref_entry != '' group by ref_entry)
select a.entry_number as entry_number, a.prep_id as user_id, a.amt as amount,
       'accruals' as subject, 'process' as subject_type,
       concat(a.memo, ' posted ', toString(a.d), ' | approved by ', a.appr) as detail,
       toUInt8(0) as exonerated, 'no reversal cites this accrual' as exoneration
from acc a left join rev r on r.ref_entry = a.entry_number
where r.rev_entry = '' and a.d < (select max(d) from entries) - 62
