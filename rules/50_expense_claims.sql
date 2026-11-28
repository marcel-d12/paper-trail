-- criterion: An employee's expense claims are far above those of colleagues (robust: median and MAD of yearly totals), or the same amount was claimed twice within 30 days.
-- exoneration: An overclaimed amount was repaid.
-- standard: ISA 240 (misappropriation through expense reimbursement)
with claims as (select * from entries where src = 'Expense Claims' and has(cr, 'CASH 001')),
     tot as (select employee_no, sum(amt) as total, count() as n from claims group by employee_no),
     stats as (select quantileExact(0.5)(total) as med, quantileExact(0.5)(abs(total - (select quantileExact(0.5)(total) from tot))) as mad from tot),
     dup as (select a.entry_number as entry_number, a.employee_no as employee_no, a.amt as amt, any(b.entry_number) as other
             from claims a join claims b on b.employee_no = a.employee_no and b.amt = a.amt
             where b.entry_number < a.entry_number and dateDiff('day', b.d, a.d) between 0 and 30 group by a.entry_number, a.employee_no, a.amt),
     repaid as (select employee_no, any(entry_number) as fix from entries where src = 'Expense Claims' and has(dr, 'CASH 001') group by employee_no)
select c.entry_number as entry_number, ifNull(nullIf(s.person_id, ''), c.prep_id) as user_id, c.amt as amount,
       concat('Claim by employee ', c.employee_no, ': ',
              if(d.other != '', concat('same amount as ', d.other, ' within 30 days; '), ''),
              'yearly total ', toString(t.total), ' in ', toString(t.n), ' claims; median ', toString((select med from stats)), ', MAD ', toString((select mad from stats)), '; approved by ', c.appr) as detail,
       toUInt8(r.fix != '') as exonerated,
       if(r.fix != '', concat('repayment recorded: ', r.fix), 'no repayment recorded') as exoneration
from claims c
join tot t on t.employee_no = c.employee_no
left join dup d on d.entry_number = c.entry_number
left join repaid r on r.employee_no = c.employee_no
left join rec_company_staff_directory s on s.employee_no = c.employee_no
where d.other != '' or t.total > (select med + 6 * 1.4826 * mad from stats)
