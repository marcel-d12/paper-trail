-- criterion: A customer was invoiced in the last weeks of the financial year and credited in the first weeks after it.
-- exoneration: The credited amount is small against the year-end invoices of that customer.
-- kind: profit_overstated
-- expect: the delivery record and the credit note request: was the year-end sale real, and who asked for the credit
-- standard: ISA 240 (revenue recognition is a presumed fraud risk), ISA 560
with fy as (select toYear(quantileExact(0.5)(d)) as y from entries),
     late as (select party, sum(amt) as inv_amt, count() as n_inv, groupArray(entry_number) as ids, any(prep_id) as prep_id, groupUniqArray(appr_id) as apprs, groupUniqArray(sales_rep_no) as reps
              from entries where src = 'Sales' and has(dr, 'AR 001') and toYear(d) = (select y from fy) and toMonth(d) = 12 and toDayOfMonth(d) >= 10 group by party),
     cn as (select party, sum(amt) as cn_amt, groupArray(entry_number) as cn_ids, any(prep_id) as cn_prep, groupUniqArray(appr_id) as cn_apprs
            from entries where src = 'Sales' and has(cr, 'AR 001') and toYear(d) = (select y from fy) + 1 group by party)
select arrayJoin(cn.cn_ids) as entry_number, arrayFirst(x -> x != '', arrayConcat(cn.cn_apprs, late.apprs, [late.prep_id])) as user_id, cn.cn_amt as amount,
       late.party as subject, 'customer' as subject_type,
       concat(late.party, ': invoiced ', toString(late.inv_amt), ' after 10 December in ', toString(late.n_inv), ' invoices (', arrayStringConcat(arraySlice(late.ids, 1, 6), ', '), '), credited ', toString(cn.cn_amt), ' after year-end; sales rep ', arrayStringConcat(late.reps, ',')) as detail,
       toUInt8(cn.cn_amt < 0.25 * late.inv_amt) as exonerated,
       if(exonerated = 1, 'credit is under a quarter of the year-end invoices', 'credit reverses a large share of the year-end invoices') as exoneration
from late join cn on cn.party = late.party
