-- criterion: A customer's payment arrives within days after the company itself paid out exactly the same amount to someone: the receipt may be funded by the company.
-- exoneration: none in the free data (needs the bank records of both payments and the agreement behind the payment out).
-- kind: profit_overstated
-- needs: role:customer_receipt, role:cash_out, party:customer_receipt
-- expect: the bank confirmation of the payment out and of the receipt: who received the company's money and where the customer's payment came from
-- standard: ISA 240 (fictitious revenue and round tripping), ISA 505
with rc as (select entry_number, party, assumeNotNull(d) as d, amt from entries where role = 'customer_receipt' and party != '' and d is not null),
     paid as (select entry_number as out_entry, party as payee, memo as out_memo, assumeNotNull(d) as out_d, amt as out_amt, prep_id as out_prep, appr_id as out_appr
              from entries where role = 'cash_out' and amt >= {funded_min_amount:Float64} and d is not null),
     m as (select r.entry_number as entry_number, r.party as party, r.amt as amt, r.d as d, o.out_entry as out_entry, o.payee as payee, o.out_memo as out_memo,
                  o.out_d as out_d, o.out_prep as out_prep, o.out_appr as out_appr
           from rc r join paid o on o.out_amt = r.amt
           where o.out_d <= r.d and r.d <= o.out_d + {funded_max_days:UInt32}),
     per as (select party, count() as k from m group by party)
select m.entry_number as entry_number, if(m.out_appr != '', m.out_appr, m.out_prep) as user_id, m.amt as amount,
       m.party as subject, 'customer' as subject_type,
       concat(m.party, ' paid ', toString(m.amt), ' on ', toString(m.d), '; ', toString(dateDiff('day', m.out_d, m.d)), ' day(s) earlier the company paid out the same amount (',
              m.out_entry, ': ', m.out_memo, '); ', toString(p.k), ' such match(es) for this customer') as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from m join per p on p.party = m.party
where p.k >= {funded_min_matches:UInt32}
