-- criterion: A supplier invoices the same odd amount a second time within weeks under another invoice number (a suffix, a prefix, swapped digits or a new number), and the supplier has several such pairs. The second invoice of each pair and its payment are listed.
-- exoneration: none in the free data. The supplier may bill each stage of an order at the same amount (the order and the mails say so); whether the second payment went to the supplier's own account, and whether a bank notice switched the account and who filed it, stands only in the documents.
-- kind: cash_out
-- needs: role:supplier_invoice, role:supplier_payment, party:supplier_invoice, inv_ref:supplier_invoice
-- expect: for the payment of the second invoice: the beneficiary account against the supplier master, the holder of that account, the supplier's bank change notices and who filed them
-- standard: ISA 240 (duplicate and diverted payments), ISA 505
with inv as (select entry_number, party, inv_ref, amt, prep_id, prep, appr, assumeNotNull(d) as d
             from entries where role = 'supplier_invoice' and party != '' and inv_ref != '' and d is not null and amt != round(amt)),
     pairs as (select party, amt, min(d) as first_d, max(d) as second_d, argMin(inv_ref, d) as first_ref, argMax(inv_ref, d) as second_ref,
                      argMin(entry_number, d) as first_entry, argMax(entry_number, d) as second_entry
               from inv group by party, amt
               having count() = 2 and first_ref != second_ref and dateDiff('day', first_d, second_d) <= {repeat_invoice_max_days:UInt32}),
     per as (select party, count() as k from pairs group by party having k >= {repeat_invoice_min_pairs:UInt32}),
     hits as (select p.party as party, p.amt as amt, p.first_ref as first_ref, p.second_ref as second_ref, p.first_entry as first_entry,
                     p.second_entry as second_entry, p.first_d as first_d, p.second_d as second_d, per.k as k
              from pairs p join per on per.party = p.party)
select e.entry_number as entry_number, e.prep_id as user_id, e.amt as amount,
       h.party as subject, 'supplier' as subject_type,
       concat(if(e.role = 'supplier_payment', 'Payment of invoice ', 'Invoice '), h.second_ref, ' of ', toString(h.amt), ' (', toString(h.second_d), '): the same amount as ',
              h.first_ref, ' (', h.first_entry, ', ', toString(h.first_d), ') under another number; ', toString(h.k),
              ' such pairs at this supplier | entered by ', e.prep, ', approved by ', e.appr) as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from hits h
join entries e on e.party = h.party and e.inv_ref = h.second_ref and e.role in ('supplier_invoice', 'supplier_payment')
