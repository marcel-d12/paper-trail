-- criterion: Stock was written down outside a sale, and the write-down is far above this company's usual count adjustments (median and spread of all write-downs) or lies at a site where the records list no staff.
-- exoneration: none in the free data (needs the count sheets and movement records).
-- kind: cash_out
-- needs: role:stock_write_down
-- uses: record:staff
-- expect: the count sheet, the movement records and who signed the adjustment
-- standard: ISA 501 (inventory), ISA 240 (misappropriation of assets)
with w as (select *, extract(memo, '([A-Z]+-[0-9]+)\\s*$') as site from entries where role = 'stock_write_down'),
     c as (select quantileExact(0.5)(toFloat64(amt)) as med from w),
     s as (select (select med from c) as med, quantileExact(0.5)(abs(toFloat64(amt) - (select med from c))) as mad, count() as n from w)
select w.entry_number as entry_number, if(w.appr_id != '', w.appr_id, w.prep_id) as user_id, w.amt as amount,
       if(w.site != '', w.site, 'stock adjustments') as subject, 'site' as subject_type,
       concat(w.memo, ' | write-down of ', toString(w.amt), '; all ', toString((select n from s)), ' write-downs: median ', toString(round((select med from s), 2)),
              ', spread ', toString(round((select mad from s), 2)),
              if(n.code != '' and n.staff = 0 and n.scheme_ok = 1, concat('; the records list no staff at ', n.name, ' (', n.code, ')'), ''),
              ' | prepared by ', w.prep, ', approved by ', w.appr) as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from w left join site_names n on n.code = w.site
where toFloat64(w.amt) > (select med + {stock_mad:Float64} * 1.4826 * mad from s) or (n.code != '' and n.staff = 0 and n.scheme_ok = 1)
