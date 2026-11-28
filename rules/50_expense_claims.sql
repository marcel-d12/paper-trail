-- criterion: An employee's claims fall just under the second-approval threshold of the expenses policy far more often than the company-wide base rate (binomial test), or the same odd amount was claimed twice.
-- exoneration: The overclaimed amount of that claim was repaid.
-- kind: cash_out
-- expect: the receipts behind the claim, what was actually spent, and who approved it
-- standard: ISA 240 (misappropriation through expense reimbursement)
with lim as (select assumeNotNull(max(value)) as second_approval, assumeNotNull(min(value)) as receipt_from, throwIf(count() = 0, 'no second-approval threshold found in the policy records') as _ok
             from policy_values where label ilike 'second approval%' or label ilike 'receipt required%'),
     c as (select *, toUInt8(ifNull(amt >= 0.9 * (select second_approval from lim) and amt < (select second_approval from lim), 0)) as near
           from entries where src = 'Expense Claims' and has(cr, 'CASH 001') and employee_no != ''),
     tot as (select count() as n_all, sum(near) as k_all from c),
     emp as (select employee_no, toFloat64(count()) as n, toFloat64(sum(near)) as k,
                    greatest(ifNull(((select k_all from tot) - sum(near)) / ((select n_all from tot) - count()), 0), 1e-9) as p0
             from c group by employee_no),
     flagged as (select employee_no, n, k, p0,
                        arraySum(i -> exp(lgamma(n + 1) - lgamma(i + 1) - lgamma(n - i + 1) + i * log(p0) + (n - i) * log(1 - p0)),
                                 range(toUInt32(k), toUInt32(n) + 1)) as tail
                 from emp where k >= {expense_min_near:UInt32}),
     twice as (select a.entry_number as entry_number, any(b.entry_number) as other
               from c a join c b on b.employee_no = a.employee_no and b.amt = a.amt
               where b.entry_number < a.entry_number and ifNull(a.amt >= (select receipt_from from lim), 0) and a.amt != round(a.amt)
               group by a.entry_number),
     repaid as (select doc, any(entry_number) as fix from entries where src = 'Expense Claims' and has(dr, 'CASH 001') group by doc)
select c.entry_number as entry_number, ifNull(nullIf(s.person_id, ''), c.prep_id) as user_id, c.amt as amount,
       concat('employee ', c.employee_no) as subject, 'employee' as subject_type,
       concat('Claim ', c.doc, ' of ', toString(c.amt), ' by employee ', c.employee_no,
              if(t.other != '', concat(': same amount as ', t.other, '; '), ': '),
              if(f.employee_no != '' and c.near = 1,
                 concat('just under the second-approval threshold of ', toString((select second_approval from lim)), '; ', toString(toUInt32(f.k)), ' of ', toString(toUInt32(f.n)),
                        ' claims of this employee fall in that band, against a company base rate of ', toString(round(f.p0 * 100, 1)), ' percent (binomial tail ', toString(f.tail), '); '), ''),
              'approved by ', c.appr) as detail,
       toUInt8(r.fix != '') as exonerated,
       if(r.fix != '', concat('repayment recorded: ', r.fix), 'no repayment recorded') as exoneration
from c
left join (select * from flagged where tail < {expense_tail:Float64}) f on f.employee_no = c.employee_no
left join twice t on t.entry_number = c.entry_number
left join repaid r on r.doc = c.doc
left join rec_company_staff_directory s on s.employee_no = c.employee_no
where (f.employee_no != '' and c.near = 1) or t.other != ''
