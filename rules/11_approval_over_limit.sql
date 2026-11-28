-- criterion: The approver's limit in the authority matrix is below the entry amount.
-- exoneration: A delegation from a person with a sufficient limit covers the posting date.
-- standard: ISA 315 (authorisation controls), ISA 240
select e.entry_number as entry_number, e.appr_id as user_id, e.amt as amount,
       concat(e.src, ': ', e.memo, ' | approver limit ', toString(any(p.approval_limit))) as detail,
       toUInt8(countIf(g.approval_limit >= e.amt) > 0) as exonerated,
       if(exonerated = 1, concat('delegated by a person with limit ', toString(max(g.approval_limit))), 'no sufficient delegation on the posting date') as exoneration
from entries e
join person_limits p on p.person_id = e.appr_id
left join delegation_windows w on w.to_id = e.appr_id and e.d between w.valid_from and w.valid_to
left join person_limits g on g.person_id = w.from_id
where e.appr_id != '' and e.amt > p.approval_limit
group by e.entry_number, e.appr_id, e.amt, e.src, e.memo
