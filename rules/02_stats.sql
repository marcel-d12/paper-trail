-- setup: statistics over the shaped entries that several rules share.

-- How long each supplier waits for its money (invoice to payment), next to the company's norm over all suppliers.
drop table if exists supplier_pay_stats;
create table supplier_pay_stats engine = MergeTree order by party as
with inv as (select party, inv_ref, min(d) as inv_d, sum(amt) as amt from entries
             where role = 'supplier_invoice' and party != '' and inv_ref != '' and d is not null group by party, inv_ref),
     pay as (select party, inv_ref, min(d) as pay_d from entries
             where role = 'supplier_payment' and party != '' and inv_ref != '' and d is not null group by party, inv_ref),
     j as (select i.party as party, i.amt as amt, i.inv_d as inv_d, dateDiff('day', i.inv_d, p.pay_d) as days
           from inv i join pay p on p.party = i.party and p.inv_ref = i.inv_ref where p.pay_d >= i.inv_d)
select party, toUInt32(count()) as paid_invoices, toFloat64(quantileExact(0.5)(days)) as median_days,
       toInt32(min(days)) as min_days, toInt32(max(days)) as max_days, sum(amt) as paid_amount,
       toFloat64((select quantileExact(0.5)(days) from j)) as company_median_days,
       toUInt32((select count() from j)) as company_paid_invoices
from j group by party;

-- Cost accounts, found by how they are used and not by their names: accounts without another role that are debited
-- by supplier invoices, by expense claims or by accruals.
drop table if exists expense_accounts;
create table expense_accounts engine = MergeTree order by account_code as
select l.account_code as account_code, any(l.account_name) as name, toUInt32(uniqExact(l.entry_number)) as entries
from ledger_std l join entries e on e.entry_number = l.entry_number
where l.amount > 0 and l.account_code not in (select account_code from account_roles)
  and (e.role in ('supplier_invoice', 'expense_claim') or (e.role = 'journal' and has(e.cr_roles, 'accrued')))
group by l.account_code having entries >= {expense_account_min_entries};

-- The period the ledger covers and when each counterparty of the payables process first appears in it.
drop table if exists ledger_span;
create table ledger_span engine = MergeTree order by first_day as
select min(assumeNotNull(d)) as first_day, max(assumeNotNull(d)) as last_day, toUInt32(dateDiff('day', min(assumeNotNull(d)), max(assumeNotNull(d))) + 1) as days
from entries where d is not null;

drop table if exists supplier_first_seen;
create table supplier_first_seen engine = MergeTree order by party as
select party, min(assumeNotNull(d)) as first_day, toUInt32(countIf(role = 'supplier_invoice')) as invoices
from entries where party != '' and d is not null and role in ('supplier_invoice', 'supplier_payment', 'supplier_credit') group by party;
