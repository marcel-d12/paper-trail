-- note: each signal is a later entry of a group and names the person who entered THAT entry, not the one who entered the original. Of two entries, the one whose invoice number carries a suffix counts as the later one, then the later date.
-- criterion: The same supplier invoice (or the same supplier, amount and a suffixed invoice number) was entered or paid more than once.
-- exoneration: A refund or a correction entry for that supplier and invoice exists.
-- kind: cash_out
-- needs: role:supplier_invoice, role:supplier_payment, party:supplier_invoice, inv_ref:supplier_invoice
-- expect: who overrode the duplicate check and which bank account received the second payment
-- standard: ISA 240, ISA 330
with ap as (select entry_number, role, src, party, inv_ref, amt, prep_id, prep, ifNull(d, toDate('1970-01-01')) as d,
                   replaceRegexpOne(inv_ref, '-\\d$', '') as base_ref, toUInt8(match(inv_ref, '-\\d$')) as suffixed
            from entries where role in ('supplier_invoice', 'supplier_payment') and party != '' and inv_ref != ''),
     grp as (select role, any(src) as src, party, base_ref, amt, count() as n,
                    arraySort(groupArray((suffixed, d, entry_number, inv_ref, prep_id, prep))) as members
             from ap group by role, party, base_ref, amt having n > 1),
     fixes as (select party, replaceRegexpOne(inv_ref, '-\\d$', '') as base_ref, any(entry_number) as fix_entry, any(memo) as fix_memo
               from entries where party != '' and inv_ref != '' and role in ('supplier_credit', 'cash_in') group by party, base_ref)
select tupleElement(x, 3) as entry_number, tupleElement(x, 5) as user_id, g.amt as amount,
       g.party as subject, 'supplier' as subject_type,
       concat(g.src, ': ', g.party, ' ref ', tupleElement(x, 4), ' entered by ', tupleElement(x, 6), ' on ', toString(tupleElement(x, 2)),
              ' repeats ', tupleElement(g.members[1], 4), ' (', tupleElement(g.members[1], 3), ', entered by ', tupleElement(g.members[1], 6), ' on ',
              toString(tupleElement(g.members[1], 2)), ') for the same amount; entries of the group: ',
              arrayStringConcat(arrayMap(t -> tupleElement(t, 3), g.members), ', ')) as detail,
       toUInt8(f.fix_entry != '') as exonerated,
       if(f.fix_entry != '', concat('caught: ', f.fix_entry, ' ', f.fix_memo), 'no refund or correction found') as exoneration
from grp g array join arraySlice(g.members, 2) as x
left join fixes f on f.party = g.party and f.base_ref = g.base_ref
