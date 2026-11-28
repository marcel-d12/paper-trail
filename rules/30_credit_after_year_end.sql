-- criterion: A customer was invoiced in the last three weeks of the financial year and credited after it (the financial year is taken as the calendar year that holds most postings).
-- exoneration: The credited amount is small against the year-end invoices of that customer.
-- kind: profit_overstated
-- needs: role:customer_invoice, role:credit_note, party:customer_invoice
-- expect: the delivery record and the credit note request: was the year-end sale real, and who asked for the credit
-- standard: ISA 240 (revenue recognition is a presumed fraud risk), ISA 560
with fy as (select toDate(concat(toString(toYear(quantileExact(0.5)(assumeNotNull(d)))), '-12-31')) as year_end from entries where d is not null),
     late as (select party, sum(amt) as inv_amt, count() as n_inv, groupArray(entry_number) as ids, any(prep_id) as prep_id, groupUniqArray(appr_id) as apprs, groupUniqArray(sales_rep_no) as reps
              from entries where role = 'customer_invoice' and d > (select year_end from fy) - 21 and d <= (select year_end from fy) group by party),
     cn as (select party, sum(amt) as cn_amt, groupArray(entry_number) as cn_ids, any(prep_id) as cn_prep, groupUniqArray(appr_id) as cn_apprs
            from entries where role = 'credit_note' and d > (select year_end from fy) group by party)
select arrayJoin(cn.cn_ids) as entry_number, arrayFirst(x -> x != '', arrayConcat(cn.cn_apprs, late.apprs, [late.prep_id])) as user_id, cn.cn_amt as amount,
       late.party as subject, 'customer' as subject_type,
       concat(late.party, ': invoiced ', toString(late.inv_amt), ' in the last three weeks of the year in ', toString(late.n_inv), ' invoices (', arrayStringConcat(arraySlice(late.ids, 1, 6), ', '), '), credited ', toString(cn.cn_amt), ' after year-end; sales rep ', arrayStringConcat(late.reps, ',')) as detail,
       toUInt8(cn.cn_amt < 0.25 * late.inv_amt) as exonerated,
       if(exonerated = 1, 'credit is under a quarter of the year-end invoices', 'credit reverses a large share of the year-end invoices') as exoneration
from late join cn on cn.party = late.party
