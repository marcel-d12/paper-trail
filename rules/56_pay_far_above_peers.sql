-- note: the payroll run is posted by the system, so no user is named on these lines; the paid person is the subject, not necessarily the suspect. The second mark (a new joiner with a flat pay) was added after the practice case: an employee record created by the same person as the first one was paid the highest amount of his title, but not far enough above it for the robust distance; what both records shared was a pay that never moved and no expense claim.
-- criterion: An employee's regular pay lies far above the pay of everybody else with the same title (robust distance from the median of that title), month after month; or an employee who joined within the period is paid exactly the same amount every month, at or above the title's median, in a title where the pay of nearly everybody else varies, and never filed an expense claim.
-- exoneration: none in the free data. A seniority or allowance that explains the rate would stand in the personnel file.
-- kind: cash_out
-- needs: role:payroll, employee:payroll, record:staff, field:staff.employee_no
-- uses: role:expense_claim
-- expect: the personnel file (who created the record, hire date, pay rate), the bank details on file (who holds the account that is paid) and the time records
-- standard: ISA 240 (fictitious employees on the payroll), ISA 520 (analytical procedures)
with pay as (select employee_no, entry_number, amt, d from entries where role = 'payroll' and employee_no != ''),
     own as (select employee_no, quantileExact(0.5)(toFloat64(amt)) as med, count() as months,
                    uniqExact(round(toFloat64(amt), 2)) as amounts, min(d) as first_pay from pay group by employee_no),
     span as (select min(d) as first_run from pay),
     claimants as (select distinct employee_no from entries where role = 'expense_claim' and employee_no != ''),
     st as (select t.employee_no as employee_no, any(t.title) as job, any(t._file) as file, any(t._line) as line from std_staff t where t.employee_no != '' and t.title != '' group by t.employee_no),
     joined as (select o.employee_no as employee_no, o.med as med, o.months as months, o.amounts as amounts, o.first_pay as first_pay,
                       s.job as title, s.file as file, s.line as line
                from own o join st s on s.employee_no = o.employee_no),
     peer as (select title, quantileExact(0.5)(med) as title_med, count() as people,
                     countIf(amounts = 1 and months >= {flat_pay_min_months:UInt32}) as flat_people
              from joined group by title having people >= {pay_outlier_min_peers:UInt32}),
     spread as (select j.title as title, quantileExact(0.5)(abs(j.med - p.title_med)) as mad from joined j join peer p on p.title = j.title group by j.title),
     flagged as (select j.employee_no as employee_no, j.med as med, j.months as months, j.title as title, j.file as file, j.line as line, j.first_pay as first_pay,
                        p.title_med as title_med, p.people as people, p.flat_people as flat_people,
                        (j.med - p.title_med) / greatest(1.4826 * s.mad, 0.01 * p.title_med) as z,
                        toUInt8(j.amounts = 1 and j.months >= {flat_pay_min_months:UInt32}
                                and p.flat_people <= {flat_pay_max_share:Float64} * p.people
                                and j.first_pay > (select first_run from span) + {flat_pay_new_after_days:UInt32}
                                and j.med >= p.title_med
                                and j.employee_no not in (select employee_no from claimants)) as flat_new
                 from joined j join peer p on p.title = j.title join spread s on s.title = j.title)
select p.entry_number as entry_number, '' as user_id, p.amt as amount,
       concat('employee ', p.employee_no) as subject, 'employee' as subject_type,
       concat('Payroll of employee ', p.employee_no, ' on ', toString(p.d), ': a typical month pays ', toString(round(f.med, 2)), ', the median of the ', toString(f.people),
              ' employees with the title ', f.title, ' is ', toString(round(f.title_med, 2)), ' (robust distance ', toString(round(f.z, 1)), ')',
              if(f.flat_new = 1, concat('; first paid on ', toString(f.first_pay), ' and paid the same amount to the cent in every month, which holds for ',
                                        toString(f.flat_people), ' of the ', toString(f.people), ' employees with that title; no expense claim was ever filed'), ''),
              '; paid in ', toString(f.months), ' month(s); staff record ', f.file, ' line ', toString(f.line)) as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from pay p join flagged f on f.employee_no = p.employee_no
where (f.z >= {pay_outlier_distance:Float64} and f.med >= {pay_outlier_ratio:Float64} * f.title_med) or f.flat_new = 1
