-- setup: the role of every ledger entry, from the roles of the accounts it debits and credits, not from the name of its source.
drop table if exists entries_shaped;
create table entries_shaped engine = MergeTree order by entry_number as
with (select groupArray(account_code) from account_roles) as codes,
     (select groupArray(role) from account_roles) as code_roles
select b.*,
       arrayDistinct(arrayFilter(x -> x != '', arrayMap(c -> transform(c, codes, code_roles, ''), b.dr))) as dr_roles,
       arrayDistinct(arrayFilter(x -> x != '', arrayMap(c -> transform(c, codes, code_roles, ''), b.cr))) as cr_roles,
       multiIf(
           length(b.dr) + length(b.cr) >= 8, 'compound',
           has(dr_roles, 'payroll_expense') and has(cr_roles, 'cash'), 'payroll',
           has(dr_roles, 'payables') and has(cr_roles, 'cash'), 'supplier_payment',
           has(cr_roles, 'payables') and not has(dr_roles, 'cash'), 'supplier_invoice',
           has(dr_roles, 'payables'), 'supplier_credit',
           has(dr_roles, 'cash') and has(cr_roles, 'receivables'), 'customer_receipt',
           has(cr_roles, 'receivables') and (has(dr_roles, 'revenue') or has(dr_roles, 'sales_returns')), 'credit_note',
           has(dr_roles, 'receivables') and has(cr_roles, 'revenue'), 'customer_invoice',
           has(dr_roles, 'cogs') and has(cr_roles, 'inventory'), 'inventory_issue',
           has(cr_roles, 'inventory') and has(dr_roles, 'inventory_adjustment'), 'stock_write_down',
           has(dr_roles, 'inventory') and has(cr_roles, 'inventory_adjustment'), 'stock_write_up',
           has(dr_roles, 'cash') and has(cr_roles, 'cash'), 'cash_transfer',
           has(cr_roles, 'cash'), 'cash_out',
           has(dr_roles, 'cash'), 'cash_in',
           'journal') as shape
from entries_base b;

-- setup: what each source mostly carries. A source whose cash payments are entered by many different people is the
-- expense-claims source; so is one whose cash payments name a member of staff as the counterparty (where the ledger
-- carries the counterparty in a column of its own).
drop table if exists source_roles;
create table source_roles engine = MergeTree order by src as
select src, sum(n) as entries, max(preps) as preparers, argMax(shape, n) as main_role, round(max(n) / sum(n), 3) as main_share,
       toUInt8(sumIf(n, shape = 'cash_out') / sum(n) >= 0.5
               and (max(preps) >= {claims_min_preparers} or sumIf(n_staff, shape = 'cash_out') >= 0.8 * sumIf(n, shape = 'cash_out'))) as is_claims
from (select e.src as src, e.shape as shape, count() as n, any(p.preps) as preps, countIf(e.cp_person != '') as n_staff
      from entries_shaped e join (select src, uniqExact(prep_id) as preps from entries_shaped group by src) p on p.src = e.src
      group by e.src, e.shape)
group by src;

drop table if exists entries;
create table entries engine = MergeTree order by entry_number as
select e.*,
       multiIf(e.shape = 'cash_out' and s.is_claims = 1, 'expense_claim',
               e.shape = 'cash_in' and s.is_claims = 1, 'expense_repayment',
               e.shape) as role
from entries_shaped e left join source_roles s on s.src = e.src;
