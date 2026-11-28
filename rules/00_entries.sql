-- setup: one row per ledger entry, with the counterparty parsed from the memo.
drop table if exists entries;
create table entries engine = MergeTree order by entry_number as
with base as (
    select entry_number,
           any(l.source) as src, any(l.memo) as memo, any(l.document_number) as doc, any(l.posting_date_d) as d,
           sum(l.debit_d) as amt,
           any(l.preparer) as prep, any(l.preparer_id) as prep_id, any(l.approver) as appr, any(l.approver_id) as appr_id,
           arraySort(groupUniqArrayIf(l.account_code, l.amount > 0)) as dr,
           arraySort(groupUniqArrayIf(l.account_code, l.amount < 0)) as cr,
           count() as n_lines, min(l._line) as first_line
    from ledger l group by entry_number
)
select *,
       multiIf(
           match(memo, '^Correction of keying error - .+ inv '), extract(memo, '^Correction of keying error - (.+) inv '),
           match(memo, '^AP pymt - .+ inv '), extract(memo, '^AP pymt - (.+) inv '),
           match(memo, '^Refund - .+ duplicate pymt'), extract(memo, '^Refund - (.+) duplicate pymt'),
           match(memo, '^Deposit - '), extract(memo, '^Deposit - (.+)$'),
           match(memo, '^Wire payment - '), extract(memo, '^Wire payment - (.+?)(?: per agreement| settlement of account| settlement instalment| monthly retainer| membership dues| service fee| rent\\b.*| premium .*| sales tax| payroll withholdings| relocation allowance| property tax .*| purchase of .*| dividend)?$'),
           match(memo, ' credit note '), extract(memo, '^(.+) credit note '),
           match(memo, ' inv '), extract(memo, '^(.+?) inv '),
           '') as party,
       extract(memo, ' inv (\\S+)') as inv_ref,
       extract(memo, 'employee (\\d+)') as employee_no,
       extract(memo, ' SR (\\d+)') as sales_rep_no,
       extract(memo, 'GJ-\\d{4}-\\d+') as ref_entry
from base;

-- setup: approval limit per person, through the title in the staff directory and the authority matrix.
drop table if exists person_limits;
create table person_limits engine = MergeTree order by person_id as
select s.person_id as person_id, s.name as name, s.employee_no as employee_no, s.title as title, s.department as department,
       s.manager as manager, m.role as role,
       if(lower(m.approval_limit) = 'unlimited', 1e18, ifNull(toFloat64OrNull(m.approval_limit), 0)) as approval_limit,
       s._file as file, s._line as line
from rec_company_staff_directory s
left join rec_company_authority_matrix m on m.title = s.title;

-- setup: delegations with the person IDs pulled out of "Name (p-xxxxx)".
drop table if exists delegation_windows;
create table delegation_windows engine = MergeTree order by to_id as
select extract(`from`, '\\(([^)]+)\\)') as from_id, extract(`to`, '\\(([^)]+)\\)') as to_id,
       toDate(valid_from) as valid_from, toDate(valid_to) as valid_to, scope, _file as file, _line as line
from rec_delegations;

-- setup: figures stated in the company's own policy records: a label line followed by an amount line.
drop table if exists policy_values;
create table policy_values engine = MergeTree order by (file, line_no) as
select a.file as file, a.text as label, b.line_no as line_no, b.text as quote,
       toFloat64OrNull(replaceRegexpAll(b.text, '[^0-9.]', '')) as value
from doc_text a join doc_text b on b.file = a.file and b.line_no = a.line_no + 1
where match(b.text, '^(?:[A-Z]{3} )?[0-9][0-9,]*\\.[0-9]{2}$') and not match(a.text, '^(?:[A-Z]{3} )?[0-9][0-9,]*\\.[0-9]{2}$');
