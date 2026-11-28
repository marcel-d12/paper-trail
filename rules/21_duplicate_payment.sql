-- criterion: The same supplier invoice (or the same supplier, amount and a suffixed invoice number) was entered or paid more than once.
-- exoneration: A refund or a correction entry for that supplier and invoice exists.
-- kind: cash_out
-- expect: who overrode the duplicate check and which bank account received the second payment
-- standard: ISA 240, ISA 330
with ap as (select *, replaceRegexpOne(inv_ref, '-\\d$', '') as base_ref from entries
            where src in ('Accounts Payable', 'Cash Disbursements') and party != '' and not match(memo, '^Correction')),
     grp as (select src, party, base_ref, amt, count() as n, groupArray(entry_number) as ids, groupArray(inv_ref) as refs,
                    groupArray(prep_id) as preps, min(d) as d1, max(d) as d2
             from ap group by src, party, base_ref, amt having n > 1),
     fixes as (select party, replaceRegexpOne(inv_ref, '-\\d$', '') as base_ref, any(entry_number) as fix_entry, any(memo) as fix_memo
               from entries where match(memo, '^(Refund|Correction)') or (src = 'Accounts Payable' and has(dr, 'AP 001')) group by party, base_ref)
select arrayJoin(arraySlice(g.ids, 2)) as entry_number, g.preps[1] as user_id, g.amt as amount,
       g.party as subject, 'supplier' as subject_type,
       concat(g.src, ': ', g.party, ' refs ', arrayStringConcat(g.refs, ', '), ' entries ', arrayStringConcat(g.ids, ', '), ' between ', toString(g.d1), ' and ', toString(g.d2)) as detail,
       toUInt8(f.fix_entry != '') as exonerated,
       if(f.fix_entry != '', concat('caught: ', f.fix_entry, ' ', f.fix_memo), 'no refund or correction found') as exoneration
from grp g left join fixes f on f.party = g.party and f.base_ref = g.base_ref
