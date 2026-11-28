-- criterion: Several invoices of one supplier within seven days, each within the approver's limit, together above it.
-- exoneration: none in the free data (needs the purchase orders).
-- kind: control_breach
-- expect: the purchase orders: one requirement split into several orders, and who requested them
-- standard: ISA 240 (circumvention of authorisation limits)
with ap as (select e.*, p.approval_limit as lim from entries e join person_limits p on p.person_id = e.appr_id
            where e.src = 'Accounts Payable' and has(e.cr, 'AP 001') and p.approval_limit < 1e17 and p.approval_limit > 0),
     w as (select a.entry_number as entry_number, a.appr_id as appr_id, a.party as party, a.amt as amt, a.lim as lim, a.d as d,
                  count() as n, sum(b.amt) as total, groupArray(b.entry_number) as ids
           from ap a join ap b on b.party = a.party and b.appr_id = a.appr_id
           where b.d between a.d and a.d + 7 and a.amt >= 0.8 * a.lim and b.amt >= 0.8 * b.lim
           group by a.entry_number, a.appr_id, a.party, a.amt, a.lim, a.d)
select entry_number, appr_id as user_id, total as amount,
       party as subject, 'supplier' as subject_type,
       concat(party, ': ', toString(n), ' invoices from ', toString(d), ' within 7 days, each between 80 and 100 percent of the limit ', toString(lim), ': ', arrayStringConcat(ids, ', ')) as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from w where n >= 2 and total > lim
