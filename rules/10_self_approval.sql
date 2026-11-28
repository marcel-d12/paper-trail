-- criterion: The same person prepared and approved an entry.
-- exoneration: A written delegation to that person covers the posting date (policy: journals outside the workflow only under a written delegation).
-- standard: ISA 240 (management override of controls), ISA 315 (segregation of duties)
select e.entry_number as entry_number, e.prep_id as user_id, e.amt as amount,
       concat(e.src, ': ', e.memo) as detail,
       toUInt8(countIf(w.to_id != '' and e.d between w.valid_from and w.valid_to) > 0) as exonerated,
       if(exonerated = 1, concat('delegation covers ', toString(e.d), ': ', any(w.scope), ' (', any(w.file), ' line ', toString(any(w.line)), ')'),
          'no delegation covers the posting date') as exoneration
from entries e
left join delegation_windows w on w.to_id = e.prep_id and e.d between w.valid_from and w.valid_to
where e.prep_id != '' and e.prep_id = e.appr_id
group by e.entry_number, e.prep_id, e.amt, e.src, e.memo, e.d
