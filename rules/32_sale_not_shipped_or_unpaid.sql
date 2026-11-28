-- criterion: A sale on a revenue account that normally comes with a shipment has no shipment entry naming its invoice; or a customer was invoiced repeatedly long ago and never paid or was credited anything.
-- exoneration: The invoice was posted in the last days of the data, so the shipment may follow.
-- kind: profit_overstated
-- needs: role:customer_invoice, party:customer_invoice
-- expect: the delivery note and the customer's order for this invoice, and who released it without shipment
-- standard: ISA 240 (revenue recognition and bill and hold), ISA 505
with rev as (select groupArray(account_code) as codes from account_roles where role = 'revenue'),
     inv as (select entry_number, party, doc, assumeNotNull(d) as d, amt, prep_id, appr_id, arrayFirst(c -> has((select codes from rev), c), cr) as rev_code
             from entries where role = 'customer_invoice' and d is not null),
     shipped as (select distinct arrayJoin(splitByChar(' ', memo)) as doc from entries where role = 'inventory_issue'),
     x as (select i.*, toUInt8(i.doc != '' and i.doc in (select doc from shipped)) as has_shipment from inv i),
     acc as (select rev_code, avg(has_shipment) as ship_share from x group by rev_code),
     last_day as (select max(assumeNotNull(e.d)) as last_d from entries e where e.d is not null),
     no_ship as (select x.entry_number as entry_number, if(x.appr_id != '', x.appr_id, x.prep_id) as user_id, x.amt as amount, x.party as subject,
                        concat(x.party, ' invoice ', x.doc, ' of ', toString(x.amt), ' on ', toString(x.d), ': no shipment entry names this invoice, while ',
                               toString(round(a.ship_share * 100, 1)), ' percent of the invoices on this revenue account have one') as detail,
                        toUInt8(x.d > (select last_d from last_day) - {ship_grace_days:UInt32}) as exonerated,
                        if(exonerated = 1, 'posted in the last days of the data; the shipment may follow', 'no shipment entry, and not a posting of the last days') as exoneration
                 from x join acc a on a.rev_code = x.rev_code
                 where x.has_shipment = 0 and a.ship_share >= 0.9),
     settled as (select party from entries where role in ('customer_receipt', 'credit_note') and party != '' group by party),
     old_inv as (select party, count() as n, sum(amt) as total, min(d) as first_d from inv
                 where d < (select last_d from last_day) - {unpaid_min_age_days:UInt32} group by party having n >= 2),
     unpaid as (select i.entry_number as entry_number, if(i.appr_id != '', i.appr_id, i.prep_id) as user_id, i.amt as amount, i.party as subject,
                       concat(i.party, ' invoice ', i.doc, ' of ', toString(i.amt), ' on ', toString(i.d), ': this customer was invoiced ', toString(o.n),
                              ' times (', toString(o.total), ' in total) more than ', toString({unpaid_min_age_days:UInt32}), ' days before the end of the data and never paid or was credited anything') as detail,
                       toUInt8(0) as exonerated, 'no receipt and no credit note for this customer in the whole ledger' as exoneration
                from inv i join old_inv o on o.party = i.party
                where i.party != '' and i.party not in (select party from settled) and i.d < (select last_d from last_day) - {unpaid_min_age_days:UInt32})
select entry_number, user_id, amount, subject, 'customer' as subject_type, detail, exonerated, exoneration from no_ship
union all
select entry_number, user_id, amount, subject, 'customer' as subject_type, detail, exonerated, exoneration from unpaid
