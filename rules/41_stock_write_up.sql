-- criterion: A stock count raised the book stock (a write-up): stock that is counted but that the movement records do not support. Write-ups are rare against write-downs in this company's own counts.
-- exoneration: none in the free data (needs the signed count sheet and the movement records of the items).
-- kind: profit_overstated
-- needs: role:stock_write_up
-- uses: record:staff
-- expect: the signed count sheet and the movement records of the counted items; who counted and who signed
-- standard: ISA 501 (attendance at the count), ISA 240 (overstated inventory)
with u as (select *, extract(memo, '([A-Z]+-[0-9]+)\\s*$') as site from entries where role = 'stock_write_up'),
     t as (select countIf(role = 'stock_write_up') as ups, countIf(role = 'stock_write_down') as downs from entries)
select u.entry_number as entry_number, if(u.appr_id != '', u.appr_id, u.prep_id) as user_id, u.amt as amount,
       if(u.site != '', u.site, 'stock adjustments') as subject, 'site' as subject_type,
       concat(u.memo, ' | write-up of ', toString(u.amt), '; ', toString((select ups from t)), ' write-ups against ', toString((select downs from t)), ' write-downs in the ledger',
              if(n.code != '' and n.staff = 0 and n.scheme_ok = 1, concat('; the records list no staff at ', n.name, ' (', n.code, ')'), ''),
              ' | prepared by ', u.prep, ', approved by ', u.appr) as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from u left join site_names n on n.code = u.site
