-- criterion: A sales invoice in the last weeks of the financial year is far larger than this company's invoices usually are (robust test on the logarithm of the amount), where year-end results and bonuses are decided.
-- exoneration: The customer paid at least the invoice amount after the invoice date and received no credit note after year-end.
-- kind: profit_overstated
-- needs: role:customer_invoice, party:customer_invoice
-- uses: record:staff
-- expect: the customer's order, the delivery record and the terms of this invoice; who gains from it (sales representative, bonus)
-- standard: ISA 240 (revenue recognition is a presumed fraud risk), ISA 560
with fy as (select toDate(concat(toString(toYear(quantileExact(0.5)(assumeNotNull(d)))), '-12-31')) as year_end from entries where d is not null),
     inv as (select entry_number, party, doc, assumeNotNull(d) as d, amt, prep_id, appr_id, sales_rep_no from entries where role = 'customer_invoice' and d is not null and amt > 0),
     c as (select quantileExact(0.5)(log(toFloat64(amt))) as med from inv),
     s as (select (select med from c) as med, quantileExact(0.5)(abs(log(toFloat64(amt)) - (select med from c))) as mad from inv),
     paid as (select party, groupArray((assumeNotNull(d), toFloat64(amt))) as receipts from entries where role = 'customer_receipt' and party != '' and d is not null group by party),
     cn as (select party, sum(amt) as cn_after from entries where role = 'credit_note' and d > (select year_end from fy) group by party),
     rep as (select employee_no, any(person_id) as person_id, any(name) as name from std_staff where employee_no != '' group by employee_no)
select i.entry_number as entry_number, multiIf(r.person_id != '', r.person_id, i.appr_id != '', i.appr_id, i.prep_id) as user_id, i.amt as amount,
       i.party as subject, 'customer' as subject_type,
       concat(i.party, ' invoice ', i.doc, ' of ', toString(i.amt), ' on ', toString(i.d), ', ', toString(dateDiff('day', i.d, (select year_end from fy))),
              ' day(s) before year-end: ', toString(round(exp(log(toFloat64(i.amt)) - (select med from s)), 1)), ' times the median invoice of ',
              toString(round(exp((select med from s)), 2)), if(i.sales_rep_no != '', concat('; sales representative ', i.sales_rep_no, if(r.name != '', concat(' (', r.name, ')'), '')), ''),
              '; received from this customer after the invoice date: ', toString(round(arraySum(x -> if(x.1 >= i.d, x.2, 0), p.receipts), 2)),
              '; credited after year-end: ', toString(cn.cn_after)) as detail,
       toUInt8(arraySum(x -> if(x.1 >= i.d, x.2, 0), p.receipts) >= toFloat64(i.amt) and cn.cn_after = 0) as exonerated,
       if(exonerated = 1, 'the customer paid at least this amount after the invoice date and got no credit after year-end',
          'not collected in full by the end of the data, or credited after year-end') as exoneration
from inv i left join paid p on p.party = i.party left join cn on cn.party = i.party left join rep r on r.employee_no = i.sales_rep_no
where i.d > (select year_end from fy) - {year_end_days:UInt32} and i.d <= (select year_end from fy)
  and log(toFloat64(i.amt)) > (select med + {year_end_mad:Float64} * 1.4826 * mad from s)
