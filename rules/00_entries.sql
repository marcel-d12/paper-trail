-- setup: one row per ledger entry, with the counterparty parsed from the memo.
-- Reads the ledger through the view ledger_std (standard column names) and the record tables through std_<role>;
-- the runner builds those views from what this dataset calls its columns and tables.
-- The memo patterns below are conventions of the ledgers seen so far; the report shows per kind of entry how often a
-- counterparty, an invoice reference or an employee number could be read, and rules that need them say so if not.
drop table if exists entries_base;
create table entries_base engine = MergeTree order by entry_number as
with base as (
    select entry_number,
           any(l.source) as src, any(l.memo) as memo, any(l.document_number) as doc, any(l.posting_date_d) as d,
           sum(l.debit_d) as amt,
           any(l.preparer) as prep, any(l.preparer_id) as prep_id, any(l.approver) as appr, any(l.approver_id) as appr_id,
           arraySort(groupUniqArrayIf(l.account_code, l.amount > 0)) as dr,
           arraySort(groupUniqArrayIf(l.account_code, l.amount < 0)) as cr,
           count() as n_lines, min(l._line) as first_line,
           -- a ledger that names the counterparty in columns of its own (empty where the dataset has none)
           anyIf(l.party, l.party != '') as cp_name, anyIf(l.party_id, l.party_id != '') as cp_id
    from ledger_std l group by entry_number
),
staff_ids as (select person_id, any(employee_no) as emp_no from std_staff where person_id != '' group by person_id)
select base.* except (cp_name),
       if(st.person_id != '', st.person_id, '') as cp_person,
       if(cp_name != '', cp_name, multiIf(
           match(memo, '^Correction of keying error - .+ inv '), extract(memo, '^Correction of keying error - (.+) inv '),
           match(memo, '^AP pymt - .+ inv '), extract(memo, '^AP pymt - (.+) inv '),
           match(memo, '^Refund - .+ duplicate pymt'), extract(memo, '^Refund - (.+) duplicate pymt'),
           match(memo, '^Deposit - '), extract(memo, '^Deposit - (.+)$'),
           match(memo, '^Wire payment - '), extract(memo, '^Wire payment - (.+?)(?: per agreement| settlement of account| settlement instalment| monthly retainer| membership dues| service fee| rent\\b.*| premium .*| sales tax| payroll withholdings| relocation allowance| property tax .*| purchase of .*| dividend)?$'),
           match(memo, ' credit note '), extract(memo, '^(.+) credit note '),
           match(memo, ' inv '), extract(memo, '^(.+?) inv '),
           '')) as party,
       multiIf(extract(memo, ' inv (\\S+)') != '', extract(memo, ' inv (\\S+)'), cp_name != '', doc, '') as inv_ref,
       multiIf(extract(memo, 'employee (\\d+)') != '', extract(memo, 'employee (\\d+)'), st.person_id != '', st.emp_no, '') as employee_no,
       extract(memo, ' SR (\\d+)') as sales_rep_no,
       extract(memo, '{entry_number_regex}') as ref_entry
from base left join staff_ids st on st.person_id = base.cp_id;

-- setup: approval limit per person, through the title in the staff record and the authority matrix.
drop table if exists person_limits;
create table person_limits engine = MergeTree order by person_id as
select s.person_id as person_id, s.name as name, s.employee_no as employee_no, s.title as title, s.department as department,
       s.manager as manager, m.role as role,
       if(lower(m.approval_limit) = 'unlimited', 1e18, ifNull(toFloat64OrNull(replaceAll(m.approval_limit, ',', '')), 0)) as approval_limit,
       s._file as file, s._line as line
from std_staff s
left join (select title, any(role) as role, any(approval_limit) as approval_limit from std_authority group by title) m on m.title = s.title;

-- setup: delegations with the person IDs pulled out of "Name (id)".
drop table if exists delegation_windows;
create table delegation_windows engine = MergeTree order by to_id as
select if(extract(d.from_person, '\\(([^)]+)\\)') != '', extract(d.from_person, '\\(([^)]+)\\)'), d.from_person) as from_id,
       if(extract(d.to_person, '\\(([^)]+)\\)') != '', extract(d.to_person, '\\(([^)]+)\\)'), d.to_person) as to_id,
       assumeNotNull(toDateOrNull(d.valid_from)) as valid_from, assumeNotNull(toDateOrNull(d.valid_to)) as valid_to,
       d.scope as scope, d._file as file, d._line as line
from std_delegations d
where toDateOrNull(d.valid_from) is not null and toDateOrNull(d.valid_to) is not null;

-- setup: figures stated in the company's own policy records: a label line followed by an amount line.
drop table if exists policy_values;
create table policy_values engine = MergeTree order by (file, line_no) as
select a.file as file, a.text as label, b.line_no as line_no, b.text as quote,
       toFloat64OrNull(replaceRegexpAll(b.text, '[^0-9.]', '')) as value
from free_docs a join free_docs b on b.file = a.file and b.line_no = a.line_no + 1
where match(b.text, '^(?:[A-Z]{3} )?[0-9][0-9,]*\\.[0-9]{2}$') and not match(a.text, '^(?:[A-Z]{3} )?[0-9][0-9,]*\\.[0-9]{2}$');

-- setup: supplier declarations in the register of disclosed interests, one row per declaration and supplier name.
drop table if exists declared_interests;
create table declared_interests engine = MergeTree order by party as
select if(s.name != '', s.name, d.supplier) as party, toDateOrNull(d.filed_on) as filed, d.employee as employee,
       if(extract(d.employee, '\\(([^)]+)\\)') != '', extract(d.employee, '\\(([^)]+)\\)'), d.employee_id) as person_id,
       d.nature as nature, d._file as file, d._line as line
from std_disclosures d
left join (select supplier_id, any(name) as name from std_suppliers where supplier_id != '' group by supplier_id) s on s.supplier_id = d.supplier_id
where d.supplier not in ('', '-') or s.name != '';

-- setup: site codes and the names the records give them ("Name (CODE)"), with the staff recorded at each site.
-- Of several spellings found for a code, the one that ends with a site name of the staff record wins. `scheme_ok` says
-- whether any code could be tied to the staff record at all: only then is "no staff at this site" a statement.
drop table if exists site_names;
create table site_names engine = MergeTree order by code as
with (select groupArray(site) from (select site from std_staff where site != '' group by site)) as staff_sites
select x.code as code,
       if(x.hit != '', x.hit, x.shortest) as name,
       toUInt32(ifNull(st.staff, 0)) as staff,
       toUInt8((select count() from (select code, groupUniqArray(name) as names from
                    (select arrayJoin(extractAllGroupsVertical(text, '([A-Z][A-Za-z -]+) \\(([A-Z]+-[0-9]+)\\)')) as g, g[2] as code, trimBoth(g[1]) as name from free_text)
                    group by code) where arrayExists(n -> arrayExists(s -> endsWith(n, s), staff_sites), names)) > 0) as scheme_ok
from (select code, arrayFirst(s -> arrayExists(n -> endsWith(n, s), groupUniqArray(name)), staff_sites) as hit, argMin(name, length(name)) as shortest
      from (select arrayJoin(extractAllGroupsVertical(text, '([A-Z][A-Za-z -]+) \\(([A-Z]+-[0-9]+)\\)')) as g, g[2] as code, trimBoth(g[1]) as name from free_text)
      group by code) x
left join (select site, count() as staff from std_staff where site != '' group by site) st on st.site = if(x.hit != '', x.hit, x.shortest);
