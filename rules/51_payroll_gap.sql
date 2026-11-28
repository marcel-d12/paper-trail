-- note: the payroll run is posted by the system, so no user is named on these lines; the paid employee is the subject, not the suspect.
-- criterion: An employee's pay stops and starts again: the payroll months are not contiguous (everyone else is paid without a break from the first to the last month).
-- exoneration: none in the free data (unpaid leave or a rehire would show in the personnel file).
-- kind: cash_out
-- needs: role:payroll, employee:payroll
-- expect: who changed the payroll status or the bank details after the employee had left, and which account receives the pay
-- standard: ISA 240 (fictitious or terminated employees on the payroll), ISA 315
with p as (select employee_no, toStartOfMonth(assumeNotNull(d)) as m, entry_number, amt from entries where role = 'payroll' and employee_no != '' and d is not null),
     span as (select employee_no, min(m) as first_m, max(m) as last_m, uniqExact(m) as months,
                     dateDiff('month', min(m), max(m)) + 1 as expected, groupArray(m) as ms
              from p group by employee_no having months < expected),
     gap as (select s.employee_no as employee_no, s.first_m as first_m, s.last_m as last_m, s.months as months, s.expected as expected,
                    arrayMin(arrayFilter(x -> not has(s.ms, x), arrayMap(i -> addMonths(s.first_m, i), range(toUInt32(s.expected))))) as first_missing
             from span s)
select p.entry_number as entry_number, '' as user_id, p.amt as amount,
       concat('employee ', p.employee_no) as subject, 'employee' as subject_type,
       concat('Payroll of employee ', p.employee_no, ' for ', toString(p.m), ': paid from ', toString(g.first_m), ' to ', toString(g.last_m),
              ' but only in ', toString(g.months), ' of ', toString(g.expected), ' months; first month without pay ', toString(g.first_missing),
              '; this entry is pay after the break') as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from p join gap g on g.employee_no = p.employee_no
where p.m > g.first_missing
